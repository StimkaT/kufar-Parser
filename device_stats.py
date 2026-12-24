"""Worker telemetry for committed passports."""
import collections
import logging
import threading
import time

import gpu_runtime

started = time.monotonic()
events = collections.deque()
timings = {device:dict(batches=0,rows=0,seconds=0,load=0,stopped=0)
           for device in ('CPU','GPU')}


commits = {d: collections.deque() for d in timings}
totals = {d: dict(saved=0,retries=0,errors=0,peak=0,switch=0) for d in timings}


def generation(device,rows,stats):
    x=totals[device]
    x['peak']=max(x['peak'],stats.get('peak_gib',0))
    x['errors']+=int(bool(stats.get('error')))
    t=timings[device]
    timings[device]=dict(batches=t['batches']+1,rows=t['rows']+rows,
        seconds=round(t['seconds']+stats.get('generation',0),2),
        load=round(t['load']+stats.get('load',0),2),
        stopped=t['stopped']+len(stats.get('stopped',[])))


def saved(uid,device=None):
    if device in commits:
        commits[device].append((time.monotonic(),uid))
        totals[device]['saved']+=1
    events.append((time.monotonic(), uid))


def report():
    now = time.monotonic()
    while events and events[0][0] <= now - 3600:
        events.popleft()
    counts = {str(m): len({uid for t, uid in events if t > now - m*60}) for m in (15, 60)}
    details={}
    for d,queue in commits.items():
        while queue and queue[0][0]<=now-3600:
            queue.popleft()
        recent={str(m):len({u for t,u in queue if t>now-m*60}) for m in (15,60)}
        details[d]=dict(timings[d],**totals[d],counts=recent)
    return dict(snapshot, counts=counts, elapsed=int(now-started),timings=details)


snapshot = {}


def monitor(session, usage):
    import psutil
    global snapshot
    while True:
        try:
            gpu = gpu_runtime.sample()
            mem = psutil.virtual_memory()
            main_ram=None
            child=session.child
            if child:
                try:
                    owner=psutil.Process(child.pid)
                    main_ram=sum(x.memory_info().rss for x in [owner,*owner.children(recursive=True)])
                except psutil.Error:pass
            snapshot = dict(at=time.time(), cpu=psutil.cpu_percent(), gpu=gpu,
                            ram=round((mem.total-mem.available)/2**30, 2),
                            total=round(mem.total/2**30, 2), worker=round(usage(), 2),
                            device=session.device if session.child else '',
                            adapter=session.name if session.child else '',
                            mainRam=main_ram,
                            reservations=list(gpu_runtime.reservations()),
                            reason=session.reason, switches=session.switches)
        except Exception:
            logging.exception('LoRA telemetry')
        time.sleep(5)


def start(session, usage):
    threading.Thread(target=monitor, args=(session, usage), daemon=True).start()
