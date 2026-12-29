"""Exact-model retail quotes. Only the brand and model leave the computer."""
import asyncio
import html
import re
import statistics
import time
from urllib.parse import urljoin, urlsplit
import httpx

import marketplaces
import onliner_positions
SITES = {
    **marketplaces.SITES,
    'catalog.onliner.by': ('/sdapi/catalog.api/search/products', 'query'),
    '1k.by': ('/products/search','s_keywords'),
    'www.amd.by': ('/search/', 'search'),
    'shop.by': ('/find/', 'findtext'),
    'www.21vek.by': ('/search/', 'term'),
    '7745.by': ('/search', 'keys'),
}
BRANDS = 'Makita Bosch Sturm DeWalt Milwaukee Metabo Einhell Ryobi Stanley Hitachi Hikoki Bort Wortex Deko Patriot Total Ingco Herz Hyundai Stihl Husqvarna Karcher Xiaomi Samsung Apple Lenovo Acer Asus HP Dell Sony Philips LG Panasonic JBL Canon Nikon Huawei Honor Realme Poco'.split()
ACCESSORY = re.compile(r'(?i)\b(?:кейс|чемодан|плата|корпус|аккумулятор|запчасти|щ[её]тки|зарядка|чехол|адаптер|запчасть|патрон|насадка|якорь|запчасть|редуктор|для|совместим\w*|аналог|копия|реплика|выключатель|статор|ротор|подшипник|шестерня|запасная|муляж|разборка|аренда|прокат|куплю)\b')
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


ALIASES={'бош':'Bosch','макита':'Makita','метабо':'Metabo','деволт':'DeWalt','хилти':'Hilti','вортекс':'Wortex','гарлин':'Garlyn','милуоки':'Milwaukee'}
ALIASES.update({'хускварна':'Husqvarna','makitta':'Makita','элитеч':'ELITECH'})
BRANDS.extend('Garlyn Forsage Parkside DWT Crown Graphite Edon Electrolux Delonghi Smeg'.split())

def accessory(title):
    # Only exempt a purpose introduced after the tool itself.
    if re.match(r'(?i)^\s*(?:[a-z]{1,5}\d{3,5}[a-z]{0,3}\s+)?(?:(?:новая|новый|продам|дисковая|циркулярная)\s+)*(?:шлифмашин\w*|шлифовальная машина|полировальная машина|перфоратор|пила|торцовка|виброплита|дрель)\b[^,]*?\bдля\s+(?:грунта|пиломатериалов|декора|стен|потолк\w*|бетона|распила|резки|шлифовки|полировки|дерева|металла|камня|кузова)\b',title):
        title=re.sub(r'(?i)\bдля\b','',title,count=1)
    return ACCESSORY.search(title)


def latin(text):
    return re.sub(r'\b(?:'+'|'.join(ALIASES)+r')\b',lambda m:ALIASES[m[0].lower()],text,flags=re.I)

def codes(model):
    return re.findall('[a-z]+|[0-9]+|[^a-z0-9 ]',model.lower())

def extended(query):
    if not normalize_query(query):
        return False
    brand,m=query.split(' ',1)
    if re.search(r'(?i)\b(?:professional|lasercut|lxt|xgt|basic|adore|smart|style|dedica)\b',m):return False
    if brand.lower()=='makita' and re.fullmatch(r'(?i)\d{4}(?!W$|MM$|V$|MAH$|AH$)[A-Z]{1,5}',m):return True
    if re.fullmatch(r'(?i)Husqvarna \d{3}R(?:XT)?|ELITECH МПШ *\d{4}Э|Wortex LX DG *\d{4}',query):return True
    if not re.fullmatch(BRAND,brand) or not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9 ./-]{2,34}',m):
        return False
    if brand.lower()=='metabo' and re.fullmatch(r'(?i)W \d+ \d+-\d+',m): return True
    if (brand+' '+m).lower() in ('garlyn barista compact','dremel moto saw'):
        return True
    return bool(re.search(r'\d',m) and re.search('[a-zA-Z]{2}',m)
                and not re.search(r'(?i)^(?:ip|kg|mm|volt|mah|kw|gb|tel)\s*\d|\d\s*(?:kw|mm|kg|mah|ah|volt|w|v)$',m)
                and not re.search(r'(?i)\b(?:kit|new|case|profi|original|for|type|model)\b',m))

