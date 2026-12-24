"""Local auction analysis. The UI process uses only the standard library."""
import json, hashlib, re, statistics, time, sqlite3, os, subprocess
import ai_scope
from pathlib import Path
from contextlib import closing

ROOT=Path(__file__).resolve().parent
AI=ROOT/'.ai'
ENDPOINT='http://127.0.0.1:11467'
DEFAULTS=dict(enabled=True,mode='auto',memory=6,gpu=True,learn=True,backlog=True,loraDevice="auto",loraThreads=8)
SCHEMA="""
CREATE TABLE IF NOT EXISTS ml_config(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS ml_items(uid TEXT PRIMARY KEY, fingerprint TEXT, body TEXT,
 created REAL, parsed TEXT, vector BLOB, result TEXT);
CREATE TABLE IF NOT EXISTS ml_labels(uid TEXT, other TEXT, kind TEXT, value TEXT,
 stamp REAL, PRIMARY KEY(uid,other,kind));
"""

def setting(db,k,default=None):
    row=db.execute('SELECT v FROM ml_config WHERE k=?',(k,)).fetchone()
    return json.loads(row[0]) if row else default

def put(db,k,v):
    db.execute('INSERT OR REPLACE INTO ml_config VALUES(?,?)',(k,json.dumps(v,ensure_ascii=False)))

def config(db):
    return DEFAULTS | setting(db,'settings',{})

def pack(o):
    return json.dumps(o,ensure_ascii=False,sort_keys=True,separators=(',',':'))

def passport_input(row,adapter):
    if adapter:
        from lora_class import LIMIT
        return row['title'][:140],row['text'][:LIMIT]
    return row['title'],row['text'][:2500]

def vector_input(row):
    return row['title']+' '+row['text'][:600]

def reclassify(row,facts,adapter):
    if adapter and 'класс' in facts:
        from lora_class import segment,load_brands,pc
        title,text=passport_input(row,adapter)
        key=segment(dict(row,title=title,text=text),load_brands(adapter))
        return {**facts,'класс':pc.LABELS[key]}
    return facts

def refresh_inputs(db,updates,now):
    if not updates:return
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    adapter=setting(db,'training_adapter','')
    for uid,prev,h,body in updates:
        if prev is None:
            db.execute('INSERT OR IGNORE INTO ml_items VALUES(?,?,?,?,NULL,NULL,NULL)',(uid,h,body,now))
            continue
        # Compare only the projections consumed by each model. The full hash
        # still protects asynchronous ranking writes against stale prices.
        saved=db.execute('SELECT body,parsed FROM ml_items WHERE uid=? AND fingerprint=?',(uid,prev)).fetchone()
        if not saved:continue
        before,current=json.loads(saved[0]),json.loads(body)
        same=passport_input(before,adapter)==passport_input(current,adapter)
        vector=vector_input(before)==vector_input(current)
        changed=db.execute("""UPDATE ml_items SET fingerprint=?,body=?,result=NULL,
            parsed=CASE WHEN ? THEN parsed END,vector=CASE WHEN ? THEN vector END,
            created=CASE WHEN ? THEN created ELSE ? END WHERE uid=? AND fingerprint=?""",
            (h,body,same,vector,same,now,uid,prev)).rowcount
        if not changed:continue
        for table in ('passport_source','parse_retry','lora_attempts','passport_reserve'):
            if table not in tables:continue
            if same:
                db.execute(f'UPDATE {table} SET fingerprint=? WHERE uid=? AND fingerprint=?',(h,uid,prev))
            else:
                db.execute(f'DELETE FROM {table} WHERE uid=? AND fingerprint=?',(uid,prev))
        if 'passport_backup' in tables and passport_input(before,False)==passport_input(current,False):
            db.execute('UPDATE passport_backup SET fingerprint=?,result=NULL WHERE uid=? AND fingerprint=?',(h,uid,prev))
        if same and saved[1] and adapter and 'passport_source' in tables and any(
                before.get(k)!=current.get(k) for k in ('attrs','specs','category')):
            if db.execute('SELECT 1 FROM passport_source WHERE uid=? AND fingerprint=? AND version=?',
                          (uid,h,adapter)).fetchone():
                facts=json.loads(saved[1])
                revised=reclassify(current,facts,adapter)
                if revised!=facts:
                    db.execute('UPDATE ml_items SET parsed=? WHERE uid=? AND parsed=?',(pack(revised),uid,saved[1]))
    put(db,'revision',time.time())

_cache={}
def enqueue(db,cards,now,*,batch_size=None):
    if not config(db)['enabled']:return {}
    old={k:(h,v) for k,h,v in db.execute('SELECT uid,fingerprint,result FROM ml_items')}
    out={}
    updates=[]
    for uid,r in cards.items():
        raw=r.get('attrs') or {}
        detail=r.get('specs') or {}
        if r.get('ocr_confirmed'):
            detail={**dict(detail),**r['ocr_confirmed']}
        body=pack(dict(title=r['title'],category=r.get('category',''),price=r.get('price'),
                       text=r.get('text','')[:5000],attrs=raw,specs=detail,posted=r.get('posted') or 0,
                       **({'ocr':r['ocr_confirmed']} if r.get('ocr_confirmed') else {})))
        h=hashlib.sha256(body.encode()).hexdigest()
        prev,result=old.get(uid,(None,None))
        if h!=prev:
            updates.append((uid,prev,h,body))
        elif result:
            old_result,stored=_cache.get(uid,(None,None))
            if old_result!=result:
                stored=json.loads(result)
                _cache[uid]=(result,stored)
            out[uid]=stored.copy()
    if batch_size:
        for start in range(0,len(updates),batch_size):
            with db:
                db.execute("BEGIN IMMEDIATE")
                refresh_inputs(db,updates[start:start+batch_size],now)
    else:
        refresh_inputs(db,updates,now)
    for uid in _cache.keys()-cards.keys():_cache.pop(uid,None)
    return out

