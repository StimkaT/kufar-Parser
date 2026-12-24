"""One local CPU or GPU model per worker."""
import logging
import sqlite3
import json, subprocess, threading, queue, os
from ml_core import AI, ROOT
from lora_int8 import enabled
import time, gpu_runtime as gpu

class WaitingForGPU(Exception):
    """No model response was requested or charged for this group."""


class Session:
    def __init__(self):
        self.lock=threading.RLock()
        self.gpu_allowed=True
        self.mode='auto'
        self.threads=8
        self.device='CPU'
        self.reason=''
        self.cooldown=0
        self.switches=0
        self.previous=None
        self.child=None
        self.name=''

    def configure(self,conf):
        with self.lock:
            self.gpu_allowed=conf['gpu']
            self.mode=conf['loraDevice']
            self.threads=conf['loraThreads']
            if self.mode=='cpu' or not self.gpu_allowed:
                self.release('Только CPU' if self.mode=='cpu' else 'GPU отключён')
            if self.mode=='gpu' and self.device=='CPU' and self.child:
                self.close()

    def close(self):
        with self.lock:
            self._close()

    def _close(self):
        p,self.child=self.child,None
        self.name=''
        if p:
            if p.poll() is None:
                # The Windows venv launcher owns a second python.exe with the weights.
                if os.name=='nt' and isinstance(p.pid,int):
                    import psutil
                    try:
                        children=psutil.Process(p.pid).children(recursive=True)
                    except psutil.NoSuchProcess:
                        children=[]
                    for child in reversed(children):
                        try:child.kill()
                        except psutil.NoSuchProcess:pass
                if p.poll() is None:p.kill()
            p.wait()
            p.stdin.close()
            p.stdout.close()
            if self.device=='GPU':
                self.pulse.join(2)
                gpu.BUSY.unlink(missing_ok=True)

    def ready(self,name,limit,free,used):
        if self.child and (self.name!=name or self.child.poll() is not None):
            self.close()
        startup = 8 if enabled(name) else 11
        if not name or limit<10 or used>=limit or free<(4 if self.child else startup):
            self.close()
            return False
        return True

    def release(self,reason):
        with self.lock:
            if self.device=='GPU' and self.child:
                self.close()
                self.reason=reason
                self.cooldown=time.monotonic()+gpu.HANDOFF_SECONDS


    def predict(self,name,rows,chars,timeout=600,guard=lambda:True):
        allow=self.gpu_allowed and self.mode!='cpu' and enabled(name)
        if allow and gpu.CUDA.is_dir():
            try:(gpu.AI/'lora-active').touch()
            except OSError:pass
        with self.lock:
            active=self.device=='GPU' and self.child is not None
            use,why=gpu.policy(active,allow,self.cooldown)
            reserve=getattr(self,'reserve',0)
            if use and reserve and (gpu.sample() or {}).get('free',0)<reserve+(0 if active else 4096):
                use,why=False,'Резерв видеопамяти'
            if self.mode=='cpu':why='Только CPU'
            elif self.mode=='gpu' and not enabled(name):why='Адаптер не поддерживает GPU'
            if active and not use:self.cooldown=time.monotonic()+gpu.HANDOFF_SECONDS
            if not use and (self.mode!='auto' or time.monotonic()>=self.cooldown or active):
                self.reason=why
            if use:
                self.reason=''
                try:
                    gpu.BUSY.touch()
                    if not gpu.waiting():
                        return self._run(name,rows,chars,timeout,guard,'GPU')
                    self.reason='Запрос Ollama'
                except MemoryError:
                    self.close()
                    gpu.BUSY.unlink(missing_ok=True)
                    raise
                except sqlite3.Error:
                    # A failed guard query says nothing about CUDA availability.
                    raise
                except Exception as exc:
                    self.reason='Ошибка GPU: '+type(exc).__name__
                    self.cooldown=time.monotonic()+180
                self.close()
                gpu.BUSY.unlink(missing_ok=True)
                if not guard():raise MemoryError('LoRA interrupted')
            if self.mode=='gpu':
                self.close()
                raise WaitingForGPU(self.reason)
            if (not self.child or active) and enabled(name) and gpu.CUDA.is_dir():
                import psutil
                if active:self.close()
                if psutil.virtual_memory().available<8*2**30:
                    raise MemoryError('CPU startup reserve')
            return self._run(name,rows,chars,timeout,guard,'CPU')

    def _run(self,name,rows,chars,timeout,guard,device):
        transition_start=time.monotonic()
        if self.device!=device:self.close()
        self.device=device
        if not self.child or self.name!=name or self.child.poll() is not None:
            self.close()
            self.child=subprocess.Popen([str(AI/'lora-env/Scripts/python.exe'),'-B',
                str(ROOT/'training_jobs.py'),'serve',name, 'int8' if enabled(name) else 'fp32',
                *(['cuda'] if device=='GPU' else [])],stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.name=name
            if device=='GPU':
                self.pulse=threading.Thread(target=gpu.heartbeat,args=(self.child,),daemon=True)
                self.pulse.start()
                threading.Thread(target=gpu.watch,args=(self,self.child),daemon=True).start()
        p=self.child
        replies=queue.Queue()
        def request():
            try:
                p.stdin.write(json.dumps(dict(rows=rows,threads=self.threads,chars=chars,seconds=max(1,timeout-35))).encode()+b'\n')
                p.stdin.flush()
                replies.put(json.loads(p.stdout.readline()))
            except Exception as exc:
                replies.put(exc)
        threading.Thread(target=request,daemon=True).start()
        try:
            until=time.monotonic()+timeout
            while True:
                if not guard():raise MemoryError('LoRA interrupted')
                remaining=until-time.monotonic()
                if remaining<=0:raise TimeoutError('LoRA')
                try:result=replies.get(timeout=min(remaining,1))
                except queue.Empty:continue
                if isinstance(result,Exception):raise result
                switch_seconds=0
                if isinstance(result,dict):
                    stats=result.get('stats') or {}
                    switch_seconds=round(max(0,time.monotonic()-transition_start-stats.get('generation',0)),2)
                    log=logging.getLogger('kufar.lora')
                    if 'fatal' in result:
                        log.warning('child failure=%s',result['fatal'])
                        raise RuntimeError('child failure')
                    log.info('generation %s',result.get('stats'))
                    if result.get('stats'):
                        import device_stats
                        device_stats.generation(device,len(rows),result['stats'])
                    result=result.get('outputs')
                if not isinstance(result,list) or len(result)!=len(rows) or not all(isinstance(x,str) for x in result):
                    raise ValueError('LoRA batch')
                self.last_success=time.monotonic()
                if self.previous!=device:
                    if self.previous:
                        self.switches+=1
                        import device_stats
                        device_stats.totals[device]['switch']=switch_seconds
                    logging.getLogger('kufar.lora').info('device=%s switches=%d reason=%s',device,self.switches,
                             self.reason if device=='CPU' else 'GPU доступен')
                self.previous=device
                return result
        except Exception:
            import device_stats
            device_stats.totals[device]['errors']+=1
            self.close()
            raise