def verified(brand,model,text):
    query=normalize_query(brand+' '+model)
    if not extended(query):
        return None
    pattern=r'\s*'.join(map(re.escape,codes(model)))
    if re.search(r'(?<!\w)'+re.escape(brand)+r'[\s!-]+'+pattern+_VARIANT,latin(text),re.I):
        return query

def variants(query):
    brand,m=query.split(' ',1)
    if not (extended(query) or re.fullmatch(MODEL,m)):
        return []
    if re.search(r'\d\s+\d',m):return []
    compact=m.replace(' ','')
    spaced=re.sub(r'(?i)([a-z])(\d)',r'\1 \2',compact)
    full=re.sub(r'(?i)(\d)([a-z])',r'\1 \2',spaced)
    alternatives=[brand+' '+v for v in (compact,full,spaced) if v!=m]
    alternatives.extend(a+' '+m for a,b in ALIASES.items() if b.lower()==brand.lower())
    return list(dict.fromkeys(alternatives))[:2]

PART_TITLE=re.compile(r'(?i)\b(?:запчаст\w*|выключател\w*|шестерн\w*|ротор\w*|статор\w*|якорь|регулятор\w*|подшипник\w*|шина с цепью|на разбор|плата управления|кнопка включения|ремкомплект)\b')

def canonical(brand,m):
    compact=m.replace(' ','')
    if not re.search(r'\d\s+\d',m) and re.fullmatch(MODEL,compact):
        return brand+' '+compact.upper()
    return normalize_query(brand+' '+m)

# Restore only a literal extension of a known model, never a catalogue suggestion alone.
_ENDING = re.compile(
    r'(?i)(?:\s*([-/])\s*(\d{1,4}(?:-[a-z]{1,3})?|[a-z]{1,3}\d{0,2})'
    r'|([a-z]{1,4}\d{0,2})|\s+(AE|AC|LI|BL|LTX|DFR|DRE|DCE|BCE|SRE|DFV|DSE|REA|RE|TE|XE|PE|PC|GT|Z|Q|PRO|G\d))'
    r'(?![\w/+–-]|\.\d)')
_UNIT = re.compile(r'(?i)^(?:W|KW|V|AH|MAH|WH|KG|MM|CM|GB|BYN|KIT|NEW|BY|MADE|SDS)$')


def complete_model(row, query):
    if not valid_query(query) or row.get('productClass') == 'replica':
        return query
    title = row.get('title') or ''
    body = row.get('text') or ''
    if (PART_TITLE.search(title) or accessory(title) or
            re.search(r'(?i)на запчасти|на запасные части|реплика|копия|совместим', body)):
        return query
    brand, base = query.split(' ', 1)
    if not re.fullmatch(MODEL, base) or base.isdigit():
        return query
    pattern = r'\s*'.join(map(re.escape, codes(base)))
    prefix = re.compile(r'(?<![\w/-])' + pattern, re.I)
    anchor = re.compile(r'\b' + re.escape(brand) + r'[\s:!]+$', re.I)
    candidates = set()
    for value in (title, body):
        value = latin(value.translate(_DASH))
        for hit in prefix.finditer(value):
            before, after = value[:hit.start()], value[hit.end():]
            suffix = _ENDING.match(after)
            if not suffix:
                if re.match(r'[\w/-]|\s+[A-Za-z]{1,3}\b',after):
                    return query
                continue
            code = (suffix[2] or suffix[3] or suffix[4]).upper()
            if code in ('PRO', 'EX') or _UNIT.fullmatch(code):
                continue
            if (not anchor.search(before) or
                    re.search(r'(?i)\b(?:для|аналог|под|вместо|типа|к)\s+\S+\s*$',before)):
                return query
            rest = after[suffix.end():]
            if re.match(r'(?i)\s*(?:/|[+]|или\b|or\b|[a-z]{1,4}\d*\b)',rest):
                return query
            if code.isdigit() and re.match(NUMERIC_UNIT,rest,re.I):
                return query
            model = base.replace(' ','').upper() + (suffix[1] or '') + code
            candidate = canonical(brand,model)
            if not valid_query(candidate):
                return query
            candidates.add(candidate)
    return candidates.pop() if len(candidates)==1 else query


