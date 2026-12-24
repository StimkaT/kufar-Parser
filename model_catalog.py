"""Read-time factory overlay. Never feed inferred values back to ML or pricing."""
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from passport_numbers import complete
from category_passport import supplement, TEMPLATES, ACCESSORY, detect, describe

SCHEMA = 'CREATE TABLE IF NOT EXISTS factory_models(id INTEGER PRIMARY KEY, body TEXT NOT NULL);'
EXCLUDE = {'наработка','состояние','комплект','пробег','остаток протектора','количество',
           'ёмкость аккумулятора','длина шины','длина шланга','диаметр лески'}
FIELDS = {k:[f for f in v[1] if f not in EXCLUDE] for k,v in TEMPLATES.items()}
SEEDS = [dict(id=i, brand=b, model=m, aliases=[], category=c, facts=f, url=u)
         for i,(b,m,c,f,u) in enumerate(json.loads(Path(__file__).with_name(
             'catalog_seed.json').read_text(encoding='utf8')), -1000)]


def entries(db):
    data = {x['id']:x for x in SEEDS}
    for i,body in db.execute('SELECT id,body FROM factory_models'):
        data[i] = dict(json.loads(body),id=i)
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='factory_proof'").fetchone():
        for i,stamp,fields in db.execute('SELECT item,stamp,fields FROM factory_proof'):
            if i in data:
                data[i]=dict(data[i],verifiedAt=stamp,fieldUrls=json.loads(fields))
    return list(data.values())


def norm(s):
    return str(s).strip().casefold().replace('ё','е')


def code(s):
    return re.sub(r'\s+', '', norm(s).replace('–','-').replace('‑','-'))


BASE={'макита':'makita','бош':'bosch','штиль':'stihl','деволт':'dewalt','девальт':'dewalt',
      'хускварна':'husqvarna','хилти':'hilti','филипс':'philips'}

def aliases(db):
    result=BASE.copy()
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='factory_brands'").fetchone():
        for key,data in db.execute('SELECT key,data FROM factory_brands'):
            result.update({code(a):key for a in json.loads(data)['aliases']})
    return result

def brand(b,mapping):
    return mapping.get(code(b),code(b))

def translator(mapping):
    pattern=re.compile(r'(?<!\w)(?:'+'|'.join(re.escape(a) for a in sorted(mapping,key=len,reverse=True))+r')(?!\w)')
    return lambda title:pattern.sub(lambda m:mapping[m[0]],title)

def keys(x,mapping=BASE):
    return [(brand(x['brand'],mapping),code(m)) for m in [x['model'],*x['aliases']]]


def save(db, body):
    def clean(v, limit=80):
        if not isinstance(v,str) or not 0 < len(v.strip()) <= limit:
            raise ValueError('Проверьте длину и заполнение полей')
        return v.strip()
    c = clean(body.get('category'))
    url = clean(body.get('url'),1500)
    link = urlsplit(url)
    if link.scheme not in ('http','https') or not link.hostname or link.username or chr(92) in url or re.search(r'\s',url):
        raise ValueError('Укажите ссылку на документ производителя')
    facts = body.get('facts')
    variants = body.get('aliases',[])
    if not isinstance(variants,list) or len(variants)>15:
        raise ValueError('Допустимо до 15 вариантов написания')
    if c not in FIELDS or not isinstance(facts,dict) or not facts or set(facts)-set(FIELDS[c]):
        raise ValueError('Укажите только заводские параметры выбранного шаблона')
    item = dict(category=c,brand=clean(body.get('brand')),model=clean(body.get('model')),
                aliases=[clean(a) for a in variants],url=url,facts={k:clean(v) for k,v in facts.items()})
    i = body.get('id')
    existing = entries(db)
    if i is not None and (type(i)!=int or not any(x['id']==i for x in existing)):
        raise ValueError('Запись не найдена')
    mapping=aliases(db)
    if any(set(keys(x,mapping)) & set(keys(item,mapping)) for x in existing if x['id']!=i):
        raise ValueError('Такая модель или её вариант уже есть у этого бренда')
    if i is None:
        i = max([0]+[x['id'] for x in existing])+1
    cur = db.execute('INSERT OR REPLACE INTO factory_models VALUES(?,?)',
                     (i,json.dumps(item,ensure_ascii=False)))
    return dict(item,id=cur.lastrowid)


