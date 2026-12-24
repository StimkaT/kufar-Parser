"""SQLite-backed enrichment. Network and document work never hold a DB transaction."""
import asyncio
from contextlib import closing
import json
import logging
import re
import time
import uuid

import catalog_sources as src
import brand_registry as brands
import model_catalog as cat

SCHEMA = brands.SCHEMA + """
CREATE TABLE IF NOT EXISTS factory_config(id INTEGER PRIMARY KEY, options TEXT, next_run REAL, revision INTEGER);
CREATE TABLE IF NOT EXISTS factory_queue(
 brand TEXT, model TEXT, title TEXT, category TEXT, hits INTEGER, state TEXT,
 due REAL DEFAULT 0, attempt INTEGER DEFAULT 0, token TEXT DEFAULT '',
 reason TEXT DEFAULT '', docs TEXT DEFAULT '[]', PRIMARY KEY(brand,model));
CREATE INDEX IF NOT EXISTS factory_due ON factory_queue(state,due);
CREATE TABLE IF NOT EXISTS factory_events(
 id INTEGER PRIMARY KEY, stamp REAL, brand TEXT, model TEXT, state TEXT, reason TEXT, docs TEXT);
CREATE TABLE IF NOT EXISTS factory_proof(
 item INTEGER PRIMARY KEY, stamp REAL, fields TEXT);
"""
DAY=86400


def options(db):
    row=db.execute('SELECT options FROM factory_config WHERE id=1').fetchone()
    return {**src.DEFAULTS,**(json.loads(row[0]) if row else {})}


def configure(db,values):
    opts=src.validate(values)
    prev=options(db)
    db.execute("""INSERT INTO factory_config VALUES(1,?,0,1) ON CONFLICT(id)
                  DO UPDATE SET options=excluded.options,next_run=0,revision=revision+1""",
               (json.dumps(opts),))
    db.execute("UPDATE factory_queue SET state='queued',token='',due=0 WHERE state='working'")
    db.execute("UPDATE factory_brands SET token='',due=0 WHERE token!=''")
    if any(prev[k]!=opts[k] for k in ('sources','manufacturer','manuals','dealer','independent','ai')):
        db.execute("""UPDATE factory_queue SET state='queued',reason='',due=0,attempt=0
                      WHERE state IN ('missing','retry','unsupported')""")
    return opts


def sync(db):
    mapping=cat.aliases(db)
    translate=cat.translator(mapping)
    items=cat.entries(db)
    known={p for x in items for p in cat.keys(x,mapping)}
    stats={cat.brand(x['brand'],mapping):[x['brand'],0,0] for x in items}
    fixes=cat.corrections(db)
    counts={}
    for uid,body,raw in db.execute("SELECT uid,body,result FROM ml_items WHERE length(result)>2"):
        facts=cat.canonical(json.loads(raw).get('facts') or {})
        facts.update(cat.canonical(fixes.get(uid,{})))
        b,m=(str(facts.get(k,('',''))[1] or '').strip() for k in ('бренд','модель'))
        title=translate(cat.norm((json.loads(body or '{}') or {}).get('title') or ''))
        brand=cat.brand(b,mapping)
        key=brand,cat.code(m)
        if (re.fullmatch(r'[\w.+&-]{2,45}',brand) and len(b)<=60 and re.search(r'[a-zа-я]',brand)
                and brand not in ('нет','неизвестно','unknown','другое','безбренда','none')
                and (brand in stats or re.search(r'(?<!\w)'+re.escape(brand)+r'(?!\w)',title))):
            record=stats.setdefault(brand,[b,0,0])
            record[1]+=1
            record[2]+=int(key not in known)
        if not m or max(len(b),len(m))>80 or key in known:
            continue
        entry=counts.setdefault(key,[b+' '+m,0,set(),False])
        entry[1]+=1
        kind=cat.detect(title)
        if kind:
            entry[2].add(kind)
        if key[0] and key[0] in cat.code(title) and not cat.ACCESSORY.search(title) and not re.search(r'\b(?:для|аналог|копия|реплика|подделка)\b',title):
            if (re.search(
                    r'(?<!\w)'+r'\s*'.join(map(re.escape,key[1]))+r'(?![\w/+-])'
                    r'(?!\s+(?:[a-z]{1,3}|plus|max|pro)\b)',title)):
                entry[3]=True
    rows=[]
    for (b,m),(name,hits,kinds,seen) in counts.items():
        valid=bool(re.fullmatch(r'[\w./+-]{2,40}',m) and re.search(r'\d',m)
                   and b and len(kinds)==1 and seen)
        reason='' if valid else 'Уточните марку, индекс и категорию'
        rows.append((b,m,name,next(iter(kinds)) if len(kinds)==1 else '',hits,
                     'queued' if valid else 'review',reason))
    with db:
        db.execute('BEGIN IMMEDIATE')
        brands.register(db,stats)
        db.execute('UPDATE factory_queue SET hits=0 WHERE hits>0')
        db.executemany("""INSERT INTO factory_queue(brand,model,title,category,hits,state,reason)
            VALUES(?,?,?,?,?,?,?) ON CONFLICT(brand,model) DO UPDATE SET hits=excluded.hits,
            title=excluded.title,category=excluded.category""",rows)
        db.execute("""UPDATE factory_queue SET state='queued',reason='',due=0
            WHERE state='review' AND reason='Уточните марку, индекс и категорию'
            AND (brand,model) IN (SELECT brand,model FROM factory_queue WHERE hits>0)""")
        db.executemany("""UPDATE factory_queue SET state='review',token='',reason=?
            WHERE brand=? AND model=? AND state NOT IN ('conflict','dismissed')""",
            [(r[6],r[0],r[1]) for r in rows if r[5]=='review'])
        db.execute("DELETE FROM factory_queue WHERE hits=0")
    return len(rows)


