"""Local training datasets. No writes to pilot files or collected ads."""
import json, re, sqlite3, time, math
from pathlib import Path
from contextlib import closing, contextmanager
from datetime import datetime
import ml_core as ml
import product_class as pc

ROOT = ml.ROOT
AI = ROOT / '.ai'
MARKET = ROOT / 'data/market.sqlite3'
RADAR = ROOT / 'data/radar.sqlite3'
CENTER = AI / 'training.sqlite3'
STAGES = [100, 500, 1000, 2000, 5000, 10000]
DEFAULT = dict(target=1000, threads=4, rate=0.0001)
SENSITIVE = re.compile(r'https?://\S+|\S+@\S+|\+?\d[\d ()-]{8,}\d|(?:пароль|токен|ключ доступа|password|api[_ -]?key|secret|bearer|token)\s*[:= ]+\S+|[\w-]{36,}|\w+://\S+',re.I)

def clean(text):
    return SENSITIVE.sub('…',str(text or '')).strip()

def norm(text):
    return re.sub(r'[\W_]+','',text.casefold().replace('ё','е'))

def ro(path):
    return closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=3))

@contextmanager
def center():
    AI.mkdir(exist_ok=True)
    with closing(sqlite3.connect(CENTER,timeout=5)) as db, db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS ml_config(k TEXT PRIMARY KEY,v TEXT);
        CREATE TABLE IF NOT EXISTS corrections(uid TEXT PRIMARY KEY,answer TEXT,stamp REAL);
        CREATE TABLE IF NOT EXISTS events(stamp REAL,message TEXT);
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,stamp REAL,state TEXT,params TEXT,metrics TEXT);
        CREATE TABLE IF NOT EXISTS samples(run TEXT,uid TEXT,title TEXT,description TEXT,answer TEXT,split TEXT,PRIMARY KEY(run,uid));
        """)
        yield db

def log(db,message):
    db.execute('INSERT INTO events VALUES(?,?)',(time.time(),message))

def when(ts):
    return datetime.fromtimestamp(ts).strftime('%d.%m.%Y %H:%M')

def pilots():
    labels, tests, history, errors = {}, {}, [], []
    for n, duration, loss, scores in [
        (100,160,[1.8052,.6269],[18,32,2]),
        (500,765,[3.0376,.3604],[19,42,7])]:
        path = AI/f'pilot{n}.sqlite3'
        adapter = AI/f'pilot{n}-lora/adapter_model.safetensors'
        history.append(dict(name=f'pilot{n}-lora',size=n,seconds=duration,loss=loss,scores=scores,
                            date=when(adapter.stat().st_mtime) if adapter.exists() else 'нет файла',
                            available=adapter.exists(),data=path.exists()))
        if not path.exists():
            continue
        with ro(path) as src:
            query = 'SELECT pos,uid,title,description,answer,split,'+("'pilot100'" if n==100 else 'origin')+' FROM pilot'
            if n==100:
                query += " UNION ALL SELECT pos,uid,title,description,answer,'test','manual' FROM unseen"
            for pos,uid,t,b,a,split,origin in src.execute(query):
                if split=='test':
                    tests[pos]=(str(uid),t,b,a)
                else:
                    labels[str(uid)]=(a,origin)
            if n==500:
                for pos,version,out in src.execute('SELECT pos,version,output FROM results ORDER BY pos'):
                    if pos not in tests:
                        continue
                    uid,t,b,a=tests[pos]
                    try:
                        if json.loads(out)==json.loads(a):
                            continue
                    except ValueError:
                        pass
                    errors.append(dict(title=clean(t),expected=clean(a),actual=clean(out)[:600],pilot=100 if version=='old' else 500))
    return labels, tests, history, errors

PRIVATE_KEY=re.compile(r'пароль|токен|ключ доступа|password|secret|token|key|телефон|адрес|контакт|e[-_ ]?mail|почта|telegram|телеграм|whatsapp|вайбер|viber',re.I)
# Only exempt complete measurements with units and short numeric groups.
MEASURE=re.compile(r'\d{1,4}(?:[.,]\d{1,3})?(?:\s*[-–—хx×/]\s*\d{1,4}(?:[.,]\d{1,3})?){1,2}\s*(?:мм|см|м|к?вт|кг|гц|мгц|об/мин|mm|cm|kg|kw|w)',re.I)

def field_error(k,v):
    if not isinstance(k,str) or not k.strip():return 'Введите название поля'
    if not re.fullmatch(r'[\w .-]{1,60}',k):return 'В названии допустимы буквы, цифры, пробел, точка, дефис и подчёркивание, до 60 символов'
    if PRIVATE_KEY.search(k) or SENSITIVE.search(k):return 'Недопустимое название или контактные данные'
    if not isinstance(v,str):return 'Нужна строка или число'
    if not v.strip():return 'Значение не должно быть пустым'
    if len(v.strip())>100:return 'Значение длиннее 100 символов'
    value=v.strip()
    if not MEASURE.fullmatch(value) and (SENSITIVE.search(value) or re.search(r'(?<!\d)(?:\+?\d[\s().-]*){9,}(?!\d)|(?:^|\s)@[a-z0-9_]{3,}|(?:t\.me|wa\.me)/',value,re.I)):
        return 'Уберите контактные данные, ссылку или секретное значение'

def normalize_answer(obj):
    if not isinstance(obj,dict) or not 1<=len(obj)<=32:
        raise ValueError('Нужен JSON-объект с 1–32 полями')
    result={}
    for i,(k,v) in enumerate(obj.items(),1):
        if type(v) in (float,int):
            if isinstance(v,float) and not math.isfinite(v):raise ValueError(f'Поле №{i} — число вне диапазона')
            v=str(v)
        problem=field_error(k,v)
        name=f'№{i}' if not k.strip() or SENSITIVE.search(k) or len(k)>60 else f'«{k}»'
        if problem:raise ValueError(f'Поле {name} — {problem}')
        if k.strip() in result:raise ValueError(f'Поле {name} повторяется')
        result[k.strip()]=v.strip()
    return result

def fields(raw):
    try:
        obj=json.loads(raw or '{}')
    except (ValueError,TypeError):
        return {}
    if not isinstance(obj,dict):
        return {}
    return {k:v.strip() for k,v in obj.items() if not field_error(k,v)}

def dataset(db, compact=False, requested_uid=None):
    labels,tests,history,errors=pilots()
    blocked={x[0] for x in tests.values()}
    prefixes={norm(clean(x[2]))[:80] for x in tests.values()}
    parsed={}
    classes={}
    held=list(db.execute("SELECT uid,title,description FROM samples WHERE split='test'"))
    blocked.update(u for u,t,b in held)
    titles={norm(clean(t)) for _,t,b in held if t}
    titles.update(norm(clean(x[1])) for x in tests.values() if x[1])
    prefixes.update(norm(clean(b))[:80] for _,t,b in held if b)
    if RADAR.exists():
        with ro(RADAR) as src:
            if src.execute("SELECT 1 FROM sqlite_master WHERE name='product_classes'").fetchone():
                classes={u:(a,m) for u,a,m in src.execute("SELECT uid,automatic,manual FROM product_classes")}
            if src.execute("SELECT 1 FROM sqlite_master WHERE name='ml_items'").fetchone():
                if not compact:parsed=dict(src.execute("SELECT uid,parsed FROM ml_items WHERE parsed IS NOT NULL"))
                for uid,a in src.execute("SELECT uid,value FROM ml_labels WHERE kind='fix'"):
                    labels[str(uid)]=(a,'radar')
    for uid,a in db.execute('SELECT uid,answer FROM corrections'):
        labels[uid]=(a,'manual')
    # Other market feeds enter the dataset only by explicit annotation.
    included={uid for uid,(_,origin) in labels.items() if origin=='manual'}
    if requested_uid:included.add(requested_uid)
    with ro(MARKET) as src:
        src.create_function('annotated',1,lambda uid:int(str(uid) in included))
        src.create_function('dataset_key',1,lambda b:norm(clean(b))[:80])
        expr="json_extract(snapshot,'$.description')"
        if compact:expr="dataset_key("+expr+")"
        raw=list(src.execute(f"""SELECT ad_id,group_concat(distinct profile),json_extract(snapshot,'$.subject'),
            {expr} FROM favorites JOIN membership ON fid=id
            WHERE disposition=0 AND (profile GLOB 'mkt_personal_*' OR (profile GLOB 'mkt_*' AND annotated(ad_id))) GROUP BY ad_id ORDER BY min(fid) DESC"""))
    rows=[]
    for uid,profiles,t,b in raw:
        uid=str(uid)
        label,origin=labels.get(uid,('{}',''))
        body='' if compact else clean(b)
        key=b if compact else norm(body)[:80]
        if not key and uid in included and norm(clean(t)):
            # An explicitly annotated title-only lot has no description prefix.
            key='title:'+norm(clean(t))[:140]
        if uid in blocked and key:
            prefixes.add(key)
        auto,manual=classes.get(uid,('unknown',None))
        answer=fields(label)
        if manual and origin!='manual':
            answer['класс']=pc.LABELS[manual]
            origin='radar'
        group=next((k for k,v in pc.LABELS.items() if v.casefold()==answer.get('класс','').casefold()),manual or auto)
        rows.append(dict(uid=uid,profiles=profiles.split(','),title=clean(t)[:200],body=body,
                         key=key,answer=answer,group=group,parsed=fields(parsed.get(uid)),origin=origin))
    seen=set()
    # Prefer corrected rows over automatically labelled duplicates.
    for r in sorted(rows,key=lambda x:(x['origin'] in ('manual','radar'),bool(x['answer'])),reverse=True):
        k=r.pop('key')
        if r['uid'] in blocked or (k and k in prefixes) or norm(r['title']) in titles:
            status='test'
        elif not k or not r['title']:
            status='empty'
        elif k in seen:
            status='duplicate'
        else:
            seen.add(k)
            status='ready' if r['answer'] else 'pending'
        r['status']=status
    return rows, tests, history, errors

def adapter_path(name):
    if not re.fullmatch(r'pilot(?:100|500)-lora|run-[0-9a-f]{12}',name):
        raise ValueError('Неизвестный адаптер')
    return AI/name

def available(name):
    path=adapter_path(name)
    return all((path/f).is_file() for f in ('adapter_config.json','adapter_model.safetensors'))