def confirmed_extension(row, query, quote):
    # A bare model name cannot establish which battery bundle was advertised.
    if not (row.get('text') or '').strip() and re.search(r'(?i)аккумуляторн|шурупов[её]рт|гайков[её]рт', row.get('title') or ''):
        return False
    offers = quote.get('offers') or []
    for offer in offers:
        name = offer.get('name') or ''
        if not matches(query, name):
            return False
        if re.search(r'(?i)\b(?:solo|без акб|без аккумулятора|body only)\b', name):
            if not (row.get('pricing') or {}).get('bare'):
                return False
        sku = re.search(r'\b\d{7,8}\b', name)
        if sku and re.search(r'\b\d{7,8}\b', row.get('text') or '') and sku[0] not in row['text']:
            return False
    return bool(offers)


def dedica(text):
    coffee = re.findall(r'(?i)\bDelonghi\s+Dedica(?:\s+Style)?\s+EC\s*(685\.(?:BK|W|R|M))'+_VARIANT,text)
    if coffee and len(set(x.upper() for x in coffee)) == 1 and len(set(
            x.upper() for x in re.findall(r'(?i)\bEC\s*(\d{3}\.[a-z]+)',text))) == 1:
        return 'DeLonghi EC'+coffee[0].upper()

def designation(text):
    hit = re.search(r'(?i)\bФиолент\s+Б\s*([1-4])\s*[-–]\s*(\d{2})(?![\w/+–-]|\s+(?:[а-яa-z]{1,2}|pro|plus|max|плюс|профи)\b)',text)
    if hit:
        return 'Фиолент Б'+hit[1]+'-'+hit[2]
    if re.search(r'(?i)\bBosch\s+PLL\s*1\s*P'+_VARIANT,text):
        return 'Bosch PLL 1 P'
    patterns = (
        ('Einhell',r'(TC-CS\s*\d{3,4}(?:/\d+)?)'),
        ('Husqvarna',r'(\d{3}\s*R(?:XT)?)'),
        ('Makita',r'(\d{4}\s*(?:MG|NB|RK))'),
        ('ELITECH',r'(МПШ\s*\d{4}Э)'),
        ('Wortex',r'(LX\s+DG\s*\d{4})'),
        ('AEG',r'(?:18\s*V\s+)?(BSB\s*\d{2}G\d-\d{3}\s*C)'),
    )
    for brand,code in patterns:
        m=re.search(r'(?i)\b'+brand+r'\s+'+code+_VARIANT,text)
        if m:
            model=re.sub(r'\s+','',m[1]).upper()
            if brand=='Wortex':model='LX DG '+model[4:]
            if brand=='Einhell':model='TC-CS '+model[5:]
            if brand=='ELITECH':model='МПШ '+model[3:]
            return brand+' '+model


def identify(row, record):
    title = latin(row.get('title',''))
    title = re.sub(r'(?i)\b(\w+)\s+\1\b',r'\1',title)
    text = title+' '+(row.get('text') or '')[:1600]
    if not record.get('model') and not row.get('ocr_confirmed') and re.search(r'(?i)фиолент\s+б\s*\d',text):
        if len(set(re.findall(r'(?i)Б\s*(\d)\s*[-–]\s*(\d{2})',text)))>1 and re.search(r'(?i)\d\s*(?:р|руб)\b',text):
            return None
    def fields(source):
        data = {str(k).casefold(): str(v).strip() for k,v in (source or {}).items() if v}
        name = data.get('бренд') or data.get('brand','')
        return (name if re.fullmatch(BRAND,name) else '', data.get('модель') or data.get('model',''))

    def from_text(value):
        special=designation(latin(value))
        if special:
            return special.split(' ',1)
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
            if suffix and suffix[1].lower() not in ('c','kit','new','by','w','v','ah','kw','mah'):
                model += suffix[1]
        return name, model

    sources = [fields(record),fields(row.get('ocr_confirmed')),from_text(title),
               fields((row.get('ai') or {}).get('facts')),fields(row.get('photoModel')),
               from_text(text[len(title):])]
    brand = next((name for name,_ in sources if name), '')
    if row.get('productClass') == 'replica' or PART_TITLE.search(title) or accessory(title.split(',')[0]):
        return None
    # Never combine models from explicitly conflicting brands.
    if not brand:
        return None
    if not record.get('model') and not (row.get('ocr_confirmed') or {}).get('Модель'):
        special=designation(latin(text))
        if special and special.split()[0].lower()==brand.lower():return special
        for name,value in sources[3:5]:
            if not name and not value:continue
            if name and name.lower()!=brand.lower():
                continue
            q=verified(brand,value,text)
            if q and not re.fullmatch(MODEL,value):
                return canonical(brand,value)
        m=re.search(r'\b'+re.escape(brand)+r'\s+((?:GBH\s*\d-\d{2}\s*[A-Z]{1,4}|PowerMaxx BS \d+ BL|EasyImpact\.\d+|F-Z1C-DH02-26|W \d+ \d+-\d+|Barista Compact))'+_VARIANT,text,re.I)
        if m:
            return canonical(brand,m[1])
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

