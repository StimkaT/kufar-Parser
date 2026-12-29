"""Recover exact series from OCR of current gallery photos only."""
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
import retail

# Category, manufacturer and complete marking (including variant).
RULES = (
    ('Bosch', r'фрезер', r'POF\d{3,4}AE'),
    ('Bosch', r'шлифмашин|болгарк|ушм', r'GWS\d{1,2}-\d{3}H|GWS[12]\d{3}'),
    ('Bosch', r'нивелир|уровень', r'GLL\d-\d{2}X|GCL\d-\d{2}'),
    ('Bosch', r'шурупов[её]рт', r'PSR\d{3,4}'),
    ('Wortex', r'шлифмашин|жираф', r'(?:LX)?DG\d{4}'),
    ('Makita', r'перфоратор', r'HR\d{4}(?:FT|F|T)?'),
    ('Wortex', r'циркулярн|дисковая пила', r'CS\d{4}L'),
    ('Wortex', r'пылесос', r'VC\d{4}WS'),
    ('Wortex', r'миксер', r'MX\d{4}D'),
    ('Wortex', r'уровень|нивелир', r'LL\d{4}X'),
    ('Pioneer', r'перфоратор', r'RH-M\d{3,4}-\d{2}[A-Z]'),
    ('Starwind', r'перфоратор', r'RH\d{2}Q-\d{3,4}S\d'),
    ('Saeco', r'кофемашин', r'HD\d{4}/\d{2}'),
    ('Makita', r'циркулярк|циркулярная пила|дисковая пила', r'5\d{3}R'),
)
EXCLUDE = re.compile(r'запчаст|ремонт|не\s*работ|сломан|неисправ|реплик|копия|поддел|аналог|совместим|набор|комплект инструмент|без двигателя|продам по част|несколько|аренд|прокат|куплю|щ[её]тк[аи]|якорь|редуктор|подшипник|чехол|фильтр|диск для|пильный диск|патрон для|шланг|мешок для',re.I)
BRANDS = {b.upper() for b,_,_ in RULES}

def identify(row, pages):
    title = row.get('title') or ''
    text = title + ' ' + (row.get('text') or '')
    if (EXCLUDE.search(text) or retail.accessory(title) or retail.PART_TITLE.search(title)
            or row.get('productClass') == 'replica'
            or any((row.get('pricing') or {}).get(x) for x in ('broken','missing','doubtful'))
            or (row.get('pricing') or {}).get('kind') == 'part'):
        return
    vision = row.get('vision') or {}
    if vision.get('model') or re.search('без (?:акб|аккумулятора)|тушка|аккумуляторн',text,re.I):
        return
    seen = defaultdict(set)
    logos = defaultdict(set)
    markings = set()
    plates = defaultdict(set)
    for h, page in pages:
        if page.get('kind') != 'Маркировка / другое':
            continue
        # A separate maker plate can corroborate a wattage-based GWS model.
        labels = [re.sub(r'\s+', '', l['text'].upper()) for l in page.get('lines', [])
                  if .80 <= l['score'] <= 1]
        if (any('ROBERTBOSCH' in t for t in labels)
                and any(re.fullmatch(r'3601[A-Z0-9]{6}', t) for t in labels)):
            for t in labels:
                watts = re.match(r'^([12]\d{3})(?:W|ВТ)(?![A-Z]{2})', t)
                if watts:
                    plates['GWS'+watts[1]].add(h)
        for line in page.get('lines', []):
            value = line['text'].strip().upper()
            score = line['score']
            if .94 <= score <= 1 and value in BRANDS:
                logos[value].add(h)
            if not .91 <= score <= 1:
                continue
            code = re.sub(r'\s+', '', re.sub(r'\s+3601[A-Z0-9]{6}$','',value))
            if re.fullmatch(r'(?:HR|LXDG|DG|POF|GWS|GCL|GLL|PSR|CS|MX|VC|LL|RH|HD)[-M]*\d[\dA-Z/-]{2,14}|5\d{3}R',code):
                markings.add(code)
                seen[code].add(h)
    if len(markings) != 1 or len(logos) != 1:
        return
    code = markings.pop()
    literal = retail.latin(text.upper().replace('ВОРТЕКС','WORTEX').replace('МАКИТА','MAKITA').replace('БОШ','BOSCH')).upper()
    for brand, category, pattern in RULES:
        b = brand.upper()
        if b not in logos or not re.fullmatch(pattern,code) or not re.search(category,title,re.I):
            continue
        explicit = re.search(r'\b'+b+r'\b',literal)
        if any(other.upper()!=b and re.search(r'\b'+re.escape(other.upper())+r'\b',literal) for other in retail.BRANDS):
            return
        if re.fullmatch(r'GWS[12]\d{3}', code):
            if (set(plates) != {code} or not plates[code].difference(seen[code])
                    or not logos[b].intersection(seen[code])
                    or (vision.get('brand') or '').upper() != b
                    or any(t != code for t in re.findall(r'GWS[\dA-Z/-]+',literal.replace(' ','')))):
                return
            if retail.valid_query('Bosch GWS '+code[3:]):
                return 'Bosch GWS '+code[3:], 'OCR маркировки · модель и заводская табличка'
            return
        if not explicit and len(seen[code]) < 2 and not (b=='STARWIND' and (vision.get('brand') or '').upper()==b):
            return
        if not logos[b].intersection(seen[code]) and not (explicit and (vision.get('brand') or '').upper()==b):
            return
        prefix = re.match('[A-Z]+',code)
        if prefix:
            for t in re.findall(r'\b'+prefix[0]+r'[- ]*M?\d[\w/-]*',literal):
                if not code.startswith(t.replace(' ','')):
                    return
        q = brand+' '+code
        if code.startswith('LXDG'):q = 'Wortex LX DG '+code[4:]
        if code.startswith('DG') and re.search(r'\bLX\b',literal):return
        if retail.valid_query(q):
            return q, 'OCR маркировки · фото: '+str(len(seen[code]))

