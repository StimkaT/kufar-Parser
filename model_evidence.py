"""Conservative model candidates for previously unresolved tool listings."""
import re
import retail

HOMOGLYPHS=str.maketrans('АВЕКМНОРСТУХ','ABEKMHOPCTYX')
BRANDS=retail.BRANDS+' Denzel DLT Rebir Volat Sumake Sparky Wortex Parkside Wadfow Katana BULL WATT Makita Edon Oasis Black&Decker P.I.T. Huter Zubr Crown Hammer Kolner Startul Patriot Fubag'.split()
BRAND_RE=re.compile(r'(?<!\w)('+'|'.join(map(re.escape,BRANDS))+r')(?!\w)',re.I)
SPARE=re.compile(r'(?i)на запасные части|на з/?ч\b|совместим|подходит|запчас|реплик|аналог\b|копия|имитация|только корпус|в разбор|разбираю|донор|прокат|аренда|(?:^|\s)(?:диски?|патрон|шток|подошва|пильн\w*|манжет\w*|шестерн\w*|ремкомплект|резец|шина|вал|удлинитель|направляющ\w*|статор|ручка|переходник|подшипник|зарядка|аккумулятор|кнопка|якорь|буры?|св[её]рл\w*|ротор|щ[её]тк\w*|круг\w*|плата|пилки?|фреза|коронка|штанга|ключи?|кейс для|чехол|сумка)\b')
TOOL=re.compile(r'(?i)перфоратор|гайков[её]рт|болгарк|шлиф|лобзик|дрел|шурупов|винтов[её]рт|пила\b|ушм|фрезер|отв[её]ртк|реноватор|триммер|рубанок|сварочн|пылесос|генератор|кофемашин')
SUFFIX=r'(?:DFR|DRE|DCE|BCE|SRE|DFV|DSE|SDS|REA|RE|TE|XE|PE|S|C|BL|LI|X|D|F|K|Z)'
CODE=re.compile(r'(?i)(?:[A-Z]{1,6}(?:[/-][A-Z]{1,4})?[- ]?\d{1,5}(?:[.-]\d{1,5})?[A-Z]{0,5}(?:[-/][A-Z0-9]{1,6})*|\d{3,5}[A-Z]{1,5})(?: +'+SUFFIX+r')?(?![\w./+-])')
BAD_CODE=re.compile(r'(?i)^(?:IP|KW|KG|SDS|LED|MM|AH|LI|WH|LXT|XGT|M(?:12|18)$)|^\d+(?:V|W|KW|MM|GB|AH)$')

def normalize(t):
    t=retail.latin(t.translate(retail._DASH)).upper()
    return re.sub(r'[А-ЯA-Z0-9]+',lambda m:m[0].translate(HOMOGLYPHS) if re.search('[A-Z0-9]',m[0]) else m[0],t)

def resolve(row,lines=()):
    title=normalize(row.get('title',''))
    body=normalize((row.get('text') or '')[:800])
    p=row.get('pricing') or {}
    if row.get('productClass')=='replica' or p.get('kind')=='part' or p.get('broken') or p.get('doubtful'):return
    if not TOOL.search(title) or SPARE.search(title) or retail.PART_TITLE.search(title) or re.search('(?i)на запчасти|на запасные части|на з/?ч|аналог |реплика',body):return
    if re.search(r'\bдля\s+(?:шуруповерта|дрели|лобзика|болгарки|перфоратора|ушм|пилы)\b',title,re.I):return
    brands=set(BRAND_RE.findall(title))
    if len(brands)>1:return
    found=set()
    for s,photo in [(title,False),(body,False)]+[(normalize(t),True) for t in lines]:
        if photo and not brands:continue
        for match in BRAND_RE.finditer(s):
            brand=match[1]
            if brands and brand not in brands:continue
            if re.search(r'(?i)(?:для|типа|аналог|под|вместо|замена)\s*$',s[:match.start()]):continue
            rest=s[match.end():].lstrip(' ,:-')
            hit=CODE.match(rest)
            if not hit and s==title and not rest.startswith(('ДЛЯ ','ПОД ')):
                hit=re.search('('+CODE.pattern[4:]+r')\s*$',s[:match.start()].strip())
            if not hit:continue
            m=hit[0].strip()
            if re.search(r'^(?:HA|НА|DC|AC)\d+V$',m) or re.match(r',\d',rest[hit.end():]):continue
            if m.endswith(' C') and re.match(r'\s+[А-Я]',rest[hit.end():]):m=m[:-2]
            if BAD_CODE.search(m) or len(m)<4 or m.isdigit():continue
            if hit.string==rest and re.match(r'\s+(?:[A-Z]{1,4}\d*|PRO|PLUS|MAX)\b',rest[hit.end():]):continue
            q=retail.canonical(brand,m)
            if q and retail.valid_query(q):found.add(q)
    if not found and len(brands)==1:
        # A separated brand is usable when the passport and the literal code agree.
        facts=(row.get('ai') or {}).get('facts') or {}
        model=normalize(str(facts.get('модель') or facts.get('Модель') or '')).strip()
        brand=next(iter(brands))
        if (len(model)>=5 and CODE.fullmatch(model) and not BAD_CODE.search(model)
                and re.search(r'(?<!\w)'+re.escape(model)+retail._VARIANT,title,re.I)
                and not re.search(r'(?i)для\s+'+brand,title)):
            q=retail.canonical(brand,model)
            if q and retail.valid_query(q):return q
    if len(found)==1:return found.pop()