def _shop_items(response):
    # Shop.by lists seller rows separately from catalog models.
    for block in re.split(r'<div\b(?=[^>]*\bModelList__ModelBlockRow\b)',response.text)[1:]:
        tag=block.split('>',1)[0]
        if 'ShopItemList__ItemBlockRow' not in tag:
            continue
        amount=re.search(r'data-price="(\d+(?:\.\d+)?)"',tag)
        name=re.search(r'ModelList__NameBlock[^>]*>(.*?)</span>',block,re.S)
        price=re.search(r'ShopItemList__PriceItemBlock[^>]*>.*?PriceBlock__PriceFirst[^>]*>\s*<span>([\d\s]+,\d\d)</span>\s*<span>\s*(?:Ђ|р\.|BYN|Br)\s*</span>',html.unescape(block),re.S)
        if name and price and amount:
            visible=''.join(price[1].split()).replace(',','.')
            if abs(float(visible)-float(amount[1]))<0.005:
                yield re.sub('<[^>]+>','',name[1]).strip(),str(response.url),visible


def parse(host, response):
    if host=='catalog.onliner.by':
        payload = response.json()
        products = payload['products']
        if not isinstance(products,list) or (not products and payload.get('total') != 0):
            raise ValueError('incomplete search')
        for p in products:
            price=(p.get('prices') or {}).get('price_min') or {}
            if price.get('currency')=='BYN':
                yield p['full_name'],p['html_url'],price['amount']
        return
    t=response.text
    if host=='1k.by':
        for part in t.split('class="prod__link">')[1:]:
            name=part.split('<',1)[0]
            offer=re.search(r'data-url-offers="([^"]+)" class="money__val">([\d\s]+,\d\d)[^<]*</span><span class="money__cur">б\.р\.</span>',part)
            if offer and re.search(r'class="prod__qty">[1-9]\d*<',part):
                yield name,offer[1],''.join(offer[2].split()).replace(',','.')
        return
    if host=='www.amd.by':
        links={html.unescape(n):u for u,n in re.findall(r'<a href="(https://www\.amd\.by/[^"]+)">([^<>]+)</a>',t)}
        for name,price in re.findall(r'<a [^>]*data-product_name="([^"]+)"[^>]*data-product_price="(\d+(?:\.\d+)?)\s*(?:ƃ|BYN)"[^>]*>Купить</a>',t):
            link=links.get(html.unescape(name))
            if link:
                yield name,link,price
        return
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
        yield from _shop_items(response)
        for part in re.split(r'data-label=["\x27]name["\x27][^>]*>',t)[1:]:
            name=re.search(r'ModelList__NameBlock[^>]*>(.*?)</(?:a|span|div)>',part,re.S)
            price=re.search(r'<[^>]*ModelList__PriceBlock[^>]*>',part)
            if name and price:
                attrs=dict(re.findall(r'(data-price|data-link)="([^"]+)"',price[0]))
                amount=attrs.get('data-price','')
                if attrs.get('data-link') and re.fullmatch(r'\d+(?:[.,]\d+)?',amount):
                    yield re.sub('<[^>]+>','',name[1]).strip(),attrs['data-link'],amount.replace(',','.')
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
    from tool_series import VALID
    return bool(normalize_query(query)) if manual else bool(
        normalize_query(query) and (re.fullmatch(r'(?i)Фиолент Б[1-4]-\d{2}|Bosch PLL 1 P|P\.I\.T\. P(?:WS|SR)\d{2,3}-[A-Z]|BLACK&DECKER (?:KC\d{2}[A-Z]{2}|\d{4})|Feng Bao FB-\d\d-\d\d|Master Becker MB\d{4}-A',query)
        or re.fullmatch(BRAND+' '+MODEL, query) or extended(query) or VALID.fullmatch(query)))


