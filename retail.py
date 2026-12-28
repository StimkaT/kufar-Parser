"""Exact-model retail quotes. Only the brand and model leave the computer."""
import asyncio
import html
import re
import statistics
import time
from urllib.parse import urljoin, urlsplit
import httpx

SITES = {
    'catalog.onliner.by': ('/sdapi/catalog.api/search/products', 'query'),
    'shop.by': ('/find/', 'findtext'),
    'www.21vek.by': ('/search/', 'term'),
    '7745.by': ('/search', 'keys'),
}
BRANDS = 'Makita Bosch Sturm DeWalt Milwaukee Metabo Einhell Ryobi Stanley Hitachi Hikoki Bort Wortex Deko Patriot Total Ingco Herz Hyundai Stihl Husqvarna Karcher Xiaomi Samsung Apple Lenovo Acer Asus HP Dell Sony Philips LG Panasonic JBL Canon Nikon Huawei Honor Realme Poco'.split()
ACCESSORY = re.compile(r'(?i)\b(?:кейс|чемодан|плата|корпус|аккумулятор|запчасти|щ[её]тки|зарядка|чехол|адаптер|запчасть|патрон|насадка|якорь|запчасть|редуктор|для|совместим\w*|аналог|копия|реплика|муляж|разборка|аренда|прокат|куплю)\b')
MODEL = r'[A-Za-z]{1,8}[- ]?\d{2,6}(?:[.-]\d+)?[a-zA-Z0-9]*(?:[-/][a-zA-Z0-9]+)*'
BRAND = r'[a-zA-Z][a-zA-Z0-9-]{1,21}'
BRANDS.extend('Solaris Hilti Festool Fein Mafell Knipex Wera Proxxon Ridgid AEG Sparky Dremel'.split())
MODEL = r'(?:'+MODEL+r'|(?!(?:19|20)[0-9]{2}\b)[1-9][0-9]{2,5})'
NUMERIC_UNIT = r'^\s*(?:[.,]\d|[₽$€×хx]|(?:руб\w*|byn|р|бел|у\.е|вт|квт|w|kw|вольт|в|v|мм|mm|см|кг|об|mah|мач|а|ah|года?)\b|\d)'
import json

_photo_cache={}


def photo_models():
    import photo_ocr
    import sqlite3
    from contextlib import closing
    path=photo_ocr.path
    if not path.exists():
        return {}
    if _photo_cache.get('path')==path and time.monotonic()<_photo_cache['until']:
        return _photo_cache['items']
    found={}
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='originals'").fetchone():
            return {}
        for uid,report in db.execute("""SELECT l.uid,o.report FROM links l JOIN originals o USING(hash)
                      WHERE o.report IS NOT NULL AND (o.report LIKE '%Модель%' OR o.report LIKE '%Бренд%')"""):
            page=json.loads(report)
            if page.get('kind')=='Магазин / реклама':
                continue
            lines=page.get('lines',[])
            for t in page.get('traits',[]):
                if t['key'] in ('Модель','Бренд') and 0<=t['line']<len(lines) and lines[t['line']]['score']>=0.9:
                    found.setdefault(uid,{}).setdefault(t['key'],set()).add(t['value'].strip().upper())
    items={uid:{k:next(iter(v)) for k,v in fields.items() if len(v)==1} for uid,fields in found.items()}
    _photo_cache.update(path=path,until=time.monotonic()+300,items=items)
    return items


