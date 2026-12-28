"""Read-only comparable index. Only eligible targets receive a valuation."""
from collections import defaultdict
import re, statistics
import retail

UNITS = re.compile(r'(?<![\d.,])(\d{1,5}(?:[.,]\d+)?)\s*(квт|вт|дж|мм|вольт|в|нм|kw|mm|w|v|j)\b',re.I)
TYPES = re.compile(r'перфоратор|шурупов[её]рт|лобзик|болгарк|ушм|дрель|генератор|пылесос|виброплит|фрезер|гайков[её]рт|отбойн|циркулярн|торцовочн|триммер|рубанок|сварочн|шлифмашин')
BAD = re.compile(r'(?i)\b(?:копия|аналог|реплика|комплектующие|разбор|нерабоч\w*|аренда|прокат|неисправ\w*|под ремонт|запчаст\w*|донор)\b')

def specs(text):
    values={}
    for number,u in UNITS.findall(text.lower()):
        v=float(number.replace(',','.'))
        unit={'kw':'w','квт':'w','вт':'w','мм':'mm','вольт':'v','в':'v','дж':'j'}.get(u,u)
        if u in ('kw','квт'): v*=1000
        if v>0:values.setdefault(unit,set()).add(v)
    return {k:next(iter(v)) for k,v in values.items() if len(v)==1}

def keys(r):
    p=r.get('pricing') or {}
    title=r.get('title') or ''
    text=(title+' '+(r.get('text') or '')[:900]).lower().replace('ё','е')
    fields=r.get('specs') or {}
    for pair in fields.items() if isinstance(fields,dict) else fields:
        if not isinstance(pair,(tuple,list)) or len(pair)!=2: continue
        key,value=pair
        if isinstance(value,(str,int,float)) and re.search('мощност|энергия удара|напряжение|диаметр',str(key),re.I):
            text+=' '+str(value).lower()
    cond=(r.get('attrs') or {}).get('condition')
    if not cond or not r.get('category') or p.get('kind')=='part' or r.get('productClass')=='replica' or any(p.get(k) for k in ('broken','doubtful')) or retail.PART_TITLE.search(title) or BAD.search(text) or retail.ACCESSORY.search(title):
        return None
    kind=TYPES.search(text)
    chuck=re.search(r'sds[\s-]*(plus|max|\+)',text)
    base=(r['category'],str(cond),p.get('kind'),bool(p.get('bare')),bool(p.get('missing')),
          r.get('productClass'),chuck[1] if chuck else '',bool(re.search('набор|комплект с',text)))
    query=p.get('query')
    exact=None
    if query and retail.valid_query(query) and not str(p.get('kind')).startswith('wheel'):
        code=query.split(' ',1)[1]
        pattern=r'\s*'.join(map(re.escape,retail.codes(code)))
        if re.search(r'(?<!\w)'+pattern+retail._VARIANT,text,re.I) and not re.search(r'\b(?:для|подходит|аналог)\s+'+re.escape(query.split()[0]),text,re.I):
            exact=(base,query.lower().replace(' ',''))
    brand=re.search(r'\b('+'|'.join(retail.BRANDS)+r')\b',retail.latin(text),re.I)
    values=specs(text)
    tech=(base,kind[0],brand[0].lower()) if kind and brand and len(values)>=2 else None
    return exact,tech,values

def comparable(a,b):
    common=a.keys() & b.keys()
    return len(common)>=2 and all(abs(a[k]-b[k])<=.1*a[k] for k in common)

def archived(db,cards,blocked,now):
    """Include removed records only where condition and seller survived cleanup."""
    import json, pricing, product_class
    source=dict(cards)
    for uid,title,cat,price,stamp,seller,body,parsed in db.execute("""
        SELECT h.uid,h.title,h.category,h.price,h.stamp,s.seller,m.body,m.parsed
        FROM history h JOIN seller_log s USING(uid) JOIN ml_items m USING(uid)
        WHERE h.stamp>=?""",(now-180*86400,)):
        if uid in cards or uid in blocked:continue
        row=json.loads(body)
        if row.get('title')!=title or not (row.get('attrs') or {}).get('condition'):continue
        row.update(id=uid,price=price,checked=stamp,seller=seller,category=cat,
                   ai={'facts':json.loads(parsed or '{}')})
        row['productClass']=product_class.classify(row)[0]
        row['pricing']=pricing.profile(row,{})
        source[uid]=row
    return source

def enrich(cards,targets,blocked,now):
    index=defaultdict(list)
    signatures={}
    for uid,r in cards.items():
        if uid in blocked:continue
        sig=keys(r)
        if not sig:continue
        signatures[uid]=sig
        stamp=r.get('sale') or r.get('checked') or r.get('posted') or 0
        if not (0<=now-stamp<=180*86400 and r.get('seller') and (r.get('price') or 0)>1):continue
        for key in sig[:2]:
            if key:index[key].append((stamp,uid))
    for uid in targets:
        if uid not in signatures:continue
        r=cards[uid]
        current=(r.get('market') or {}).get('current') or {}
        estimate=r.get('estimate') or {}
        if current.get('low') or (estimate.get('low') and not estimate.get('preliminary')):continue
        exact,tech,values=signatures[uid]
        for key in (exact,tech):
            if not key: continue
            seen={r.get('seller')}
            copies=set()
            refs=[]
            for stamp,other in sorted(index[key],reverse=True):
                x=cards[other]
                copy=(x['title'].casefold().strip(),x['price'])
                if other in (uid,r.get('similar')) or x['seller'] in seen or copy in copies or x.get('similar')==uid:continue
                if (r.get('ai') or {}).get('votes',{}).get(other)=='no':continue
                if key==tech and not comparable(values,signatures[other][2]): continue
                seen.add(x['seller'])
                copies.add(copy)
                refs.append((other,x['title'],x['price'],stamp,None))
            if len(refs)<(2 if key==exact else 3):continue
            mid=statistics.median(x[2] for x in refs)
            refs=[x for x in refs if mid*.65<=x[2]<=mid*1.45]
            prices=sorted(x[2] for x in refs)
            n=len(prices)
            if n<(2 if key==exact else 3) or prices[-1]>prices[0]*1.8:continue
            if key==exact:
                r.update(count=n,peers=refs[:30],historyMatch=True,estimate=dict(
                    low=prices[n//4],high=prices[-1-n//4],median=statistics.median(prices),
                    anchors=n,days=None,confidence='высокая' if n>=3 else 'средняя'))
            else:
                r['indicative']=dict(low=prices[0],high=prices[-1],count=n,refs=refs[:5],
                                     basis='По характеристикам · '+' · '.join(f'{v:g} {k}' for k,v in values.items()))
            break