def boxed_model(row,pages):
    title=row.get('title') or ''
    text=title+' '+(row.get('text') or '')
    if (EXCLUDE.search(text) or retail.accessory(title) or retail.PART_TITLE.search(title)
            or re.search(r'(?i)без комплекта|неполный|с акб|с аккумулятор|батаре|\+|или|аналог',text)):
        return
    for brand,pattern in [('Edon',r'JS-\d{2}/\d{3}R'),('Makita',r'DJV\d{3}Z')]:
        title_code=pattern if brand=='Edon' else r'DJV\s*\d{3}Z?(?:\.18v)?'
        if not re.fullmatch(r'(?i)\s*(?:новое\s+)?лобзик\s+(?:электрический\s+)?(?:'+brand+r'\s+)?'+title_code+r'\s*',title):
            continue
        if any(b!=brand and re.search(r'(?i)\b'+re.escape(b)+r'\b',retail.latin(text)) for b in retail.BRANDS):
            continue
        found=set()
        for _,page in pages:
            if page.get('kind')!='Маркировка / другое':continue
            words={l['text'].strip().upper() for l in page['lines'] if .95<=l['score']<=1}
            if any(re.fullmatch(r'(?:DJV\d{3}|JS-\d{2}/\d{3})[\w-]*',w)
                   and not re.fullmatch(pattern,w) for w in words):return
            if brand.upper() in words:
                found.update(w for w in words if re.fullmatch(pattern,w))
        if len(found)!=1:continue
        model=found.pop()
        expected=model[:-1] if brand=='Makita' else model
        if not title.upper().replace(' ','').split('.18V')[0].removesuffix('Z').endswith(expected):continue
        vision=row.get('vision') or {}
        if vision.get('brand') and vision['brand'].casefold()!=brand.casefold():continue
        if vision.get('model') and vision['model'].upper().replace(' ','') not in (expected,model):continue
        if (row.get('text') or '').strip():continue
        return brand+' '+model,'OCR · бренд и полный код на фото, модель в заголовке'

def bare_driver(row,query,pages):
    if not re.fullmatch(r'(?i)Makita DTD\d{3}',query or ''):return
    text=retail.latin((row.get('title') or '')+' '+(row.get('text') or ''))
    base=query.split()[1].upper()
    if (EXCLUDE.search(text) or not re.search(r'(?i)винтов[её]рт|импакт',text)
            or not re.search(r'(?i)\bMakita\s+DTD\s*'+base[3:]+r'\b',text)
            or re.search(r'(?i)акб|батаре|аккум|кейс|заряд|комплект|насадк|\+',text)):
        return
    if any(v!=base for v in re.findall(r'\bD[A-Z]{2}\d{3}[\w-]*',text.upper().replace('DTD ','DTD'))):return
    seen=set()
    for h,page in pages or []:
        if page.get('kind')!='Маркировка / другое':continue
        words={l['text'].strip('. ').upper() for l in page.get('lines',[]) if .95<=l['score']<=1}
        if any(re.fullmatch(r'D[A-Z]{2}\d{3}[\w-]*',v) and v not in (base,base+'Z') for v in words):return
        if {base+'Z','MAKITA'}<=words:seen.add(h)
    if len(seen)>=2:return 'Makita '+base+'Z'

