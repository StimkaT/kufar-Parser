"""Shared policy for the local passport and photo workers."""
import json, sqlite3, time, threading, uuid
from contextlib import closing,contextmanager
from datetime import datetime
import httpx
import ml_core as ml
import training_data as td
import lora_int8

ROLES=('main','backup','vision')
DEFAULT=dict(backup='qwen3:4b',vision='qwen3-vl:4b-instruct',backupDevice='auto',
             visionDevice='auto',priority='fair',reserve=0,idle=90,delay=0,
             fallback='available',paused=False)
# Threads, worker RAM cap, free VRAM target, idle seconds, pacing seconds
PROFILES={'max':(8,12,0,180,0),'balance':(4,12,512,60,1),
          'eco':(2,10,1024,15,5),'gpu':(4,12,0,60,0)}
def policy(db):
    c=ml.config(db)
    p=DEFAULT | ml.setting(db,'modelDesk',{})
    p.update(main=ml.setting(db,'training_adapter',''),mainDevice=c['loraDevice'],
             threads=c['loraThreads'],memory=c['memory'],enabled=c['enabled'],gpu=c['gpu'])
    return p

def current(path=None):
    path=path or td.RADAR
    if not path.exists():return None
    with closing(sqlite3.connect(path,timeout=3)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='ml_config'").fetchone():return None
        return policy(db)

def allowed(p,r):
    return p['enabled'] and not p['paused'] and not p.get(r+'Pause') and not p.get(r+'Off')

def device(p,r):
    d=p[r+'Device']
    return 'cpu' if d=='auto' and not p['gpu'] else d

def profile(name):
    t,m,v,i,d=PROFILES[name]
    return dict(threads=t,memory=m,reserve=v,idle=i,delay=d,priority='fair',gpu=True,
                **{r+'Device':('gpu' if name=='gpu' else 'auto') for r in ROLES})

def mode(p):
    if any(p.get(r+'Off') for r in ROLES):return 'custom'
    return next((k for k in PROFILES if profile(k).items()<=p.items()),'custom')

def check(ok,msg='Проверьте параметры'):
    if not ok:raise ValueError(msg)

_cache=(0,None)
_lock=threading.Lock()
def inventory():
    global _cache
    with _lock:
        if _cache[0]>time.monotonic():return _cache[1]
        out={r:[] for r in ROLES}
        if td.CENTER.exists():
            with closing(sqlite3.connect(td.CENTER.as_uri()+'?mode=ro',uri=True)) as db:
                for n,t,m in db.execute("SELECT id,stamp,metrics FROM runs WHERE state='Готово' ORDER BY stamp DESC"):
                    metric=json.loads(m or '{}')
                    scores=metric.get('scores')
                    if td.available(n):
                        out['main'].append(dict(id=n,date=datetime.fromtimestamp(t).strftime('%d.%m.%Y'),
                            gpu=lora_int8.enabled(n),scores=scores,control=metric.get('control'),verified=bool(scores)))
        online=False
        try:
            with httpx.Client(base_url=ml.ENDPOINT,timeout=2,trust_env=False) as client:
                tags=client.get('/api/tags').json()['models']
                online=True
                for m in sorted(tags,key=lambda x:x['modified_at'],reverse=True):
                    n=m['name']
                    if n not in ('qwen3:4b','qwen3:1.7b') and not n.startswith('qwen3-vl:'):continue
                    meta=client.post('/api/show',json={'model':n}).json()
                    caps=meta.get('capabilities',[])
                    if meta.get('remote_host') or meta.get('remote_model') or 'completion' not in caps:continue
                    role='vision' if 'vision' in caps else 'backup'
                    if role=='backup' and n.startswith('qwen3-vl:'):continue
                    out[role].append(dict(id=n,date=m['modified_at'][:10],verified=True))
        except (httpx.HTTPError,ValueError,KeyError):online=False
        for items in out.values():
            latest=next((x for x in items if x['verified']),None)
            if latest:latest['latest']=True
        _cache=(time.monotonic()+(60 if online else 8),(out,online))
        return out,online

def change(db,b):
    op=b.get('action')
    r=b.get('role')
    v=b.get('value')
    if op=='version':
        check(r in ROLES and any(x['id']==v for x in inventory()[0][r]),'Версия недоступна')
    db.execute('BEGIN IMMEDIATE')
    p=policy(db)
    old=p.copy()
    if op=='profile':
        check(v in PROFILES)
        p.update(profile(v),paused=False,enabled=True,tuned=True)
        for role in ROLES:p[role+'Off']=False
    elif op=='pause':
        check(type(v)==bool)
        p['paused']=v
        if not v:p['enabled']=True
    elif op=='settings':
        check(isinstance(v,dict))
        for k,x in v.items():
            check(k in ('threads','memory','priority','reserve','idle','fallback','delay'))
            if k in ('priority','fallback'):
                check(x in (('fair','main','vision','backup') if k=='priority' else ('available','three','never')))
            else:
                check(type(x)==int and x in dict(threads=(1,2,4,6,8),memory=range(3,13),
                      reserve=range(0,4097),idle=range(0,601),delay=range(31))[k])
        p.update(v)
        if 'idle' in v or 'threads' in v:p['tuned']=True
    else:
        check(r in ROLES)
        if op=='device':
            check(v in ('off','cpu','gpu','auto'))
            p[r+'Off']=v=='off'
            if v!='off':
                p[r+'Pause']=False
                p[r+'Device']=v
                if v=='gpu':p['gpu']=True
        elif op=='version':p[r]=v
        elif op in ('start','stop','restart','unload'):
            p[r+'Pause']=op in ('stop','unload')
            if op in ('start','restart'):
                check(not p['paused'],'Сначала снимите общую паузу')
                p.update(enabled=True)
                p[r+'Off']=False
        else:raise ValueError('Неизвестная команда')
        if op=='version' and r=='backup':p['pinned']=True
        if op in ('restart','unload','version','device'):
            p[r+'Epoch']=time.time()
            if r!='main':p[r+'Unload']=old[r]
    if p['main'] and (p['main']!=old['main'] or p['memory']!=old['memory']):
        check(p['memory']>=10,'Для LoRA требуется лимит от 10 ГБ')
    if p['mainDevice']=='gpu' and allowed(p,'main') and p['main']:
        check(p['gpu'],'Разрешите GPU в настройках')
        check(lora_int8.enabled(p['main']),'Для этой версии LoRA выберите CPU или Авто')
    if p['main']!=old['main']:
        import passport_versions
        check(td.available(p['main']))
        passport_versions.switch(db,False)
        ml.put(db,'training_previous',dict(config=ml.config(db),adapter=old['main']))
        ml.put(db,'training_adapter',p['main'])
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='parse_retry'").fetchone():
            db.execute("DELETE FROM parse_retry WHERE reason LIKE 'lora_%' OR reason='reserve_batch'")
    c=dict(ml.config(db),memory=p['memory'],gpu=p['gpu'],enabled=p['enabled'],
           loraDevice=p['mainDevice'],loraThreads=p['threads'])
    ml.put(db,'settings',c)
    ml.put(db,'modelDesk',{k:x for k,x in p.items() if k not in ('main','mainDevice','threads','memory','gpu','enabled')})
    log=ml.setting(db,'deskLog',[])
    ml.put(db,'deskLog',[[time.time(),op,r if r in ROLES else '',v if op!='settings' else list(v)]]+log[:39])
    return {'ok':True}

class Wait(RuntimeError):pass

def trace(key,r,label,model,dev,qty,start,end=None,error=''):
    # Telemetry must never affect queue transactions.
    try:
        with closing(sqlite3.connect(td.RADAR.with_name('model-events.sqlite3'),timeout=.3)) as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,role,task,model,device,n,start,finish,error)')
            db.execute('INSERT OR REPLACE INTO events VALUES(?,?,?,?,?,?,?,?,?)',
                (key,r,str(label)[:100],model,dev,qty,start,end,error))
            if end:db.execute('DELETE FROM events WHERE start<?',(end-86400,))
    except (sqlite3.Error,OSError):pass