def matches(query,name):
    query = normalize_query(query)
    name = latin(' '.join(name.translate(_DASH).split()))
    if re.search(r'(?i)\bхомут(?:ы|а)?\s+(?:боковой\s+)?(?:ручки|рукоятки|рукояти)(?=\b|_)',name):return False
    if re.fullmatch(r'(?i)Milwaukee M(?:12|18)',query):return False
    if re.match(r'(?i)^Wortex DG',query) and re.search(r'(?i)\bLX\s*DG',name):return False
    if re.search(r'(?i)\b(?:шлифподошва|переходная рамка|двигатель|мотор|пистолет распылительный)\b',name):return False
    if re.search(r'(?i)\bнабор\b(?! бит\b)|\bDCK\d|\s\+\s',name) and not re.fullmatch(r'(?i)DeWalt DCK[\w-]+',query):return False
    if re.search(r'(?i)\b(?:пильный диск|зарядн\w* устройств\w*|зарядное|шина для|полотно для|торцовая головка|сверло|бур для)\b',name):return False
    if query:
        brand,sku=query.split(' ',1)
        if sku.isdigit() and not re.search(r'(?i)\b'+re.escape(brand)+r'\s+'+sku+r'(?![\w./-])',name):return False
    if re.search(r'(?i)\b(?:коллектор|крыльчатка|пружина|запасные части|реле|уплотнитель|прокладка)\b',name):return False
    if re.search(r'(?i)\b(?:кольцо|сальник|боёк|боек|щеткодержатель|подшипник|втулка|поршень|шестерня|манжета|ремкомплект)\b',name):
        return False
    if (re.fullmatch(r'(?i)Makita DSP\d{3}ZJ',query) and
            re.fullmatch(re.escape(query)+r' \(без АКБ, кейс\)',name,re.I)):
        return True
    if not query or PART_TITLE.search(name) or accessory(name) or _EXTRA.search(name):
        return False
    if re.fullmatch(r'(?i)DeLonghi EC685\.(?:BK|W|R|M)',query):
        return bool(re.fullmatch(r'(?i)(?:кофеварка\s+)?Delonghi\s+Dedica(?:\s+Style)?\s+EC\s*'+re.escape(query.split()[1][2:]),name))
    from tool_series import VALID, exact_offer
    if VALID.fullmatch(query) and not query.casefold().startswith('фиолент б'):return exact_offer(query,name)
    if query.casefold().startswith('фиолент б'):
        return exact_offer(query,name) or bool(re.fullmatch(r'(?i)(?:(?:штроборез|бороздодел)\s+)?'+re.escape(query)+r'(?:\s+\(ИДФР\d+\))?',name))
    if not re.fullmatch(BRAND+' '+MODEL, query):
        if extended(query):
            brand,m=query.split(' ',1)
            return bool(verified(brand,m,name))
        # Keep the entire designation, including colour and version, in order.
        pattern = re.escape(re.sub(r' *- *', '-', query))
        name = re.sub(r' *- *', '-', name)
        return bool(re.search(r'(?<![\w/-])'+pattern+_VARIANT, name, re.I))
    brand,model=query.split(' ',1)
    model=model.replace(' ','')
    pattern=r'[\s-]*'.join(map(re.escape,re.findall('[a-z]+|[0-9]+|[^a-z0-9]', model.lower())))
    if model.isdigit() and re.search(r'\b'+model+r'\s+[a-z]{1,6}\d*\b',name,re.I):
        return False
    if model.isdigit() and re.search(r'\b'+model+r'\b(?:'+NUMERIC_UNIT[1:]+')',name,re.I):
        return False
    return (re.search(r'(?i)\b'+re.escape(brand)+r'\b',name)
            and re.search(r'(?i)(?<!\w)'+pattern+_VARIANT,name))

_cooldown={}
_market_cache={}
_INTERVAL={'shop.by':3.5,'7745.by':1.4,'www.21vek.by':1.5,
           'catalog.onliner.by':1.0,'1k.by':1.2,'www.amd.by':1.6}