def reports(cards, *, all_categories=False):
    import market, photo_ocr
    result = defaultdict(list)
    try:
        with closing(sqlite3.connect(photo_ocr.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=.3)) as db:
            if not photo_ocr.config(db)['auto']:
                return result
            db.execute('ATTACH DATABASE ? AS archive',(market.PATH.resolve().as_uri()+'?mode=ro',))
            for uid,row in cards.items():
                jigsaw=bool(re.search(r'(?i)лобзик',row.get('title') or ''))
                urls=row.get('photos') or ([row.get('image')] if jigsaw else [])
                driver=re.fullmatch(r'(?i)Makita DTD\d{3}',row.get('retailQuery') or '')
                if not urls or (not driver and (row.get('retailQuery') or not all_categories and not jigsaw and not any(re.search(c,row.get('title') or '',re.I) for _,c,_ in RULES))):
                    continue
                for url in urls[:12]:
                    if not isinstance(url,str):
                        continue
                    m = re.fullmatch(r'/api/market/photos/(\d{1,18})',url)
                    if m:
                        link = db.execute('SELECT url FROM archive.gallery WHERE id=?',(int(m[1]),)).fetchone()
                        if not link:
                            continue
                        url = link[0]
                    item = db.execute('SELECT hash,report FROM links JOIN originals USING(hash) WHERE uid=? AND url=?',(uid,url)).fetchone()
                    if item and item[1]:
                        try:
                            result[uid].append((item[0],json.loads(item[1])))
                        except ValueError:
                            result[uid] = []
                            break
    except (sqlite3.Error,OSError):
        return {}
    return result

def tokens(lines):
    found=set()
    for line in lines:
        if not .94<=line['score']<=1:continue
        code=re.sub(r'^(?:MODEL|МОДЕЛЬ|TYPE|ТИП)\s*[:№-]?\s*','',line['text'].upper().strip())
        code=re.sub(r'\s+','',code)
        if code in BRANDS or any(re.fullmatch(pattern,code) for _,_,pattern in RULES):
            found.add(code)
    return sorted(found)[:8]

def enriched(row,pages):
    # Re-reading one crop is not an independent second photograph.
    extra=(row.get('vision') or {}).get('labelCodes') or {}
    for h,page in pages:
        if h in extra and page.get('kind')=='Маркировка / другое':
            lines=[dict(text=t,score=.94) for t in extra[h]]
            page=dict(page,lines=page.get('lines',[])+lines)
        yield h,page

def recover(row, pages):
    try:
        return (boxed_model(row,pages) or identify(row,enriched(row,pages))) if pages else None
    except (KeyError,AttributeError,TypeError,ValueError):
        return None

def kit_verified(row, query, offer):
    # A laser's type number does not identify its retail package.
    if not re.fullmatch(r'BOSCH(?:GCL|GLL).*',query.upper().replace(' ','')):
        return True
    articles = re.findall(r'(?<!\w)0601[A-Z0-9]{6}(?!\w)',offer.get('name','').upper())
    text = (row.get('title','')+' '+(row.get('text') or '')).upper()
    return len(articles)==1 and bool(re.search(r'(?<!\w)'+articles[0]+r'(?!\w)',text))


def corroborated(row):
    """The full designation must agree independently in the title and OCR."""
    title = row.get('title') or ''
    vision = row.get('vision') or {}
    if EXCLUDE.search(title) or retail.accessory(title) or retail.PART_TITLE.search(title):
        return
    # Accept a spaced OCR code only when both brand and full model agree.
    for brand, pattern in [('Bosch',r'PLL\s*1\s*P'),('Фиолент',r'Б\s*[1-4]-\d{2}')]:
        code = (vision.get('model') or '').strip()
        if (vision.get('brand') or '').casefold()!=brand.casefold() or not re.fullmatch(pattern,code,re.I):
            continue
        model=retail.designation(brand+' '+code)
        if model and re.search(r'(?i)(?<![\w/-])'+pattern+retail._VARIANT,title):
            match=re.search(r'(?i)(?<![\w/-])('+pattern+r')'+retail._VARIANT,title)
            if retail.designation(brand+' '+match[1])==model and not any(
                    b!=brand and re.search(r'(?i)\b'+re.escape(b)+r'\b',retail.latin(title)) for b in retail.BRANDS):
                return model,'OCR и полное обозначение в заголовке'
    for brand, pattern in (('P.I.T.',r'P(?:WS|SR)\d{2,3}-[A-Z]'),
                           ('BLACK&DECKER',r'KC\d{2}[A-Z]{2}|\d{4}'),
                           ('Feng Bao',r'FB-\d\d-\d\d'),
                           ('Master Becker',r'MB\d{4}-[AА]')):
        m = re.search(r'(?i)\b'+re.escape(brand)+r'\s+('+pattern+r')'+retail._VARIANT,title)
        if not m or vision.get('brand') and vision['brand'].casefold()!=brand.casefold():
            continue
        model = m[1].upper().replace('А','A')
        code = (vision.get('model') or '').upper()
        if code == model or (brand=='Master Becker' and code=='MB-'+model[2:].replace('-','')):
            return brand+' '+model,'OCR и полное обозначение в заголовке'
