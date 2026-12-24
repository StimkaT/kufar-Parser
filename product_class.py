"""Product segments for Radar. Country of manufacture is independent."""
import re
from collections import Counter

LABELS = dict(pro='Профессиональный', brand='Брендовый', cn='Китайский бренд',
              generic='NoName', replica='Реплика', unknown='Не определено')
SCHEMA = """
CREATE TABLE IF NOT EXISTS product_classes(
    uid TEXT PRIMARY KEY, automatic TEXT NOT NULL, manual TEXT, model TEXT, title TEXT);
"""
PRO = re.compile(r'\b(?:leica|лейка geosystems|hilti|хилти|bosch professional|bosch pro|бош профессионал|bosch g(?:ll|cl|rl|lm)\w*)\b')
CN = re.compile(r'\b(?:deko|деко|hilda|хилда|huepar|хюпар|firecore|xiaomi|redmi|huawei|ingco|total tools|wortex)\b')
BRAND = re.compile(r'\b(?:bosch|бош|makita|макита|dewalt|деволт|metabo|k[aä]rcher|керхер|кёрхер|stihl|штиль|husqvarna|хускварна|samsung|apple|iphone|lenovo|philips|delonghi|honda|yamaha|milwaukee|ryobi|einhell|festool|stanley|fubag|resanta|ресанта|aeg|beko|атлант|indesit|lg|thule|sony|asus|acer)\b')
GENERIC = re.compile(r'\b(?:no[ -]?name|без бренда|без марки|безымянн\w*|небрендов\w*|без названия бренда)\b')
COPY = re.compile(r'\b(?:реплика|копия|подделка|неоригинал)\b')
LEVEL = re.compile(r'\b(?:нивелир\w*|лазерн\w* уровень|уровень лазерн\w*)\b')
CODE = re.compile(r'\b(?=[a-zа-я0-9-]*\d)[a-zа-я]{2,}[-]?\d[\da-zа-я-]*\b')

from functools import lru_cache

def classify(row):
    title = row['title'].casefold()
    description = str(row.get('text') or '')[:5000].casefold()
    fields = {}
    for attrs in [row.get('attrs'), row.get('specs'), (row.get('ai') or {}).get('facts')]:
        try:
            fields.update({str(k).casefold(): str(v).casefold().strip() for k,v in dict(attrs or {}).items() if v})
        except (ValueError,TypeError):
            continue
    brand = ' '.join(v for k,v in fields.items() if k in ('бренд','марка','производитель','brand') or k.endswith('_brand'))
    model = fields.get('модель') or fields.get('model') or ''
    return _classification(title,description,brand,model)

@lru_cache(maxsize=16000)
def _classification(title,description,brand,model):
    code = CODE.search(model+' '+title)
    identity = code.group() if code else ''
    for source in (title, description):
        clean = re.sub(r'\b(?:не|никакая не)\s+(?:копия|реплика|подделка)\b','',source)
        if COPY.search(clean) and not re.search(r'копия (?:чека|паспорта|документов)',clean):
            return 'replica', identity
    for source in (brand+' '+title+' '+model, description):
        source = re.sub(r'\b(?:для|аналог|совместим\w* с|под аккумулятор\w*|как у|как|вместо|не)\s+[^,.;\n]*','',source)
        if GENERIC.search(source):
            return 'generic', identity
        for regex,key in ((PRO,'pro'),(CN,'cn'),(BRAND,'brand')):
            if regex.search(source):
                return key, identity
    if re.search('[a-zа-я]',brand) and brand.strip() not in ('другое','другой','прочее','нет','other','не указан','китай','неизвестно'):
        return 'unknown', identity
    # A model-like Latin name is evidence against an unbranded classification.
    if re.search(r'\b[a-z]{3,}\b',title):
        return 'unknown', identity
    if LEVEL.search(title) and re.search(r'\b[34][dд]\b',title) and re.search(r'\b(?:12|16)\s*лин',title) and not identity:
        return 'generic', ''
    return 'unknown', identity

def country(row):
    for source in (row.get('specs'), row.get('attrs')):
        try:
            fields = dict(source or {})
        except (ValueError,TypeError):
            continue
        for key,value in fields.items():
            if str(key).casefold().strip() in ('страна производства','страна изготовитель','страна-изготовитель','страна производитель','страна-производитель','country_of_manufacture'):
                if isinstance(value,str) and re.fullmatch(r'[а-яёa-zА-ЯЁA-Z -]{2,64}',value):
                    return value.strip()
    return ''

def refresh(db,cards,learned,verified_classes=None):
    verified_classes=verified_classes or {}
    old = {u:(a,m,c,t) for u,a,m,c,t in db.execute('SELECT uid,automatic,manual,model,title FROM product_classes')}
    segments = {u:(m or a,c) for u,(a,m,c,t) in old.items()}
    updates = []
    for uid,r in cards.items():
        auto,model = classify(dict(r,ai=learned.get(uid)))
        if auto=='unknown' and verified_classes.get(uid) in ('brand','cn'):
            auto=verified_classes[uid]
        manual = old.get(uid,(None,None))[1]
        if old.get(uid)!=(auto,manual,model,r['title']):
            updates.append((uid,auto,model,r['title']))
        r.update(madeIn=country(r), productClass=manual or auto, autoClass=auto, manualClass=manual)
        segments[uid]=(manual or auto,model)
    db.executemany("""INSERT INTO product_classes(uid,automatic,model,title) VALUES(?,?,?,?)
        ON CONFLICT(uid) DO UPDATE SET automatic=excluded.automatic,model=excluded.model,title=excluded.title""",updates)
    return segments

def multiplier(left,right):
    a,x = left
    b,y = right
    if 'replica' in (a,b):
        return int(a==b)
    if a=='generic' or b=='generic':
        if a==b:
            return 1 if x and x==y else .85
        return .4 if a=='generic' and b=='cn' else 0
    return 1

def stats(td):
    counts = Counter()
    manual = 0
    if td.RADAR.exists():
        with td.ro(td.RADAR) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='product_classes'").fetchone():
                for auto,fix in db.execute('SELECT automatic,manual FROM product_classes'):
                    counts[fix or auto]+=1
                    manual+=int(bool(fix))
    return dict(counts={label:counts[key] for key,label in LABELS.items()},manual=manual)