_next={}
_gates={}


def _delay(value):
    from email.utils import parsedate_to_datetime
    if value.isdigit() and len(value)<9:
        return int(value)
    try:
        return max(0,parsedate_to_datetime(value).timestamp()-time.time())
    except (ValueError,TypeError,OverflowError):
        return 3600


async def source(client,host,query,original=None):
    loop=asyncio.get_running_loop()
    if host not in _gates or _gates[host][0] is not loop:
        _gates[host]=(loop,asyncio.Lock())
    async with _gates[host][1]:
        market_key=(host,query,original) if host in marketplaces.SITES else None
        if market_key:
            from copy import deepcopy
            expires, cached = _market_cache.get(market_key, (0, None))
            if expires > time.monotonic():
                return deepcopy(cached)
        for attempt in range(2):
            if time.monotonic() < _cooldown.get(host,0):
                return dict(failed=host,paused=True,reason='cooldown')
            wait=_next.get(host,0)-time.monotonic()
            if wait>0:
                await asyncio.sleep(wait)
            _next[host]=time.monotonic()+_INTERVAL.get(host,2)
            result=await _fetch(client,host,query,original)
            if market_key and result and result.get('marketOffers'):
                if len(_market_cache)>=500:
                    _market_cache.pop(next(iter(_market_cache)))
                _market_cache[market_key]=(time.monotonic()+300,deepcopy(result))
            if not result or not result.get('temporary'):
                return result
            if attempt:
                _cooldown[host]=time.monotonic()+60
                return result
            await asyncio.sleep(2)


async def _fetch(client,host,query,original):
    if host==onliner_positions.HOST:
        path,key='/products/'+query['key']+'/positions',None
    else:
        path,key=SITES[host]
    try:
        r=await client.get('https://'+host+path,params={key:query} if key else None,timeout=7)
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
        if r.status_code in (403,429,498) or (r.status_code==503 and 'Retry-After' in r.headers):
            seconds=_delay(r.headers.get('Retry-After',''))
            _cooldown[host]=time.monotonic()+max(900,seconds)
            return dict(failed=host,paused=True,reason=str(r.status_code))
        if r.status_code>=500 or r.status_code==408:
            return dict(failed=host,temporary=True,reason=str(r.status_code))
        r.raise_for_status()
        if host in marketplaces.SITES and re.search(
                r'(?i)<title>[^<]*(?:captcha|access denied|проверка браузера|just a moment|'
                r'доступ ограничен|проверка безопасности|вы не робот)|\bwbaas-challenge\b',r.text[:16000]):
            _cooldown[host]=time.monotonic()+3600
            return dict(failed=host,paused=True,reason='challenge')
        if not r.content or re.search(r'(?i)<title>[^<]*(?:captcha|access denied|проверка браузера|just a moment)',r.text[:8000]):
            raise ValueError('unavailable')
        if host==onliner_positions.HOST:
            return onliner_positions.extract(query,r.json())
        if host in marketplaces.SITES:
            items=list(marketplaces.entries(host,r,original or query))
            if items:return dict(host=host,marketOffers=items)
            _cooldown[host]=time.monotonic()+60
            return dict(failed=host,paused=True,reason='unverified')
        parsed=False
        for title,link,amount in parse(host,r):
            parsed=True
            if re.search(r'(?i)нет в наличии|под заказ|снят с производства',title):continue
            url=urljoin('https://'+host,html.unescape(link))
            if urlsplit(url).netloc!=host or not url.startswith('https://'):
                continue
            if matches(original or query,html.unescape(title)) and 0<float(amount)<1000000:
                offer=dict(host=host,url=url,price=float(amount),name=html.unescape(title))
                if host==onliner_positions.CAT:
                    payload=r.json()
                    ref=onliner_positions.linked(payload,title,url)
                    if ref:
                        product=next(p for p in payload['products'] if p.get('id')==ref['pid'])
                        if re.search(r'(?i)без (?:акб|аккумулятора|батареи)',product.get('description') or ''):
                            offer['bareOnly']=ref['bareOnly']=True
                    if ref and sum(bool(matches(original or query,p.get('full_name',''))) for p in payload['products'] if p.get('prices'))==1:
                        detail=await source(client,onliner_positions.HOST,ref)
                        if detail and detail.get('merchants'):
                            offer.update(detail)
                        else:
                            return dict(failed=host,reason='positions:'+str((detail or {}).get('reason','unverified')))
                    elif ref:
                        return dict(failed=host,reason='multiple_variants')
                return offer
        if not parsed and host=='catalog.onliner.by' and r.json()['products']:
            return dict(failed=host,reason='no_verified_prices')
        if not parsed and host!='catalog.onliner.by':
            if not re.search(r'(?i)ничего не найден|не нашли|не найдено|не дал результатов|нет результатов|не смогли найти|нет в наличии|нет предложений|товар отсутствует|снят с производства',r.text):
                return dict(failed=host,reason='parse')
    except httpx.TimeoutException:
        return dict(failed=host,temporary=True,reason='timeout')
    except httpx.TransportError:
        return dict(failed=host,temporary=True,reason='transport')
    except httpx.HTTPStatusError as exc:
        return dict(failed=host,reason=str(exc.response.status_code))
    except (ValueError,TypeError,KeyError,AttributeError):
        return dict(failed=host,reason='parse')

