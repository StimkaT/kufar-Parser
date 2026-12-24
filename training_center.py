"""Training center API for the local Kufar UI."""
import json, sqlite3, subprocess, threading, time, uuid
from collections import Counter
from contextlib import closing
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
import httpx
import training_data as td
import ml_core as ml
import product_class
import buyout

router=APIRouter()
router.include_router(buyout.router)
lock=threading.Lock()
python=td.AI/'lora-env/Scripts/python.exe'
active=('Запуск','Обучение','Проверка')

@router.get('/training.js')
def script():
    return FileResponse(td.ROOT/'training.js',media_type='text/javascript')

@router.get('/training.css')
def style():
    return FileResponse(td.ROOT/'training.css',media_type='text/css')

def runtime():
    conf=dict(ml.DEFAULTS)
    adapter=''
    state={}
    previous=None
    if td.RADAR.exists():
        with td.ro(td.RADAR) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='ml_config'").fetchone():
                conf=ml.config(db)
                state=ml.setting(db,'state',{})
                adapter=ml.setting(db,'training_adapter','')
                previous=ml.setting(db,'training_previous')
    try:
        tags=httpx.get(ml.ENDPOINT+'/api/tags',timeout=1,trust_env=False).json()['models']
        models=[m['name'] for m in tags if m['name'] in ('qwen3:4b','qwen3:1.7b','qwen3-embedding:0.6b')]
    except (httpx.HTTPError,ValueError,KeyError,TypeError):
        models=None
    return dict(config=conf,adapter=adapter,previous=bool(previous),models=models,
        model=td.clean(state.get('model')),updated=td.when(state['updated']) if state.get('updated') else '',
        message=td.clean(state.get('message')),python=python.exists(),
        base=(td.AI/'qwen17-pilot/model.safetensors.index.json').exists())

def alive(pid):
    import os
    if os.name!='nt':
        try:
            os.kill(pid,0)
            return True
        except ProcessLookupError:
            return False
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.restype=wintypes.HANDLE
    handle=kernel.OpenProcess(0x100000,False,pid)
    if not handle:
        return ctypes.get_last_error()!=87
    try:
        return kernel.WaitForSingleObject(wintypes.HANDLE(handle),0)!=0
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))

def reconcile(db):
    for name,ts,state,raw in db.execute('SELECT id,stamp,state,metrics FROM runs WHERE state IN (?,?,?)',active):
        pid=json.loads(raw).get('pid')
        if (pid and not alive(pid)) or (not pid and time.time()-ts>180):
            if db.execute("UPDATE runs SET state='Прервано' WHERE id=? AND state=? AND metrics=?",
                          (name,state,raw)).rowcount:
                td.log(db,name+' · Процесс завершился до окончания проверки')

def summary(db):
    reconcile(db)
    rows,tests,history,errors=td.dataset(db,compact=True)
    counts=Counter(r['status'] for r in rows)
    categories={}
    for row in rows:
        for name in row['profiles']:
            c=categories.setdefault(name,Counter())
            c['total']+=1
            c[row['status']]+=1
    runs=[dict(name=i,date=td.when(ts),state=s,params=json.loads(p),metrics=json.loads(m),
               available=td.available(i)) for i,ts,s,p,m in db.execute('SELECT * FROM runs ORDER BY stamp DESC')]
    events=[[td.when(ts),msg] for ts,msg in db.execute('SELECT * FROM events ORDER BY stamp DESC LIMIT 200')]
    return dict(counts=counts,total=len(rows),controls=len(tests),categories=categories,
        history=history,errors=errors,runs=runs,events=events,labels=sum(bool(r['answer']) for r in rows if r['status']!='test'),
        settings=ml.setting(db,'training',td.DEFAULT),runtime=runtime(),
        manual=sum(r['status']=='ready' and r['origin'] in ('manual','radar') for r in rows))

@router.get('/api/training')
def overview():
    try:
        with td.center() as db:
            return dict(summary(db), productClasses=product_class.stats(td))
    except sqlite3.Error:
        raise HTTPException(503,'База недоступна. Проверьте каталог данных и повторите.')