def identify(row, record):
    title = row.get('title','')
    text = title+' '+(row.get('text') or '')[:1600]
    def fields(source):
        data = {str(k).casefold(): str(v).strip() for k,v in (source or {}).items() if v}
        name = data.get('бренд') or data.get('brand','')
        return (name if re.fullmatch(BRAND,name) else '', data.get('модель') or data.get('model',''))

    def from_text(value):
        hit = re.search(r'\b('+'|'.join(BRANDS)+r')\b',value,re.I)
        if not hit:
            return '', ''
        name = next(b for b in BRANDS if b.lower()==hit[1].lower())
        rest = value[hit.end():]
        code = re.match(r'[\s!.-]+('+MODEL+r')(?![\w/-])',rest)
        if not code:
            return name, ''
        model = code[1]
        after = rest[code.end():]
        if model.isdigit():
            if re.match(NUMERIC_UNIT, after, re.I):
                return name, ''
        else:
            suffix = re.match(r'\s+([A-Za-z]{1,4})\b',after)
            if suffix and suffix[1].lower() not in ('kit','new','by','w','v','ah','kw','mah'):
                model += suffix[1]
        return name, model

    sources = [fields(record),fields(row.get('ocr_confirmed')),from_text(title),
               fields((row.get('ai') or {}).get('facts')),fields(row.get('photoModel')),
               from_text(text[len(title):])]
    brand = next((name for name,_ in sources if name), '')
    if row.get('productClass') == 'replica' or ACCESSORY.search(title.split(',')[0]):
        return None
    # Never combine models from explicitly conflicting brands.
    if not brand:
        return None
    for name, value in sources:
        if name and name.lower()!=brand.lower():
            continue
        model = re.sub('^'+re.escape(brand)+r'\s*','',value,flags=re.I)
        if not re.fullmatch(MODEL,model):
            continue
        if re.fullmatch(r'(?i)(?:тел|by|v|w|volt|mah|gb|kg|mm|wh|ip)\s*\d+',model):
            continue
        return brand+' '+model.replace(' ','').upper()
    return None

def parse(host, response):
    if host=='catalog.onliner.by':
        for p in response.json()['products']:
            price=(p.get('prices') or {}).get('price_min') or {}
            if price.get('currency')=='BYN':
                yield p['full_name'],p['html_url'],price['amount']
        return
    t=response.text
    if host in ('www.21vek.by','7745.by') and getattr(response,'history',None):
        title=re.search(r'<h1[^>]*>([^<]+)',t,re.I)
        if host=='www.21vek.by':
            price=re.search(r'InStock","price":([\d.]+),"priceCurrency":"BYN"',t)
        else:
            price=re.search(r'property="product:price:amount" content="([\d.]+)"',t) if 'property="product:price:currency" content="BYN"' in t else None
        if title and price:
            yield title[1],str(response.url).split('?')[0],price[1]
            return
    if host=='shop.by':
        for part in t.split('data-label="name">')[1:]:
            name=re.search(r'ModelList__NameBlock">([^<]+)',part)
            price=re.search(r'ModelList__PriceBlock[^>]*data-price="([\d.]+)" data-link="([^"]+)"',part)
            if name and price:
                yield name[1],price[2],price[1]
    elif host=='www.21vek.by':
        for part in t.split('data-testid="card-media"')[1:]:
            name=re.search(r'alt="Изображение товара ([^"]+)"',part)
            link=re.search(r'href="([^"?]+)',part)
            price=re.search(r'itemProp="price" content="([\d.]+)"',part)
            if name and price and link and 'content="BYN"' in part:
                yield name[1],link[1],price[1]
    else:
        for part in re.split(r'<a href="(?=/product/[^"]+" data-articul="[^"]+"\s+data-js="card-gallery")',t)[1:]:
            path=part.split('"')[0]
            price=re.search(r'data-price="([\d.]+)"',part)
            name=re.search(r'alt="([^"]+)"',part)
            if price and name:
                yield name[1],path,price[1]

_DASH = str.maketrans('‐‑‒–—−', '------')
_EXTRA = re.compile(r'(?i)\b(?:case|cover|for|compatible|replacement|battery|charger|used|refurbished|штатив|кронштейн|держатель|сумка|ремонт|б/у|уценк\w*|восстановлен\w*|витринн\w*)\b')
_VARIANT = r'(?![\w/+–-]|\.\d|\s+(?:[a-z]{1,3}|plus|max|ultra|lite|mini|pro|premium|комплект|green|blue|black|white|yellow|orange|silver|gold|зел[её]н\w*|красн\w*|син\w*|ч[её]рн\w*|бел\w*)\b)'