def choose(conf,ram,free):
    large=conf['mode'] in ('quality','normal') or conf['mode']=='auto' and ram>18
    large=large and conf['memory']>=5 and free>=6
    return 'qwen3:4b' if large else 'qwen3:1.7b'

def vote(db,body):
    uid,other,kind,value=(body.get(k,'') for k in ('uid','other','kind','value'))
    if not all(isinstance(s,str) for s in (uid,other,kind,value)):raise ValueError()
    if not re.fullmatch('[0-9]{1,20}',uid):raise ValueError()
    if kind=='pair':
        if not re.fullmatch('[0-9]{1,20}',other) or uid==other or value not in ('yes','no'):raise ValueError()
    elif kind=='price':
        if value not in ('high','low','ok'):raise ValueError()
        other=''
    elif kind=='fix':
        facts=json.loads(value)
        if not isinstance(facts,dict) or len(facts)>32 or any(not re.fullmatch(r'[\w .-]{1,60}',k) or
                not isinstance(v,str) or len(v)>100 for k,v in facts.items()):raise ValueError()
        other=''
    else:raise ValueError()
    db.execute('INSERT OR REPLACE INTO ml_labels VALUES(?,?,?,?,?)',(uid,other,kind,value,time.time()))
    db.execute('UPDATE ml_items SET result=NULL WHERE uid=?',(uid,))
    put(db,'revision',time.time())

def metrics(db):
    count,parsed,ready=db.execute(f'SELECT count(*),count(parsed),count(result) FROM ml_items i WHERE {ai_scope.clause(db)}').fetchone()
    adapter=setting(db,'training_adapter','')
    queue=None
    if adapter and db.execute("SELECT 1 FROM sqlite_master WHERE name='passport_source'").fetchone():
        import passport_reserve
        queue=passport_reserve.counts(db,0 if config(db)['backlog'] else setting(db,'since',time.time()),adapter)
    return dict(queue=queue,settings=config(db),status=setting(db,'state',{}),evaluation=setting(db,'evaluation',{}),
                trainedPairs=setting(db,'trainedPairs',0),
                count=count,parsed=parsed,ready=ready,labels=db.execute('SELECT count(*) FROM ml_labels').fetchone()[0])

def weighted(pairs,days):
    if len(pairs)<3:return {}
    mid=statistics.median(v for v,w in pairs)
    rows=sorted((v,w) for v,w in pairs if .45*mid<=v<=2*mid)
    if len(rows)<3:return {}
    total=sum(w for v,w in rows)
    def quantile(f):
        acc=0
        for v,w in rows:
            acc+=w
            if acc>=f*total:return round(v,2)
    lo,median,hi=[quantile(f) for f in (.25,.5,.75)]
    good=sum(w>=.75 for v,w in rows)
    return dict(low=lo,median=median,high=hi,days=statistics.median(days) if len(days)>=3 else None,
                confidence='высокая' if good>=12 and hi-lo<median*.2 else
                'средняя' if good>=5 and hi-lo<median*.35 else 'низкая')

def control(db,body):
    op=body.get('op')
    if op=='settings':
        c=body['settings']
        if not isinstance(c,dict):raise ValueError()
        # Older clients omit the LoRA controls. Retain the current choices.
        previous=config(db)
        c={**{k:previous[k] for k in ('loraDevice','loraThreads')},**c}
        if c['loraDevice'] not in ('auto','gpu','cpu'):raise ValueError()
        if type(c['loraThreads']) is not int or c['loraThreads'] not in (1,2,4,6,8):raise ValueError()
        if not isinstance(c,dict) or set(c)!=set(DEFAULTS) or c['mode'] not in ('auto','eco','normal','quality') or type(c['memory'])!=int or not 3<=c['memory']<=12 or any(type(c[k])!=bool for k in ('enabled','learn','gpu','backlog')):raise ValueError()
        if c['backlog']!=config(db)['backlog']:put(db,'since',time.time())
        put(db,'settings',c)
    elif op=='vote':vote(db,body)
    elif op=='export':
        return dict(version=1,labels=db.execute('SELECT uid,other,kind,value FROM ml_labels').fetchall())
    elif op=='import':
        if body.get('version')!=1 or len(body['labels'])>50000:raise ValueError()
        for row in body['labels']:
            if not isinstance(row,(list,tuple)) or len(row)!=4:raise ValueError()
            vote(db,dict(zip(('uid','other','kind','value'),row)))
    elif op=='reset':
        db.execute('DELETE FROM ml_labels')
        db.execute('UPDATE ml_items SET result=NULL')
        put(db,'evaluation',{})
        put(db,'trainedPairs',0)
        put(db,'revision',time.time())
    elif op=='reparse':
        import passport_reserve
        passport_reserve.request(db,str(body['uid']))
    elif op=='train':put(db,'revision',time.time())
    elif op!='status':raise ValueError()
    return metrics(db)

worker=None
def ensure_worker(path):
    global worker
    exe=AI/'env/Scripts/python.exe'
    if not exe.exists() or path!=ROOT/'data/radar.sqlite3':return
    if worker is None or worker.poll()!=None:
        worker=subprocess.Popen([str(exe),str(ROOT/'ml_worker.py'),str(os.getpid())],cwd=ROOT,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