_locks=[asyncio.Lock() for _ in range(16)]
_cache={}
def quote_ttl(result):
    return (30 if result.get('price') else 7) * 86400


async def lookup(query, *, refresh=False, partial=None):
    query = normalize_query(query)
    if not query:
        raise ValueError('model')
    key=query.lower()
    async with _locks[hash(key)%len(_locks)]:
        cached=_cache.get(key)
        if cached and (not refresh or time.time()-cached['at']<10) and time.time()-cached['at']<quote_ttl(cached):
            return cached
        # A partial search records successful negatives too. Expire the original
        # snapshot even if a single source keeps failing on successive runs.
        if refresh or not partial or partial.get('query')!=query or time.time()-partial.get('started',0)>=7*86400:
            partial={}
        started=partial.get('started',time.time())
        statuses=dict(partial.get('sources',{}))
        market=list(partial.get('marketOffers',[]))
        hosts=[h for h in SITES if statuses.get(h) not in ('empty','hit')]
        answers={o['host']:o for o in partial.get('offers',[]) if o.get('host') in SITES and o.get('host') not in marketplaces.SITES}
        async with httpx.AsyncClient() as client:
            for index,term in enumerate([query]+variants(query)):
                if not hosts:break
                replies=await asyncio.gather(*(source(client,h,term) if not index else
                                               source(client,h,term,query) for h in hosts))
                again=[]
                for h,reply in zip(hosts,replies):
                    if reply and reply.get('failed'):
                        statuses[h]=reply.get('reason','unavailable')
                    elif reply and reply.get('marketOffers'):
                        market.extend(reply['marketOffers'])
                        statuses[h]='hit'
                    elif reply and reply.get('price'):
                        answers[h]=reply
                        statuses[h]='hit'
                    else:
                        statuses[h]='empty'
                        again.append(h)
                if answers:break
                hosts=again
        offers=list(answers.values())
        failed=[h for h in SITES if statuses[h] not in ('empty','hit')]
        offers=sorted((o for o in offers if o and 'price' in o),key=lambda x:x['price'])
        offers=list({o.get('url',i):o for i,o in enumerate(offers)}.values())
        if len(offers)>=3:
            center=statistics.median(o['price'] for o in offers)
            offers=[o for o in offers if center/1.8<=o['price']<=center*1.8]
        if len(offers)==2 and offers[1]['price']>2*offers[0]['price']:
            offers=[]
        result=dict(query=query,offers=offers,at=time.time(),searchVersion=3,
                    started=started,sources=statuses,status='priced' if offers else
                    'unavailable' if failed else 'not_found')
        if market:
            result['marketOffers']=market
            if not offers:
                result.update(marketplaces.consensus(market))
                result['confidence']='низкая' if not result.get('price') else 'средняя'
        if failed:
            result.update(failed=failed,error=not (result.get('price') or result.get('candidatePrice')))
        if offers:
            spread=offers[-1]['price']/offers[0]['price']
            result.update(price=round(statistics.median(o['price'] for o in offers),2),
                          confidence='средняя' if len(offers)>1 and spread<=1.25 else 'низкая')
        if len(_cache)>=1000:
            _cache.pop(next(iter(_cache)))
        if not failed and not result.get('error'):
            _cache[key]=result
        return result
