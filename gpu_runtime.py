"""Device policy and interprocess handoff for the 2k inference worker."""
import os, subprocess, time, threading
from pathlib import Path
from contextlib import asynccontextmanager
import asyncio, uuid, json
from contextvars import ContextVar

_owner = ContextVar('gpu_request_owner', default=None)
RENEW_SECONDS = 15
WAIT_SECONDS = 245

AI=Path(__file__).resolve().parent/'.ai'
CUDA=AI/'cuda07'
BUSY=AI/'lora-gpu.busy'

def sample():
    try:
        out=subprocess.check_output(['nvidia-smi','-i','0','--query-gpu=memory.free,memory.total,utilization.gpu',
            '--format=csv,noheader,nounits'],timeout=3,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        free,total,load=map(int,out.strip().split(b','))
        return dict(free=free,total=total,gpu=load)
    except (OSError,ValueError,subprocess.SubprocessError):
        return {}

def fresh(path,age):
    try:return time.time()-path.stat().st_mtime<age
    except OSError:return False

def reservations():
    """Only the observer with psutil can detect a dead or reused PID early."""
    now = time.time()
    for path in AI.glob('vision-*.request'):
        try:
            stamp = path.stat().st_mtime
            info = json.loads(path.read_text(encoding='utf8') or '{}')
            pid = int(info.get('pid', 0))
            start = float(info.get('start', stamp))
            model = str(info.get('model', 'Ollama'))[:80]
        except FileNotFoundError:
            continue
        except (OSError, ValueError, TypeError, AttributeError):
            if fresh(path, 420):
                yield dict(model='Ollama', pid=0, seconds=0)
            continue
        dead = False
        if pid > 0:
            try:
                import psutil
            except ImportError:
                pass
            else:
                try:
                    dead = psutil.Process(pid).create_time() > start + 1
                except psutil.NoSuchProcess:
                    dead = True
                except (psutil.Error, OSError, ValueError, OverflowError):
                    pass
        if dead or now - stamp >= 420:
            try:
                if path.stat().st_mtime == stamp:
                    path.unlink(missing_ok=True)
                    continue
            except FileNotFoundError:
                continue
            except OSError:
                continue
        yield dict(model=model, pid=pid, seconds=max(0, int(now-start)))

def waiting():
    return any(reservations())

def policy(active,allow,cooldown):
    if not allow or (AI/'cpu-only.flag').exists():return False,'GPU отключён'
    if not (CUDA/'torch').is_dir():return False,'Нет среды CUDA'
    if waiting():return False,'Запрос Ollama'
    if time.monotonic()<cooldown:return False,'Пауза после переключения'
    m=sample()
    if not m:return False,'Нет показаний GPU'
    if m['free']<(420 if active else 4096):return False,'Недостаточно VRAM'
    if not active and m['gpu']>=85:return False,'GPU занят'
    if cooldown and not active:
        time.sleep(.25)
        check=sample()
        if not check or check['free']<4096 or check['gpu']>=85 or waiting():
            return False,'GPU пока нестабилен или занят'
    return True,'GPU доступен'


HANDOFF_SECONDS=15

def reserve_lock():
    """One worker owns the file handle for a whole Ollama text batch.
    OS releases it on process exit. Never remove the file while in use.
    """
    handle=(AI/'reserve.lock').open('a+b')
    try:
        handle.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return handle
    except OSError:
        handle.close()
        return None


def reserve_busy():
    handle=reserve_lock()
    if handle is None:return True
    handle.close()
    return False


async def renew(token):
    while True:
        await asyncio.sleep(RENEW_SECONDS)
        try:
            os.utime(token, None)
        except FileNotFoundError:
            return
        except OSError:
            # Retry a transient sharing violation on the next tick.
            continue


@asynccontextmanager
async def request(enabled=True, model='Ollama'):
    task = asyncio.current_task()
    if not enabled or not CUDA.is_dir() or _owner.get() is task:
        yield
        return
    token=AI/('vision-'+uuid.uuid4().hex+'.request')
    # Signal demand before waiting so a new group cannot reclaim the GPU.
    pulse = None
    scope = _owner.set(task)
    try:
        token.write_text(json.dumps(dict(pid=os.getpid(), start=time.time(), model=model)), encoding='utf8')
        pulse = asyncio.create_task(renew(token), name='gpu-renew')
        until=time.monotonic()+WAIT_SECONDS
        # The request is already visible to the worker before we test its lock.
        while fresh(BUSY,10) or reserve_busy():
            if time.monotonic()>until:raise TimeoutError('GPU busy')
            await asyncio.sleep(.2)
        os.utime(token, None)
        yield
    finally:
        _owner.reset(scope)
        try:
            if pulse is not None:
                pulse.cancel()
                await asyncio.gather(pulse, return_exceptions=True)
        finally:
            for attempt in range(4):
                try:
                    token.unlink(missing_ok=True)
                    break
                except PermissionError:
                    if attempt == 3:
                        raise
                    await asyncio.sleep(.05)

def expand(model):
    import torch
    if not torch.cuda.is_available() or torch.cuda.mem_get_info()[0]<3800*2**20:
        raise RuntimeError('CUDA unavailable')
    with torch.no_grad():
        for key,m in list(model.named_modules()):
            if type(m).__name__=='Packed':
                w=(m.weight.float()*m.scale[:,None]).half()
                lin=torch.nn.Linear(w.shape[1],w.shape[0],bias=False,device='meta',dtype=torch.float16)
                lin.weight=torch.nn.Parameter(w.to('cuda'),requires_grad=False)
                model.set_submodule(key,lin)
        model.half().cuda()
        model.tie_weights()
        model.eval()
        model.kufar_precision='int8-expanded-fp16'
    return model

def watch(session,child):
    while child.poll() is None:
        with session.lock:
            if session.child is not child:return
            if waiting() or (AI/'cpu-only.flag').exists():
                session.close()
                session.cooldown=time.monotonic()+HANDOFF_SECONDS
                session.reason='Освобождение GPU для Ollama' if waiting() else 'GPU отключён'
                return
        time.sleep(.4)

def heartbeat(child):
    while child.poll() is None:
        BUSY.touch()
        time.sleep(1)