def canonical(values):
    out = {}
    for k,v in values.items():
        key = norm(k)
        if v or key not in out:
            out[key] = (k,v)
    return out


def equivalent(a,b):
    def unit(v):
        s = code(v).replace(',','.')
        m = re.fullmatch(r'(\d+(?:\.\d+)?)(к?вт|k?w)',s)
        if m:
            return round(float(m[1]) * (1000 if len(m[2])>2 or m[2]=='kw' else 1),5)
        return s.replace('sds-plus','sdsplus')
    return unit(a)==unit(b)


class Directory:
    def __init__(self, models, mapping=BASE):
        self.mapping=mapping
        self.translate=translator(mapping)
        self.by_key = {}
        self.patterns = []
        for x in models:
            for pair in keys(x,mapping):
                self.by_key.setdefault(pair,{})[x['id']] = x
            for m in [x['model'],*x['aliases']]:
                token = lambda s: r'\s*'.join(map(re.escape,code(s)))
                pattern = r'(?<!\w)'+token(brand(x['brand'],mapping))+r'\s+'+token(m)+r'(?![\w/+–-])'
                self.patterns.append((re.compile(pattern),x))

    def match(self, title, values):
        brand, model = (code(values.get(k,('',''))[1]) for k in ('бренд','модель'))
        brand=self.mapping.get(brand,brand)
        title=self.translate(title)
        if ACCESSORY.search(title) or re.search(r'\b(не|статор|ротор|корпус|запчасти|для|аналог|копия|реплика|подделка|совместим\w*)\b',title):
            return None
        kind = detect(title)
        found = {}
        for pattern,x in self.patterns:
            hit = pattern.search(title)
            if hit:
                rest = title[hit.end():]
                if re.search(r'\b[a-z]{1,6}[- ]?\d{2,}[a-z0-9-]*\b',rest):
                    return None
                if re.match(r'\s+(?:[a-z]{1,3}\b|[/-]|\+|pro\b|plus\b|max\b|mark\b)',rest):
                    return None
                if re.search(r'\b(?:и|или)\s+[a-zа-я]{0,5}\s*\d{2,}',rest):
                    return None
                if re.search(r'[/,]\s*(?:[a-zа-я]{0,5}\s*)?\d{3,}\b',rest):
                    return None
                found[x['id']] = x
        candidates = self.by_key.get((brand,model),{})
        if found:
            if len(found)!=1:
                return None
            x = next(iter(found.values()))
            if brand and brand!=self.mapping.get(code(x['brand']),code(x['brand'])) or model and model not in {p[1] for p in keys(x)}:
                return None
            candidates = self.by_key[self.mapping.get(code(x['brand']),code(x['brand'])),model or code(x['model'])]
        elif not (brand and model) or brand in code(title) or re.search(r'\b[a-z]+\s*\d+\w*',title):
            return None
        if len(candidates)==1:
            item = next(iter(candidates.values()))
            if not kind or kind==item['category']:
                return item

    def apply(self,row,raw,fix):
        title = norm(row.get('title',''))
        evidence = title+' '+norm(row.get('text') or '')
        try:
            specs = canonical(dict(row.get('specs') or {}))
        except (ValueError,TypeError):
            specs = {}
        values = canonical(raw)
        sources, warnings = {}, []
        for key,(k,v) in values.items():
            literal = re.search(r'(?<!\w)'+re.escape(norm(v))+r'(?!\w)',evidence)
            sources[key] = 'seller' if literal or key in specs and equivalent(specs[key][1],v) else 'ai'
        blocked = set()
        for source, layer in [('seller',{k:v for k,v in specs.items() if k in ('бренд','модель')}),
                              ('photo',canonical(row.get('ocr_confirmed') or {})),
                              ('user',canonical(fix))]:
            for key,(k,v) in layer.items():
                if not v:
                    if source=='user':
                        blocked.add(key)
                        values.pop(key,None)
                    continue
                if key in values and not equivalent(values[key][1],v):
                    warnings.append(f'{k} · {values[key][1]} ≠ {v}')
                    if source!='user':
                        if key in ('бренд','модель'):
                            blocked.add(key)
                        continue
                values[key] = (k,v)
                sources[key] = source
        item = None if blocked & {'бренд','модель'} else self.match(title,values)
        if not item and any(p.search(title) for p,_ in self.patterns) and not blocked:
            warnings.append('Проверьте модель и модификацию. Заводские данные не добавлены.')
        if item:
            # The worker may still be queued. Check the original listing independently.
            bounded = dict(title=str(row.get('title') or '')[:140],text=str(row.get('text') or '')[:1500])
            stated = {'бренд':item['brand']}
            for pattern,model in self.patterns:
                if model['id']==item['id']:
                    bounded['title'] = re.sub(pattern.pattern,' ',bounded['title'],flags=re.I)
            complete(bounded,stated)
            supplement(bounded,stated)
            evidence_fields = canonical(stated)
            evidence_fields.update(specs)
            for field in item['facts']:
                key = norm(field)
                if key in blocked or key not in evidence_fields:
                    continue
                _, value = evidence_fields[key]
                if not value:
                    continue
                if key in values and not equivalent(values[key][1],value):
                    warnings.append(f'{field} · {values[key][1]} ≠ {value} (продавец)')
                if key not in values or sources[key]=='ai':
                    values[key] = (field,str(value))
                    sources[key] = 'seller'
            for k,v in {'бренд':item['brand'],'модель':item['model'],**item['facts']}.items():
                key = norm(k)
                if key in blocked:
                    continue
                if key not in values:
                    values[key] = (k,v)
                    sources[key] = 'seller' if key in ('бренд','модель') and code(v) in code(title) else 'catalog'
                elif key not in ('бренд','модель') and not equivalent(values[key][1],v):
                    warnings.append(f'{k} · {values[key][1]} ≠ {v} (справочник)')
        facts = dict(values.values())
        return dict(facts=facts,sources={k:sources[key] for key,(k,v) in values.items()},
                    warnings=warnings,manual=fix,url=item['url'] if item else '',
                    fieldUrls=item.get('fieldUrls',{}) if item else {},
                    verifiedAt=item.get('verifiedAt') if item else None,
                    template=describe(title,facts,item['category'] if item else ''))


def corrections(db):
    return {uid:json.loads(v) for uid,v in db.execute("SELECT uid,value FROM ml_labels WHERE kind='fix'")}


def enrich_cards(db,cards):
    directory = Directory(entries(db),aliases(db))
    manual = corrections(db)
    for uid,row in cards.items():
        data = directory.apply(row,(row.get('ai') or {}).get('facts') or {},manual.get(uid,{}))
        row['passportTemplate'] = data.pop('template')
        row['catalogPassport'] = data


def listing(db):
    items = entries(db)
    index = Directory(items,aliases(db))
    manual = corrections(db)
    counts, names = Counter(), {}
    for uid,result in db.execute("SELECT uid,result FROM ml_items WHERE result IS NOT NULL AND result!=''"):
        facts = canonical((json.loads(result) or {}).get('facts') or {})
        facts.update(canonical(manual.get(uid,{})))
        b,m = (facts.get(k,('',''))[1] for k in ('бренд','модель'))
        pair = brand(b,index.mapping),code(m)
        if m and pair not in index.by_key:
            counts[pair] += 1
            names[pair] = dict(brand=b,model=m)
    return dict(items=items,fields=FIELDS,
                unknown=[dict(names[p],count=n) for p,n in counts.most_common()])
