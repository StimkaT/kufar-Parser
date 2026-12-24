"""Evidence used by Radar and the classic analytical feed."""
import re,json
from collections import Counter, defaultdict
from ml_core import setting
from product_class import BRAND, CN, PRO, CODE

DEFAULT=dict(age=[3,7,14,30,60],ageLoss=[0,5,15,25,35,45],cut=15,
             seller=[5,10,15,30],sellerLoss=[0,5,15,30,45],
             caps=[100,60,50,40,65,35],categories={})
DAY=86400

def validate(data):
    def array(a,n,maximum=100,ordered=False):
        if not isinstance(a,list) or len(a)!=n or any(type(v)!=int or not 0<=v<=maximum for v in a):
            raise ValueError()
        if ordered and (not a[0] or sorted(set(a))!=a):raise ValueError()
        return a
    if not isinstance(data,dict):raise ValueError()
    v=DEFAULT|{k:x for k,x in data.items() if k in DEFAULT}
    for key,n in [('age',5),('seller',4)]:
        array(v[key],n,100000,True)
        array(v[key+'Loss'],n+1)
        if sorted(v[key+'Loss'])!=v[key+'Loss']:raise ValueError()
    array(v['caps'],6)
    if any(x>y for x,y in zip(v['caps'],DEFAULT['caps'])):raise ValueError()
    array([v['cut']],1)
    if not isinstance(v['categories'],dict) or len(v['categories'])>500:raise ValueError()
    for k,a in v['categories'].items():
        if not re.fullmatch(r'[\w .-]{1,80}',k):raise ValueError()
        array(a,5,100000,True)
    return v

def policy(db):
    return validate(setting(db,'ratingPolicy',{}))

def seller_data(item):
    key=item.get('account_id') or item.get('seller_id')
    out={}
    if isinstance(key,(str,int)) and str(key).strip() not in ('','0','-1'):
        out['seller_ref']=str(key).strip()[:128]
    count=item.get('seller_count')
    if isinstance(count,int) and 0<count<10000000:out['seller_count']=count
    return out

def identity(row,learned,manual=None):
    fields={}
    for source in (row.get('attrs'),row.get('specs'),(learned or {}).get('facts'),row.get('ocr_confirmed'),manual):
        try:
            for k,v in dict(source or {}).items():
                if not isinstance(v,str):continue
                s=v.strip().casefold()
                if not s or s in ('другое','другой','прочее','нет','other','не указан','не указана','неизвестна','неизвестный','нет данных','не определена','китай','неизвестно','не определено','unknown','no name','noname','без бренда','не указано','-'):continue
                fields[str(k).casefold()]=s
        except (TypeError,ValueError):continue
    group=row.get('productClass','unknown')
    title=re.split(r'\b(?:для|аналог|совместим\w* с|под аккумулятор\w*|как|вместо|не)\s+',row['title'].casefold())[0]
    brand=any((k in ('бренд','марка','производитель','brand') or k.endswith('_brand')) and re.search('[a-zа-я]',v) for k,v in fields.items())
    brand=brand or any(pattern.search(title) for pattern in (BRAND,PRO,CN))
    model=fields.get('модель') or fields.get('model') or ''
    model=bool(model and len(model)>=2 and not model.isdecimal()) or bool(re.search(
        r'\b(?:gsr|gbh|gll|gcl|glm|dhr|ms|gws|k)\s*[- ]?\d{1,4}\b',title))
    if not model:
        model=any(not re.fullmatch(r'(?:r|ip|din|ah|gb|usb|ddr|rtx|gtx|rx|ac|dc|мм|вт|квт|м)[-]?\d+',m.group()) for m in CODE.finditer(title))
    if group=='replica':return 'replica'
    if group=='generic':
        specific=model or any(k in fields for k in ('линии','мощность','формат','напряжение','объём','размер','вес','диаметр')) or re.search(r'\b[34][dд]\b.*\b(?:12|16)\s*лин',title)
        return 'generic' if specific else 'unknown'
    if row.get('manualClass')=='unknown' and not (brand and model):return 'unknown'
    if brand and model:return 'full'
    if model:return 'model'
    if brand:return 'brand'
    return 'unknown'

def prepare(db,cards,learned,photos,now):
    db.execute("""CREATE TABLE IF NOT EXISTS rating_history(
        uid TEXT PRIMARY KEY,first REAL,seller TEXT,title TEXT,photo TEXT,closed INTEGER)""")
    manual={u:json.loads(v) for u,v in db.execute("SELECT uid,value FROM ml_labels WHERE kind='fix'")}
    for u,v in db.execute("SELECT uid,body FROM journal WHERE uid!='options'"):
        if u not in cards:continue
        deal=json.loads(v)
        for key in ('brand','model'):
            if deal.get(key):manual.setdefault(u,{})[key]=deal[key]
    counts=Counter()
    same=Counter()
    repeated=Counter()
    labels={}
    for uid,r in cards.items():
        r['identity']=identity(r,learned.get(uid),manual.get(uid))
        seller=str(r.get('seller') or '').strip()
        if seller in ('0','-1'):seller=''
        title=' '.join(r['title'].casefold().split())
        bits=photos.get(uid)
        photo=str(bits) if bits is not None and 6<=bits.bit_count()<=58 else ''
        labels[uid]=(seller,title,photo)
        if seller and r.get('status')=='active':
            counts[seller]+=1
            same[seller,title]+=1
            if photo:repeated[seller,photo]+=1
    old={u:(first,s,t,p,closed) for u,first,s,t,p,closed in db.execute('SELECT * FROM rating_history')}
    changes=[]
    prior=defaultdict(list)
    for uid,r in cards.items():
        seller,title,photo=labels[uid]
        posted=r.get('posted') or 0
        if not 0<posted<=now:posted=0
        first=old.get(uid,(0,))[0]
        if first and (not posted or first<posted):posted=first
        closed=int(r.get('status') in ('expired','removed','absent'))
        val=(posted,seller,title,photo,closed)
        if old.get(uid)!=val:changes.append((uid,*val))
        old[uid]=val
    for uid,(first,s,t,p,closed) in old.items():
        if closed and s and p and first:prior[s,t,p].append(first)
    for uid,r in cards.items():
        seller,title,photo=labels[uid]
        first=old[uid][0]
        if first and same[seller,title]<=1:
            first=min([first]+prior.get((seller,title,photo),[]))
        count=r.get('sellerCount')
        r['ratingEvidence']=dict(first=first,known=bool(seller),observed=counts[seller],
            listed=count if isinstance(count,int) and count>0 else None,
            same=same[seller,title],repeated=repeated[seller,photo],
            multiple=bool(re.search(r'\b(?:несколько (?:штук|экземпляров)|[2-9]\d*\s*шт\.?\s+в наличии|есть в количестве)\b',r.get('text',''),re.I)))
    db.executemany('INSERT OR REPLACE INTO rating_history VALUES(?,?,?,?,?,?)',changes)
