"""Photo archive, persistent download queue and local recognition."""
import asyncio, json, sqlite3, hashlib, subprocess, time, logging, shutil, re
from contextlib import contextmanager, closing
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
import ml_core as ml, ocr_traits as traits

router=APIRouter()
path=ml.ROOT/'data/photo_ocr.sqlite3'
python=ml.AI/'ocr/Scripts/python.exe'
defaults=dict(auto=True,qwen=True,depth=0,cpu=85,free=3072)
status='Ожидание'
schema="""
CREATE TABLE IF NOT EXISTS cfg(id INTEGER PRIMARY KEY, body TEXT);
CREATE TABLE IF NOT EXISTS links(uid TEXT,url TEXT,hash TEXT,priority INTEGER DEFAULT 0,
    retry REAL DEFAULT 0, PRIMARY KEY(uid,url));
CREATE INDEX IF NOT EXISTS photo_hash ON links(hash);
CREATE INDEX IF NOT EXISTS photo_url ON links(url);
CREATE TABLE IF NOT EXISTS originals(hash TEXT PRIMARY KEY, raw BLOB,mime TEXT,report TEXT);
CREATE TABLE IF NOT EXISTS accepted(uid TEXT,key TEXT,value TEXT,hash TEXT,line INTEGER,
    PRIMARY KEY(uid,key));
"""
@contextmanager
def db():
    with closing(sqlite3.connect(path,timeout=8,uri=True)) as c,c:
        yield c

def init():
    path.parent.mkdir(exist_ok=True)
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript(schema)

def config(c):
    row=c.execute('SELECT body FROM cfg WHERE id=1').fetchone()
    return defaults|json.loads(row[0]) if row else defaults.copy()

def guard(req):
    if req.headers.get('x-kufar')!='2':raise HTTPException(403)

@router.get('/photo-ocr.js')
def script():
    return FileResponse(ml.ROOT/'photo-ocr.js',media_type='text/javascript')

@router.get('/api/ocr')
def info():
    with db() as c:
        count,done=c.execute('SELECT count(*),count(report) FROM originals').fetchone()
        pending=c.execute('SELECT count(*) FROM links WHERE hash IS NULL').fetchone()[0]
        return dict(settings=config(c),count=count,done=done,pending=pending,status=status,
                    gb=round(path.stat().st_size/1e9,2),free=round(shutil.disk_usage(path.parent).free/1e9,1))

@router.put('/api/ocr')
def settings(body:dict,request:Request):
    guard(request)
    for k,low,high in [('depth',0,500),('cpu',10,100),('free',1024,65536)]:
        if type(body.get(k))!=int or not low<=body[k]<=high:raise HTTPException(422,'Проверьте ограничения')
    if not all(type(body.get(k))==bool for k in ('auto','qwen')):raise HTTPException(422)
    with db() as c:
        c.execute('INSERT OR REPLACE INTO cfg VALUES(1,?)',(ml.pack({k:body[k] for k in defaults}),))
    return info()

def readonly(p):
    return closing(sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True,timeout=3))

