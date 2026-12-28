"""Comparable-lot safeguards shared by market history and current prices."""
import re
import retail


def profile(row, record):
    title = row.get('title', '').lower().strip()
    facts = (row.get('ai') or {}).get('facts') or {}
    text = ' '.join((title, str(row.get('text') or '')[:2400].lower(),
                     str(facts.get('Комплектация') or '').lower(),
                     str(facts.get('Состояние') or '').lower()))
    # Keep only item facts from the opening description, never the vote,
    # price target, or a model mentioned later as an incorrect comparison.
    review = record.get('offerReview') or {}
    snapshot = review.get('snapshot') or {}
    note = ''
    if snapshot.get('title') == row.get('title'):
        note = re.split(r'[.!?]\s+|парсер|при цене|ошибочно', str(review.get('comment') or '').lower(), 1)[0][:300]
    if note:
        text = note+' '+text
    wheel = re.search(r'\br\s?(\d{2})\b', text) if 'диск' in title else None
    part = bool(re.search(r'^(?:б/у\s+|нов\w+\s+)?(?:запчаст\w*|на запчасти|щ[её]тки|ротор|статор|якорь|патрон|корпус|сопло|редуктор|капучинатор|акб|зарядное устройство|кейс|бак для|насадка)\b', title)
                or re.search(r'(?:продам|прода[её]тся|только) (?:запчасти|корпус|патрон|щ[её]тки|ротор|сопло)\b|по запчастям|в разборе|указана только за .*дуги', text))
    part = part or bool(retail.PART_TITLE.search(title))
    kind = 'part' if part else ('wheel'+wheel[1] if wheel else '')
    if not part and 'кофе' in text:
        kind = 'coffee'
        for name, pattern in [
            ('portable', r'портативн|походн|nanopresso|wacaco'),
            ('capsule', r'капсульн|zes[ -]?100|dolce\s*gusto|nespresso|zes-?100'),
            ('espresso', r'рожков|dedica|\bec\s*685|холдер'),
            ('filter', r'капельн'),
            ('automatic', r'зернов|з[её]рна|кофемолк|автоматическ|spidem|intelia'),
            ('espresso', r'молотого кофе')]:
            if re.search(pattern, text):
                kind = name
                break
    bare = bool(re.search(r'тушк[аиу]|без (?:акб|аккум|батаре|зу\b|заряд)|(?:акб|батаре\w*) (?:отдельно|за доплату)|нет заряд', text))
    missing = bare or bool(re.search(r'можно доукомплектовать|без (?:кейс|штатив|треног|комплект)|неполный комплект|за отдельную плату|цена (?:за|только за) (?:дуги|штуку|один)', text))
    clean = re.sub(r'неисправност\w* нет|без неисправност\w*|не работает только от сети', '', text)
    broken = bool(re.search(r'на запчасти|донор\w*|не\s*рабоч|не работает|не включается|неисправ|под ремонт|требует ремонта|заменить якорь|слабый удар|есть искра|искрит|акб слаб|аккумулятору хана|не делает пышную пен|не заводится', clean))
    doubtful = bool(re.search(r'не проверял|проверить нечем|без проверки|не знаю работает', text))
    obsolete = bool(re.search(r'\bni[ -]?cd|никель.кадм|низкую ликвидность|устаревш|снят[ао]? с производства|spidem villa|zepter zes|engelbert strauss', text))
    if wheel and wheel[1]=='14' and re.search(r'старой .*резин|изношенн', text):
        obsolete = True
    query = None if part else retail.identify(row, record)
    if not part and row.get('productClass') != 'replica' and not record.get('model'):
        m = re.search(r'\bmilwaukee\s+(m(?:12|18)[ -]+(?:bdd|fid[23]|fdd[23]|fpd[23]|fir\d+)(?:-\d+)?)\b', text)
        if m:
            query = 'Milwaukee '+m[1].replace(' ', '').upper()
    if query and re.fullmatch(r'(?i)Milwaukee M(?:12|18)', query):
        match = re.search(r'(?i)\bm(12|18)[ -]+(bdd|fid[23]|fdd[23]|fpd[23]|fir\d+)(-\d+)?\b', text)
        query = ('Milwaukee ' + re.sub(' ', '', match[0]).upper()) if match else None
    if not query and not part and row.get('productClass') != 'replica':
        m = re.search(r'\b([a-z]{2,5}\d{3,5}[a-z]?)\s+(makita|bosch|metabo)\b', title)
        if m:
            query = m[2].title()+' '+m[1].upper()
    if (re.search(r'\b(?:на запасные части|на з/?ч)\b',text)
            or re.match(r'^(?:двигатель|мотор|подошва|шток|штанга|тарелка) для\b',title)
            or re.match(r'^(?:зарядн\w*|батарея|аккумуляторы?)\b',title)):
        kind='part'
        query=None
    return dict(kind=kind, bare=bare, missing=missing, broken=broken, doubtful=doubtful,
                obsolete=obsolete, query=query, reviewed=bool(note))


def compatible(a, b):
    if a['kind'] == 'part' or a['kind'] != b['kind']:
        return False
    if a['missing'] != b['missing'] or a['bare'] != b['bare']:
        return False
    # Compare repairs to working units, accounting for repairs in the calculator.
    if b['broken'] or b['doubtful']:
        return False
    return not (a['query'] and b['query'] and a['query'].lower() != b['query'].lower())
