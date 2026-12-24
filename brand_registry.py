"""Manufacturer registry. External calls run outside SQLite write transactions."""
import json
import re
import time
import uuid
from urllib.parse import quote

import model_catalog as cat
import catalog_sources as src

SCHEMA="""
CREATE TABLE IF NOT EXISTS factory_brands(
 key TEXT PRIMARY KEY,data TEXT NOT NULL,hits INTEGER DEFAULT 0,unknown INTEGER DEFAULT 0,
 due REAL DEFAULT 0,token TEXT DEFAULT '',stamp REAL DEFAULT 0,note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS factory_turn(id INTEGER PRIMARY KEY,n INTEGER);
INSERT OR IGNORE INTO factory_turn VALUES(1,0);
"""

def defaults(key,name):
    hosts=src.TRUST.get(key,())
    return dict(name=name,aliases=[a for a,b in cat.BASE.items() if b==key],
                site='https://'+hosts[0]+'/' if hosts else '',candidate='',feed='',manual='',
                enabled=True,categories=[])

def register(db,stats):
    db.execute('UPDATE factory_brands SET hits=0,unknown=0 WHERE hits>0')
    for key,(name,n,u) in stats.items():
        db.execute("""INSERT INTO factory_brands(key,data,hits,unknown) VALUES(?,?,?,?)
          ON CONFLICT(key) DO UPDATE SET hits=excluded.hits,unknown=excluded.unknown""",
          (key,json.dumps(defaults(key,name)),n,u))

def records(db):
    mapping=cat.aliases(db)
    counts={}
    for x in cat.entries(db):
        k=cat.brand(x['brand'],mapping)
        counts[k]=counts.get(k,0)+1
    return [dict(json.loads(data),key=k,hits=n,unknown=u,count=counts.get(k,0),stamp=t,note=r)
            for k,data,n,u,t,r in db.execute('SELECT key,data,hits,unknown,stamp,note FROM factory_brands ORDER BY hits DESC,key')]

def edit(db,body):
    key=body.get('key')
    if not isinstance(key,str):
        raise ValueError('Не указана марка')
    row=db.execute('SELECT data FROM factory_brands WHERE key=?',(key,)).fetchone()
    if not row:
        raise ValueError('Марка не найдена')
    cfg=json.loads(row[0])
    names=body.get('aliases',[])
    cats=body.get('categories',[])
    if (not isinstance(names,list) or len(names)>25 or not isinstance(cats,list)
            or any(not isinstance(c,str) or c not in cat.FIELDS for c in cats)):
        raise ValueError('Проверьте категории и варианты написания')
    mapping=cat.aliases(db)
    reserved={r[0] for r in db.execute('SELECT key FROM factory_brands')}
    reserved.update(cat.code(x['brand']) for x in cat.entries(db))
    for name in names:
        if not isinstance(name,str) or not re.fullmatch(r'[\w.+& -]{2,45}',name) or len(cat.code(name))<2:
            raise ValueError('Проверьте написание марки')
        a=cat.code(name)
        if a in reserved or mapping.get(a,key)!=key:
            raise ValueError('Вариант уже занят другой маркой')
    for field in ('site','feed','manual'):
        url=body.get(field,'')
        if not isinstance(url,str):
            raise ValueError('Проверьте ссылку')
        if url:
            src.validate_url(url)
        cfg[field]=url
    if cfg['site'] and not body.get('verified') is True:
        raise ValueError('Подтвердите официальный домен')
    for url in (cfg['feed'],cfg['manual']):
        if url and (not cfg['site'] or src.validate_url(url).hostname!=src.validate_url(cfg['site']).hostname):
            raise ValueError('Ссылка должна вести на подтверждённый домен')
    cfg.update(aliases=sorted(set(names).union(a for a,k in cat.BASE.items() if k==key)),
               categories=cats,enabled=body.get('enabled') is True)
    if cfg['site']:
        cfg['candidate']=''
    db.execute("UPDATE factory_brands SET data=?,token='',due=0,note='',stamp=? WHERE key=?",
               (json.dumps(cfg),time.time(),key))
    db.execute("""UPDATE factory_queue SET state='queued',token='',due=0 WHERE brand=?
                  AND state IN ('working','unsupported','missing','retry')""",(key,))
    return dict(ok=True)

def discover(key):
    # P856 provides a candidate only. A matching name is insufficient for trust.
    base='https://www.wikidata.org/'
    data=json.loads(src.download(base+'w/api.php?action=wbsearchentities&language='+('en' if key.isascii() else 'ru')+'&format=json&limit=5&search='+quote(key)))
    for x in data.get('search',[]):
        if cat.code(x.get('label'))!=key or not re.fullmatch(r'Q\d+',x.get('id','')):
            continue
        q=x['id']
        info=json.loads(src.download(base+'wiki/Special:EntityData/'+q+'.json'))
        for p in info['entities'][q]['claims'].get('P856',[]):
            url=p['mainsnak'].get('datavalue',{}).get('value','')
            if isinstance(url,str) and url.startswith('https://'):
                if '/' not in url[8:]:
                    url+='/'
                src.validate_url(url)
                return url
        break
    return ''

def eligible(cfg,category):
    return cfg['enabled'] and (not cfg['categories'] or category in cfg['categories'])