@router.get('/api/training/items')
def items(offset:int=0,q:str='',category:str='',status:str='',limit:int=50,group:str='',priority:bool=False,anchor:str=''):
    require(1<=limit<=500 and offset>=0,'На странице допускается от 1 до 500 лотов')
    with td.center() as db:
        rows=td.dataset(db,compact=True)[0]
    matches=[r for r in rows if (not category or category in r['profiles']) and (not group or group==r["group"])
             and (not status or r['status']==status) and q.casefold() in (r['title']+' '+r['uid']).casefold()]
    def uncertain(r):
        card=buyout.OFFERS.get(r['uid'],({},))[0]
        confidence=((card.get('market') or {}).get('current') or card.get('estimate') or {}).get('confidence')
        return {None:0,'низкая':1,'средняя':2,'высокая':3}.get(confidence,0)
    if priority:matches.sort(key=uncertain)
    if anchor:
        offset=next((i//limit*limit for i,r in enumerate(matches) if r['uid']==anchor),offset)
    offset=min(offset,max(0,(len(matches)-1)//limit*limit))
    page=matches[offset:offset+limit]
    if page:
        ids=[r['uid'] for r in page]
        marks=','.join('?'*len(ids))
        photos={}
        parsed={}
        with td.ro(td.MARKET) as src:
            cards={str(k):json.loads(v) for k,v in src.execute(f'SELECT ad_id,snapshot FROM favorites WHERE ad_id IN ({marks})',ids)}
            if src.execute("SELECT 1 FROM sqlite_master WHERE name='gallery'").fetchone():
                for u,k in src.execute(f'SELECT f.ad_id,g.id FROM favorites f JOIN gallery g ON g.fid=f.id WHERE f.ad_id IN ({marks}) AND g.photo IS NOT NULL ORDER BY g.id',ids):
                    photos.setdefault(str(u),[]).append('/api/market/photos/'+str(k))
        if td.RADAR.exists():
            with td.ro(td.RADAR) as src:
                if src.execute("SELECT 1 FROM sqlite_master WHERE name='ml_items'").fetchone():
                    parsed=dict(src.execute(f'SELECT uid,parsed FROM ml_items WHERE uid IN ({marks})',ids))
        for r in page:
            uid=r['uid']
            card=cards.get(uid,{})
            url=card.get('image_url') or ''
            r.update(body=td.clean(card.get('description')),photos=photos.get(uid) or ([url] if url.startswith(('https://','/api/')) else []),
                price=card.get('price_byn'),parsed=td.fields(parsed.get(uid)),confidence=uncertain(r))
    next_uid=next((x['uid'] for x in matches[offset+limit:] if x['status'] in ('pending','ready')),'')
    return dict(total=len(matches),offset=offset,rows=page,nextUid=next_uid)

def require(ok,msg='Проверьте параметры'):
    if not ok:
        raise HTTPException(400,msg)

def label_row(db,uid,radar=False):
    require(isinstance(uid,str) and 0<len(uid)<=100,'Неверный номер объявления')
    row=next((x for x in td.dataset(db,compact=True,requested_uid=uid if radar else None)[0] if x['uid']==uid),None)
    require(row is not None,'Объявление отсутствует в активной аналитике')
    require(row['status']!='test','Контрольный пример исключён из обучения')
    require(row['status']!='duplicate','Дубликат уже есть в датасете')
    require(row['status'] in ('ready','pending'),'Для разметки нужны заголовок и описание')
    return row

@router.get('/api/training/label')
def get_label(uid:str):
    with td.center() as db:
        row=label_row(db,uid,True)
        return dict(answer=row['answer'],origin=row['origin'])

def save_label(db,body):
    uid=body.get('uid')
    row=label_row(db,uid,'expected' in body)
    if 'expected' in body:
        require(body['expected']==row['answer'],'Разметка изменилась. Откройте лот заново и сравните данные')
    try:
        obj=td.normalize_answer(body.get('answer'))
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from exc
    db.execute('INSERT OR REPLACE INTO corrections VALUES(?,?,?)',(uid,ml.pack(obj),time.time()))
    td.log(db,'Проверена разметка №'+uid)

def switch(body):
    require(td.RADAR.exists(),'Сначала откройте Радар')
    with closing(sqlite3.connect(td.RADAR,timeout=5)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        current=dict(config=ml.config(db),adapter=ml.setting(db,'training_adapter',''))
        nxt=ml.setting(db,'training_previous') if body['op']=='rollback' else body
        require(nxt and isinstance(nxt.get('adapter'),str))
        name=nxt['adapter']
        if name:
            require(td.available(name) and python.exists() and nxt['config']['memory']>=10,
                    'LoRA требует установленный адаптер, окружение и лимит от 10 ГБ')
        if current['adapter']!=name:
            import passport_versions
            passport_versions.switch(db,body['op']=='rollback')
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='parse_retry'").fetchone():
                db.execute('DELETE FROM parse_retry')
        ml.control(db,dict(op='settings',settings=nxt['config']))
        previous=ml.setting(db,'training_previous') or {}
        if current['adapter']!=name or previous.get('adapter',name)==name:
            ml.put(db,'training_previous',current)
        ml.put(db,'training_adapter',name)
        return 'Модель и настройки · '+(name or 'Ollama / '+nxt['config']['mode'])

def launch(db):
    reconcile(db)
    settings=ml.setting(db,'training',td.DEFAULT)
    n=settings['target']
    require(python.exists() and (td.AI/'qwen17-pilot/model.safetensors.index.json').exists(),'Не установлено окружение LoRA')
    rows,tests,*_=td.dataset(db)
    import photo_ocr
    verified=photo_ocr.approvals()
    for r in rows:
        accepted=verified.get(r['uid'])
        if accepted and r['status']=='ready':
            evidence='Фото (проверено): '+', '.join(k+' '+v for k,v in accepted.items())
            r['body']=td.clean(evidence)[:260]+chr(10)+r['body']
    pool=sorted([r for r in rows if r['status']=='ready'],key=lambda r:r['origin'] not in ('manual','radar'))[:n]
    require(len(pool)==n and len(tests)==20,'Недостаточно размеченных примеров или контрольных лотов')
    require(not db.execute('SELECT 1 FROM runs WHERE state IN (?,?,?)',active).fetchone(),'Обучение уже выполняется')
    name='run-'+uuid.uuid4().hex[:12]
    db.execute('INSERT INTO runs VALUES(?,?,?,?,?)',(name,time.time(),'Запуск',ml.pack(settings),'{}'))
    db.executemany('INSERT INTO samples VALUES(?,?,?,?,?,?)',
        [(name,r['uid'],r['title'],r['body'][:600],ml.pack(r['answer']),'pool') for r in pool]+
        [(name,*test,'test') for test in tests.values()])
    td.log(db,'Запуск '+name+' · '+str(n))
    db.commit()
    def supervise():
        try:
            proc=subprocess.run([str(python),'-B',str(td.ROOT/'training_jobs.py'),name],
                cwd=td.ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            reason='Код завершения '+str(proc.returncode)
        except OSError:
            reason='Ошибка запуска Python'
        with td.center() as c:
            if c.execute('UPDATE runs SET state=? WHERE id=? AND state IN (?,?,?)',(reason,name,*active)).rowcount:
                td.log(c,name+' · '+reason)
    threading.Thread(target=supervise,daemon=True).start()
    return name

@router.post('/api/training')
def action(body:dict,request:Request):
    require(request.headers.get('x-kufar')=='2','Недопустимый запрос')
    op=body.get('op')
    if op in ('start','switch','rollback'):
        require(body.get('confirmed') is True,'Требуется подтверждение')
    try:
        with lock,td.center() as db:
            if op=='label':
                save_label(db,body)
            elif op=='settings':
                p=body['settings']
                require(isinstance(p,dict) and set(p)==set(td.DEFAULT) and p['target'] in td.STAGES
                        and type(p['target']) is int and type(p['threads']) is int and 1<=p['threads']<=8
                        and p['rate'] in (0.00005,0.0001,0.0002))
                ml.put(db,'training',p)
                td.log(db,f"Цель {p['target']} · CPU {p['threads']} · lr {p['rate']}")
            elif op in ('switch','rollback'):
                td.log(db,switch(body))
            elif op=='start':
                return dict(run=launch(db))
            else:
                raise HTTPException(400,'Неизвестная операция')
    except (KeyError,ValueError,TypeError):
        raise HTTPException(400,'Проверьте настройки')
    except sqlite3.Error:
        raise HTTPException(503,'Не удалось сохранить данные')
    return dict(ok=True)