def normalize_query(query):
    if not isinstance(query, str) or len(query) > 72:
        return ''
    query = ' '.join(query.translate(_DASH).split())
    if not re.fullmatch(r"[^\W_][\w .,+/()&'’#-]*", query) or ' ' not in query:
        return ''
    brand, model = query.split(' ', 1)
    if not any(c.isalpha() for c in brand) or not any(c.isalnum() for c in model):
        return ''
    if '://' in query or 'www.' in query.lower() or re.search(r'\d{9,}', query):
        return ''
    if re.fullmatch(BRAND+' '+MODEL, query):
        return brand+' '+model.replace(' ', '')
    return query


def valid_query(query, manual=False):
    return bool(normalize_query(query)) if manual else bool(
        isinstance(query, str) and re.fullmatch(BRAND+' '+MODEL, query))


def matches(query,name):
    query = normalize_query(query)
    name = ' '.join(name.translate(_DASH).split())
    if not query or ACCESSORY.search(name) or _EXTRA.search(name):
        return False
    if not re.fullmatch(BRAND+' '+MODEL, query):
        # Keep the entire designation, including colour and version, in order.
        pattern = re.escape(re.sub(r' *- *', '-', query))
        name = re.sub(r' *- *', '-', name)
        return bool(re.search(r'(?<![\w/-])'+pattern+_VARIANT, name, re.I))
    brand,model=query.split(' ',1)
    model=model.replace(' ','')
    pattern=r'[\s-]*'.join(map(re.escape,re.findall('[a-z]+|[0-9]+|[^a-z0-9]', model.lower())))
    if model.isdigit() and re.search(r'\b'+model+r'\b(?:'+NUMERIC_UNIT[1:]+')',name,re.I):
        return False
    return (re.search(r'(?i)\b'+re.escape(brand)+r'\b',name)
            and re.search(r'(?i)(?<!\w)'+pattern+_VARIANT,name))

async def source(client,host,query):
    path,key=SITES[host]
    try:
        r=await client.get('https://'+host+path,params={key:query},timeout=7)
        history=[]
        for _ in range(2):
            if not r.is_redirect:
                break
            target=r.next_request.url
            if target.scheme!='https' or target.netloc.decode()!=host:
                raise ValueError('redirect')
            history.append(r)
            r=await client.get(target,timeout=7)
        r.history=history
        r.raise_for_status()
        if not r.content or re.search(r'(?i)<title>[^<]*(?:captcha|access denied|проверка браузера|just a moment)',r.text[:8000]):
            raise ValueError('unavailable')
        for title,link,amount in parse(host,r):
            url=urljoin('https://'+host,html.unescape(link))
            if urlsplit(url).netloc!=host or not url.startswith('https://'):
                continue
            if matches(query,html.unescape(title)) and 0<float(amount)<1000000:
                return dict(host=host,url=url,price=float(amount),name=html.unescape(title))
    except (httpx.HTTPError,ValueError,TypeError,KeyError,AttributeError):
        return {'failed':host}

_locks=[asyncio.Lock() for _ in range(16)]
_cache={}
def quote_ttl(result):
    return (30 if result.get('price') else 7) * 86400


async def lookup(query, *, refresh=False):
    query = normalize_query(query)
    if not query:
        raise ValueError('model')
    key=query.lower()
    async with _locks[hash(key)%len(_locks)]:
        cached=_cache.get(key)
        if cached and (not refresh or time.time()-cached['at']<10) and time.time()-cached['at']<quote_ttl(cached):
            return cached
        async with httpx.AsyncClient() as client:
            offers=await asyncio.gather(*(source(client,h,query) for h in SITES))
        failed=[o['failed'] for o in offers if o and 'failed' in o]
        offers=sorted((o for o in offers if o and 'price' in o),key=lambda x:x['price'])
        result=dict(query=query,offers=offers,at=time.time())
        if failed:
            result.update(failed=failed,error=not offers)
        if offers:
            spread=offers[-1]['price']/offers[0]['price']
            result.update(price=round(statistics.median(o['price'] for o in offers),2),
                          confidence='средняя' if len(offers)>1 and spread<=1.25 else 'низкая')
        if len(_cache)>=1000:
            _cache.pop(next(iter(_cache)))
        if not result.get('error'):
            _cache[key]=result
        return result