def discover(uid=None):
    import market,favorites
    pairs={}
    for p in (market.PATH,favorites.PATH):
        if not p.exists():continue
        with readonly(p) as src:
            tables={r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            args=(uid,) if uid else ()
            if 'gallery' in tables:
                for u,url in src.execute('SELECT f.ad_id,g.url FROM favorites f JOIN gallery g ON g.fid=f.id'+
                        (' WHERE f.ad_id=?' if uid else '')+' ORDER BY g.id',args):
                    pairs[str(u),url]=1
            for table,key,col in [('favorites','ad_id','snapshot'),('unread_lots','uid','card')]:
                if table not in tables:continue
                for u,raw in src.execute(f'SELECT {key},{col} FROM {table} WHERE {col} IS NOT NULL'+
                        (f' AND {key}=?' if uid else ''),args):
                    card=json.loads(raw)
                    for url in card.get('gallery_urls') or [card.get('image_url')]:
                        if isinstance(url,str) and url.startswith('https://'):pairs[str(u),url]=1
    with db() as c:
        c.executemany('INSERT OR IGNORE INTO links(uid,url) VALUES(?,?)',
            [(u,url) for u,url in pairs if url and u.isdecimal() and re.fullmatch(r'https://rms[0-9]*\.kufar\.by/\S+',url)])

def cached(uid,url):
    import market,favorites
    for p in (market.PATH,favorites.PATH):
        if not p.exists():continue
        with readonly(p) as src:
            if not src.execute("SELECT 1 FROM sqlite_master WHERE name='gallery'").fetchone():continue
            query='SELECT g.photo,g.mime FROM gallery g JOIN favorites f ON f.id=g.fid WHERE f.ad_id=? AND g.url=? AND g.photo IS NOT NULL'
            if p==market.PATH:query+=' AND g.id NOT IN (SELECT id FROM old_previews)'
            row=src.execute(query,(uid,url)).fetchone()
            if row:return row

def store(url,raw,mime):
    h=hashlib.sha256(raw).hexdigest()
    with db() as c:
        c.execute('INSERT OR IGNORE INTO originals(hash,raw,mime) VALUES(?,?,?)',(h,raw,mime))
        c.execute('UPDATE links SET hash=?,retry=0 WHERE url=?',(h,url))
    return h

def raw_photo(h):
    with db() as c:
        row=c.execute('SELECT raw,mime FROM originals WHERE hash=?',(h,)).fetchone()
        if not row:raise HTTPException(404)
        return row

@router.get('/api/ocr/photo/{h}')
def photo(h:str):
    data,mime=raw_photo(h)
    return Response(data,media_type=mime,headers={'X-Content-Type-Options':'nosniff'})

def source(uid):
    import radar
    if not radar.DB.exists():return ''
    with readonly(radar.DB) as c:
        row=c.execute('SELECT body FROM ml_items WHERE uid=?',(uid,)).fetchone()
        if not row:return ''
        r=json.loads(row[0])
        return r['title']+'\n'+r['text']+'\n'+'\n'.join(f'{k}: {v}' for k,v in dict(r.get('specs') or {}).items())

@router.get('/api/ocr/{uid}')
def view(uid:str):
    with db() as c:
        pages=[]
        for h,report,retry,priority in c.execute("""SELECT l.hash,o.report,l.retry,l.priority FROM links l
              LEFT JOIN originals o ON o.hash=l.hash WHERE uid=? ORDER BY l.rowid""",(uid,)):
            if h and any(p['hash']==h for p in pages):continue
            pages.append(dict(hash=h,retry=retry>time.time(),pending=bool(priority and not report),**json.loads(report or '{}')))
        accepted={k:dict(value=v,hash=h,line=i) for k,v,h,i in c.execute('SELECT key,value,hash,line FROM accepted WHERE uid=?',(uid,))}
    text=source(uid)
    traits.compare(pages,text,{k:v['value'] for k,v in accepted.items()})
    return dict(pages=pages,accepted=accepted,status=status,source=text[:3000])

@router.post('/api/ocr/{uid}')
def queue(uid:str,request:Request):
    guard(request)
    if not re.fullmatch('[0-9]{1,20}',uid):raise HTTPException(400)
    discover(uid)
    with db() as c:
        c.execute('UPDATE links SET priority=1,retry=0 WHERE uid=? AND (hash IS NULL OR hash IN (SELECT hash FROM originals WHERE report IS NULL))',(uid,))
    return view(uid)

@router.put('/api/ocr/{uid}')
def accept(uid:str,body:dict,request:Request):
    guard(request)
    key,v,h,i=[body.get(k) for k in ('key','value','hash','line')]
    if not (isinstance(key,str) and re.fullmatch(r'[\w .-]{1,60}',key) and isinstance(v,str)
        and len(v)<=100 and isinstance(h,str) and type(i)==int):raise HTTPException(422)
    with db() as c:
        row=c.execute('SELECT report FROM originals JOIN links USING(hash) WHERE uid=? AND hash=?',(uid,h)).fetchone()
        if not row or not row[0] or not 0<=i<len(json.loads(row[0])['lines']):raise HTTPException(422)
        if v.strip():
            c.execute('INSERT OR REPLACE INTO accepted VALUES(?,?,?,?,?)',(uid,key,v.strip(),h,i))
        else:c.execute('DELETE FROM accepted WHERE uid=? AND key=?',(uid,key))
    return view(uid)

def approvals():
    out={}
    if path.exists():
        with db() as c:
            for uid,k,v in c.execute('SELECT uid,key,value FROM accepted'):
                out.setdefault(uid,{})[k]=v
    return out

def next_task(cfg):
    with db() as c:
        import radar
        scope = '1'
        if radar.DB.exists():
            c.execute("ATTACH DATABASE ? AS inventory", (radar.DB.resolve().as_uri()+'?mode=ro',))
            if c.execute("SELECT 1 FROM inventory.sqlite_master WHERE name='ai_scope'").fetchone():
                scope = "l.uid IN (SELECT uid FROM inventory.ai_scope WHERE deadline=0 OR deadline>unixepoch('now','subsec'))"
        return c.execute(f"""SELECT l.uid,l.url,l.hash FROM links l LEFT JOIN originals o ON o.hash=l.hash
            WHERE {scope} AND l.retry<=? AND (l.hash IS NOT NULL AND (o.report IS NULL AND (l.priority OR
            (? AND (?=0 OR (SELECT COUNT(*) FROM links z WHERE z.uid=l.uid AND z.rowid<=l.rowid)<=?)))))
            ORDER BY l.priority DESC,l.rowid DESC LIMIT 1""",(time.time(),cfg['auto'],cfg['depth'],cfg['depth'])).fetchone()

async def scan(proc,raw,cfg):
    proc.stdin.write(('%d %d %d\n'%(len(raw),cfg['cpu'],cfg['free'])).encode()+raw)
    await proc.stdin.drain()
    result=json.loads(await proc.stdout.readline())
    if 'lines' not in result:return result
    extra={}
    if cfg['qwen']:
        try:extra=await asyncio.to_thread(traits.qwen,result['lines'])
        except Exception:logging.debug('OCR Qwen unavailable',exc_info=True)
    return traits.extract(result['lines'],extra)

async def downloads():
    import favorites
    refresh=0
    while True:
        job=None
        try:
            if time.monotonic()>=refresh:
                await asyncio.to_thread(discover)
                refresh=time.monotonic()+90
            if shutil.disk_usage(path.parent).free<2*1024**3:
                await asyncio.sleep(30)
                continue
            with db() as c:
                job=c.execute("SELECT uid,url FROM links WHERE hash IS NULL AND retry<=? ORDER BY priority DESC,rowid DESC LIMIT 1",(time.time(),)).fetchone()
            if not job:
                await asyncio.sleep(2)
                continue
            uid,url=job
            raw,mime=await asyncio.to_thread(cached,uid,url) or await favorites.download(url)
            if not raw:raise ValueError('photo unavailable')
            await asyncio.to_thread(store,url,raw,mime)
            await asyncio.sleep(.6)
        except Exception as exc:
            logging.warning('Photo archive: %s',type(exc).__name__)
            if job:
                with db() as c:c.execute('UPDATE links SET retry=? WHERE uid=? AND url=?',(time.time()+900,*job))
            await asyncio.sleep(2)

async def stop_process(proc):
    if proc:
        if proc.returncode is None:proc.kill()
        await proc.communicate()

async def worker():
    global status
    proc=None
    downloader=asyncio.create_task(downloads())
    try:
        while True:
            job=None
            try:
                with db() as c:cfg=config(c)
                job=await asyncio.to_thread(next_task,cfg)
                if not job:
                    status='Очередь пуста' if cfg['auto'] else 'Ручной режим'
                    if shutil.disk_usage(path.parent).free<2*1024**3:status='Загрузка приостановлена · свободно меньше 2 ГБ'
                    await asyncio.sleep(3)
                    continue
                uid,url,h=job
                if not python.is_file():raise RuntimeError('OCR runtime missing')
                if not proc or proc.returncode is not None:
                    proc=await asyncio.create_subprocess_exec(str(python),'-B',str(ml.ROOT/'ocr_engine.py'),
                        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                        limit=2**21,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                status='Распознавание №'+uid
                raw,_=await asyncio.to_thread(raw_photo,h)
                import radar, ai_scope
                if radar.DB.exists():
                    with readonly(radar.DB) as inventory:
                        if not ai_scope.allowed(inventory,uid):continue
                result=await asyncio.wait_for(scan(proc,raw,cfg),180)
                if result.get('pause'):
                    status='Пауза · нагрузка на ПК'
                    await asyncio.sleep(12)
                    continue
                if result.get('error'):raise ValueError(result['error'])
                with db() as c:
                    c.execute('UPDATE originals SET report=? WHERE hash=?',(ml.pack(result),h))
                    c.execute('UPDATE links SET priority=0 WHERE hash=?',(h,))
                await asyncio.sleep(.25)
            except Exception as exc:
                status='Повтор позже · '+type(exc).__name__
                logging.warning('Photo OCR: %s',type(exc).__name__)
                if proc and proc.returncode is None:
                    await stop_process(proc)
                proc=None
                if job:
                    with db() as c:c.execute('UPDATE links SET retry=? WHERE uid=? AND url=?',(time.time()+900,*job[:2]))
                await asyncio.sleep(3)
    finally:
        downloader.cancel()
        await asyncio.gather(downloader,return_exceptions=True)
        await stop_process(proc)