def active(opts):
    h=time.localtime().tm_hour
    a,b=opts['start'],opts['end']
    return opts['enabled'] and (a<=h<b if a<b else h>=a or h<b)


def claim(db):
    with db:
        db.execute('BEGIN IMMEDIATE')
        opts=options(db)
        now=time.time()
        if not active(opts) or db.execute('SELECT next_run FROM factory_config WHERE id=1').fetchone()[0]>now:
            return
        if db.execute("SELECT 1 FROM factory_brands WHERE token!='' AND due>?",(now,)).fetchone():
            return
        if db.execute("SELECT 1 FROM factory_queue WHERE state='working' AND due>?",(now,)).fetchone():
            return
        rows=db.execute("""SELECT brand,model,category,attempt FROM factory_queue
          WHERE state IN ('queued','retry','missing','working') AND due<=? AND hits>0
          ORDER BY hits DESC,attempt,brand,model""",(now,)).fetchall()
        allowed={cat.code(x['brand']) for x in opts['sources'] if opts[x['kind']]}
        if opts['manufacturer']:
            allowed.update(('makita','dewalt'))
        if opts['manuals']:
            allowed.add('stihl')
        mapping=cat.aliases(db)
        known={p for x in cat.entries(db) for p in cat.keys(x,mapping)}
        configs={k:json.loads(v) for k,v in db.execute('SELECT key,data FROM factory_brands')}
        db.execute('UPDATE factory_turn SET n=n+1')
        if db.execute('SELECT n%4 FROM factory_turn').fetchone()[0]==0:
            task=brands.reserve(db,opts,now)
            if task:
                return task
        for b,m,k,n in rows:
            cfg=configs.get(b)
            if cfg and not brands.eligible(cfg,k):
                continue
            if (b,m) in known:
                db.execute('DELETE FROM factory_queue WHERE brand=? AND model=?',(b,m))
                continue
            if cfg and cfg['manual'] and opts['manuals']:
                opts['sources'].append(dict(brand=b,url=cfg['manual'],kind='manuals'))
                allowed.add(b)
            if b not in allowed:
                db.execute("UPDATE factory_queue SET state='unsupported',reason='Добавьте источник марки' WHERE brand=? AND model=?",(b,m))
                continue
            token=uuid.uuid4().hex
            db.execute("UPDATE factory_queue SET state='working',token=?,due=? WHERE brand=? AND model=?",
                       (token,now+1800,b,m))
            db.execute('UPDATE factory_config SET next_run=? WHERE id=1',(now+opts['interval'],))
            hosts=(src.validate_url(cfg['site']).hostname,) if cfg and cfg['site'] else ()
            return dict(brand=b,model=m,category=k,attempt=n,token=token,hosts=hosts),opts
        return brands.reserve(db,opts,now)


def event(db,b,m,state,reason,docs):
    db.execute('INSERT INTO factory_events(stamp,brand,model,state,reason,docs) VALUES(?,?,?,?,?,?)',
               (time.time(),b,m,state,reason,json.dumps(docs)))
    db.execute('DELETE FROM factory_events WHERE id <= (SELECT max(id)-2000 FROM factory_events)')