@contextmanager
def work(r,label,model,dev='',qty=1):
    key=uuid.uuid4().hex
    start=time.time()
    error=''
    state=[dev]
    def mark(device):
        state[0]=device
        trace(key,r,label,model,device,qty,start)
    mark(dev)
    try:yield mark
    except Exception as exc:
        error=str(exc)[:100] if isinstance(exc,Wait) or type(exc).__name__=='WaitingForGPU' else type(exc).__name__
        raise
    finally:
        if not error and not state[0] and r!='main':
            try:
                loaded=httpx.get(ml.ENDPOINT+'/api/ps',timeout=1,trust_env=False).json()['models']
                state[0]=next((placement(x) for x in loaded if x['name']==model),'')
            except (httpx.HTTPError,ValueError,KeyError):pass
        trace(key,r,label,model,state[0],qty,start,time.time(),error)

def events():
    path=td.RADAR.with_name('model-events.sqlite3')
    out={r:{} for r in ROLES}
    if not path.exists():return out
    now=time.time()
    with closing(sqlite3.connect(path,timeout=1)) as db:
        db.row_factory=sqlite3.Row
        for r,v in out.items():
            row=db.execute('SELECT * FROM events WHERE role=? ORDER BY start DESC LIMIT 1',(r,)).fetchone()
            if row:
                v.update(dict(row))
                v['busy']=not row['finish'] and now-row['start']<360
            v['count'],v['avg']=db.execute('SELECT coalesce(sum(n),0),round(sum(finish-start)/sum(n),2) FROM events WHERE role=? AND finish>? AND error=""',(r,now-3600)).fetchone()
            v['errors']=list(map(list,db.execute('SELECT start,error FROM events WHERE role=? AND error!="" ORDER BY start DESC LIMIT 3',(r,))))
    return out