def reserve(db,opts,now):
    for k,data in db.execute('SELECT key,data FROM factory_brands WHERE due<=? ORDER BY due,hits DESC,key',(now,)):
        cfg=json.loads(data)
        if not cfg['enabled']:
            continue
        if opts['manufacturer'] and cfg['feed']:
            source='feed'
        elif k=='stihl' and opts['manuals']:
            source='stihl'
        elif opts['manufacturer'] and not cfg['site'] and not cfg['candidate']:
            source='search'
        else:
            continue
        token=uuid.uuid4().hex
        db.execute('UPDATE factory_brands SET token=?,due=? WHERE key=?',(token,now+1800,k))
        db.execute('UPDATE factory_config SET next_run=? WHERE id=1',(now+opts['interval'],))
        return dict(brand=k,source=source,cfg=cfg,token=token),opts

def products(key,cfg,source):
    if source=='stihl':
        seen=set()
        for _,match in src.stihl_rows():
            model=cat.code(match[1])
            if model in seen:
                continue
            seen.add(model)
            category='Цепная пила' if model.startswith('ms') else 'Техника для покоса'
            yield model,category,src.stihl(dict(model=model,category=category))
        return
    url=cfg['feed']
    raw=src.download(url).decode('utf-8-sig')
    if not raw:
        raise ValueError('Пустой каталог')
    blocks=re.findall(r'<script\b[^>]*type=["\x27]application/ld[+]json["\x27][^>]*>(.*?)</script>',raw,re.I|re.S)
    groups={}
    for block in blocks or [raw]:
        obj=json.loads(block)
        rows=obj if isinstance(obj,list) else obj.get('itemListElement',obj.get('@graph',[obj]))
        for x in rows:
            if not isinstance(x,dict):
                continue
            x=x.get('item',x)
            if not isinstance(x,dict) or x.get('@type')!='Product':
                continue
            model=cat.code(x.get('model',''))
            category=x.get('category')
            if not (isinstance(category,str) and category in cat.FIELDS and
                    re.fullmatch(r'[\w./+-]{2,40}',model) and re.search(r'\d',model)):
                continue
            job=dict(brand=key,model=model,category=category,hosts=(src.validate_url(cfg['site']).hostname,))
            docs=src.structured(job,url,'manufacturer','<script type="application/ld+json">'+json.dumps(x)+'</script>')
            if docs:
                groups.setdefault(model,[]).append((category,docs))
            if len(groups)>2000:
                raise ValueError('Разделите каталог')
    for model,variants in groups.items():
        if len(variants)==1:
            yield model,*variants[0]

def process(db,job,auto=None):
    if auto is None:
        import catalog_auto as auto
    key,cfg,source=job['brand'],job['cfg'],job['source']
    state,delay,rows='manual',604800,[]
    try:
        if source=='search':
            cfg['candidate']=discover(key)
            note='Проверьте официальный сайт' if cfg['candidate'] else 'Сайт не найден'
            state='review' if cfg['candidate'] else 'missing'
        else:
            rows=list(products(key,cfg,source))
            note='Получено моделей: '+str(len(rows))
            state='missing'
    except Exception as exc:
        note='Источник недоступен: '+type(exc).__name__
        state,delay='retry',3600
    with db:
        db.execute('BEGIN IMMEDIATE')
        opts=auto.options(db)
        if not auto.active(opts) or not db.execute('SELECT 1 FROM factory_brands WHERE key=? AND token=?',
                                                   (key,job['token'])).fetchone():
            return
        mapping=cat.aliases(db)
        known={p for x in cat.entries(db) for p in cat.keys(x,mapping)}
        blocked={m:(s,c) for m,s,c in db.execute('SELECT model,state,category FROM factory_queue WHERE brand=?',(key,))}
        rows.sort(key=lambda r:r[0] not in blocked)
        added=0
        for model,category,docs in rows:
            if (not eligible(cfg,category) or (key,model) in known or not docs or
                    model in blocked and blocked[model][1]!=category or
                    blocked.get(model,('queued',))[0] not in ('queued','missing','unsupported','retry')):
                continue
            values,urls={},{}
            for d in docs:
                if not d['auto'] or any(k in values and not cat.equivalent(values[k],v) for k,v in d['facts'].items()):
                    auto.event(db,key,model,'conflict','Проверьте каталог',docs[:10])
                    break
                values.update(d['facts'])
                urls.update(dict.fromkeys(d['facts'],d['url']))
            else:
                if added>=10:
                    delay=opts['interval']
                    break
                item=cat.save(db,dict(brand=cfg['name'],model=model.upper(),category=category,
                                      facts=values,url=docs[0]['url']))
                auto.proof(db,item,urls)
                auto.event(db,key,model,'added','Каталог производителя',docs)
                db.execute('DELETE FROM factory_queue WHERE brand=? AND model=?',(key,model))
                added+=1
                known.add((key,model))
        if rows:
            note+=' · добавлено '+str(added)
            state='added' if added else 'manual'
        now=time.time()
        db.execute("UPDATE factory_brands SET data=?,note=?,stamp=?,due=?,token='' WHERE key=?",
                   (json.dumps(cfg),note,now,now+delay,key))
        auto.event(db,key,'',state,note,[])
        return state