def proof(db,item,fields):
    db.execute('INSERT OR REPLACE INTO factory_proof VALUES(?,?,?)',
               (item['id'],time.time(),json.dumps(fields)))


def manual(db,item):
    b,m=cat.keys(item)[0]
    proof(db,item,{k:item['url'] for k in item['facts']})
    for key in cat.keys(item):
        db.execute('DELETE FROM factory_queue WHERE brand=? AND model=?',key)
    event(db,b,m,'manual','Сохранено вручную',[src.evidence(item['url'],item['facts'],False,'manual')])


def finish(db,job,docs,errors):
    b,m,k=job['brand'],job['model'],job['category']
    values={}
    fields={}
    conflict=False
    for doc in docs:
        for name,value in doc['facts'].items():
            if name in values and not cat.equivalent(values[name],value):
                conflict=True
            values.setdefault(name,value)
            if doc['auto'] and name in cat.FIELDS.get(k,[]):
                fields.setdefault(name,doc['url'])
    attempt=job['attempt']+1
    due=0
    if len(docs)>60:
        docs=docs[:60]
        conflict=True
    if conflict:
        state,reason='conflict','Источники расходятся'
    elif errors:
        state,reason='retry','Ошибка источника · '+', '.join(sorted(set(errors)))
        due=time.time()+min(DAY,300*2**min(attempt-1,9))
    elif not docs:
        state,reason='missing','Не найдено, повтор через 7 дней'
        due=time.time()+7*DAY
    elif not fields or any(not x['auto'] for x in docs):
        state,reason='review','Сверьте модификацию и документ'
    else:
        state,reason='added','Подтверждено производителем'
    with db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute("SELECT token,category FROM factory_queue WHERE brand=? AND model=?",(b,m)).fetchone()
        if not row or row[0]!=job['token']:
            return
        if row[1]!=k or not active(options(db)):
            db.execute("UPDATE factory_queue SET state='queued',token='',due=0 WHERE brand=? AND model=?",(b,m))
            return
        mapping=cat.aliases(db)
        if any((b,m) in cat.keys(x,mapping) for x in cat.entries(db)):
            db.execute('DELETE FROM factory_queue WHERE brand=? AND model=?',(b,m))
            return
        if state=='added':
            item=cat.save(db,dict(brand=b.upper() if b=='stihl' else b.title(),model=m.upper(),
                   category=k,facts=values,url=next(iter(fields.values()))))
            proof(db,item,fields)
            db.execute('DELETE FROM factory_queue WHERE brand=? AND model=?',(b,m))
        else:
            db.execute("""UPDATE factory_queue SET state=?,reason=?,docs=?,token='',due=?,attempt=?
                WHERE brand=? AND model=?""",(state,reason,json.dumps(docs),due,attempt,b,m))
        event(db,b,m,state,reason,docs)
        return state


def status(db):
    jobs=[dict(brand=b,model=m,category=k,count=n,state=s,reason=r,docs=json.loads(d),due=t)
          for b,m,k,n,s,r,d,t in db.execute("""SELECT brand,model,category,hits,state,reason,docs,due
            FROM factory_queue WHERE hits>0 ORDER BY hits DESC,brand,model""")]
    history=[dict(stamp=t,brand=b,model=m,state=s,reason=r,docs=json.loads(d))
             for t,b,m,s,r,d in db.execute('SELECT stamp,brand,model,state,reason,docs FROM factory_events ORDER BY id DESC LIMIT 200')]
    return dict(brands=brands.records(db),jobs=jobs,history=history,settings=options(db))


def step(db):
    task=claim(db)
    if task:
        job,opts=task
        if 'source' in job:
            return brands.process(db,job)
        try:
            docs,errors=src.lookup(job,opts)
        except Exception as exc:
            docs,errors=[],[type(exc).__name__]
        return finish(db,job,docs,errors)


async def worker(database):
    last=0
    def cycle(scan):
        with closing(database()) as db:
            if scan:
                sync(db)
            step(db)
    while True:
        try:
            scan=time.monotonic()-last>=900 or not last
            await asyncio.to_thread(cycle,scan)
            if scan:
                last=time.monotonic()
        except Exception as exc:
            logging.warning('Справочник · %s',type(exc).__name__)
        await asyncio.sleep(10)