def snapshot(db,photos):
    import gpu_runtime
    p=policy(db)
    models,online=inventory()
    stats=events()
    metrics=ml.metrics(db)
    status=metrics['status']
    rt=status.get('runtime',{}) if time.time()-status.get('updated',0)<45 else {}
    cards=(metrics['queue'] or {}).get('remaining',metrics['count']-metrics['parsed'])
    waiting=0
    if p['main'] and db.execute("SELECT 1 FROM sqlite_master WHERE name='lora_attempts'").fetchone():
        import passport_reserve
        join,where,_=passport_reserve.query(db)
        waiting=db.execute(f"""SELECT count(*) FROM ml_items i JOIN lora_attempts a USING(uid,fingerprint)
          LEFT JOIN passport_source s USING(uid,fingerprint) {join}
          WHERE a.adapter=?2 AND a.attempts>=3 AND {where}""",
          (0 if ml.config(db)['backlog'] else ml.setting(db,'since',time.time()),p['main'])).fetchone()[0]
    stats['main'].update(queue=max(0,cards-waiting) if p['main'] else 0,
        loaded=rt.get('device',''),resident=rt.get('adapter',''),rss=rt.get('mainRam'),
        reason=status.get('message') if rt else 'Нет свежих данных обработчика')
    stats['backup']['queue']=waiting if p['main'] else cards
    if stats['main'].get('finish') and stats['main']['start']>status.get('updated',0):
        stats['main']['reason']='Ожидание следующей партии'
    if not p['gpu']:
        for role in ROLES:
            if p[role+'Device']=='gpu':stats[role]['reason']='GPU запрещён общими настройками'
    stats['vision']['queue']=photos
    try:
        resident=httpx.get(ml.ENDPOINT+'/api/ps',timeout=1,trust_env=False).json()['models']
        for r in ('backup','vision'):
            for m in resident:
                if m['name']==p[r]:
                    stats[r].update(loaded=placement(m),vram=m.get('size_vram'),size=m.get('size'))
    except (httpx.HTTPError,ValueError,KeyError):online=False
    return dict(config=p,mode=mode(p),models=models,online=online,stats=stats,
        log=ml.setting(db,'deskLog',[]),worker=rt.get('worker'),cpu=rt.get('cpu'),
        ram=round(100*rt['ram']/rt['total']) if rt.get('total') else None,
        gpu=gpu_runtime.sample(),queue=cards+photos)

def placement(m):
    if not m.get('size') or 'size_vram' not in m:return '?'
    return 'CPU' if not m['size_vram'] else 'GPU' if m['size_vram']>=m['size'] else 'GPU + CPU'

def options(p,r,opts):
    d=device(p,r)
    if p.get('tuned'):opts['num_thread']=p['threads']
    opts.pop('num_gpu',None)
    if d!='auto':opts['num_gpu']=0 if d=='cpu' else 999
    return opts

def ensure(p,r,model,opts):
    """Check actual placement before sending listing content in strict modes."""
    import gpu_runtime
    if not allowed(p,r):raise Wait('Пауза')
    if not p['gpu'] and p[r+'Device']=='gpu':raise Wait('GPU отключён')
    d=device(p,r)
    if d=='auto' and not p['reserve']:return ''
    with httpx.Client(base_url=ml.ENDPOINT,timeout=90,trust_env=False) as c:
        if d=='gpu' and (not gpu_runtime.sample() or (ml.AI/'cpu-only.flag').exists()):
            raise Wait('GPU недоступен')
        if d=='auto' and (gpu_runtime.sample() or {}).get('free',0)<p['reserve']+3072:
            opts['num_gpu']=0
        def release():
            c.post('/api/generate',json=dict(model=model,keep_alive=0,stream=False))
        c.post('/api/generate',json=dict(model=model,options=opts,keep_alive='30s',stream=False)).raise_for_status()
        m=next((x for x in c.get('/api/ps').json()['models'] if x['name']==model),{})
        actual=placement(m)
        if d!='auto' and actual.lower()!=d:
            release()
            raise Wait('Нет полного размещения на '+d.upper())
        if actual!='CPU' and (gpu_runtime.sample() or {}).get('free',0)<p['reserve']:
            release()
            raise Wait('Недостаточно свободной видеопамяти')
        return actual

def maintenance(p,seen,session,client):
    for r in ROLES:
        epoch=p.get(r+'Epoch',0)
        if epoch==seen.get(r,0):continue
        if r=='main':session.close()
        else:
            name=p.get(r+'Unload',p[r])
            if any(m['name']==name for m in client.get('/api/ps').json()['models']):
                client.post('/api/generate',json=dict(model=name,stream=False,keep_alive=0)).raise_for_status()
        seen[r]=epoch
