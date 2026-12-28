"""Conservative title fallback for tool families with nonstandard designations."""
import re

# Brand, tool in the title, complete series pattern (spaces are optional).
RULES = (
    ('Weissgauff', 'осушитель воздуха', r'WADS \d{4} (?:WH|BL) Compact'),
    ('Hardy', 'плиткорез', r'\d{4}-\d{6}'),
    ('Фиолент', 'бороздодел|штроборез', r'Б \d-\d{2}'),
    ('Зубр', 'шурупов[её]рт', r'ДШЛ-\d{2,3}-\d{2}'),
    ('Интерскол', 'шурупов[её]рт', r'ДА-\d{2}/\d{2}ЭР \d{2}'),
    ('Huter', 'культиватор', r'МК \d{4}/\d{3}'),
    ('Hitachi', 'пила', r'C \dU\d'),
    ('Metabo', 'ушм|болгарка', r'W \d{1,2}-\d{3}'),
    ('Oasis', 'шлифмашина', r'GV-\d{2,3} Pro'),
    ('Milwaukee', 'реноватор|пила', r'(?:M12 |M18 )?\d{4}-\d{2}'),
    ('Karcher', 'мойка', r'K[234567] Power Control(?: Flex)?'),
    ('DCK', 'перфоратор', r'KRH\d{3,4}-\d{2}'),
    ('Black&Decker', 'шлифмашина', r'KA \d{3}-QS'),
    ('Magnum', 'генератор', r'LT\d{4}B'),
    ('Einhell', 'пила', r'TC-CS \d{3,4}'),
    ('Stern', 'шлифмашина|болгарка', r'AG\d{3}C\+'),
    ('Ruiba', 'винтоверт|импакт', r'RB-SD\d{4}W'),
    ('Ермак', 'шурупов[её]рт', r'ДША-\d{2}В'),
    ('КВТ', 'перфоратор', r'Профи HB-\d{2}-\d{2}'),
    ('Bosch', 'перфоратор', r'GBH \d DFE'),
)
def pattern(code):
    return code.replace(' ', r'\s*').replace('-', r'\s*-\s*').replace('/', r'\s*/\s*')

SERIES = [(b, re.compile(t,re.I), pattern(c)) for b,t,c in RULES]
VALID = re.compile('|'.join(re.escape(b)+' '+c for b,_,c in SERIES),re.I)
BLOCK = re.compile(r'(?i)перегорел|неисправ|не работает|под ремонт|на запчасти|в разбор|реплика|копия|аналог\b|прокат|аренда|требует ремонта')
END = r'(?![\w/+–-]|\.\d|\s+(?:[a-z]+[\d-]*|\d+\s*[-/]|плюс|комплект)\b)'

def identify_title(title,body):
    import retail
    title=retail.latin(title.translate(retail._DASH))
    title=re.sub(r'(?i)\bbosh\b','Bosch',title)
    if not re.search(r'\d',title):
        # A category alone is safe only when the description names the same product.
        for b,t,c in SERIES:
            if b not in ('Weissgauff','Hardy'):continue
            if not re.fullmatch(t.pattern+r'(?:\s+'+b+r')?',title.strip(),re.I):continue
            lead=r'^(?:компактный\s+)?осушитель воздуха(?: для дома)?\s+' if b=='Weissgauff' else '^'
            hit=re.match(lead+b+r'\s+('+c+')'+END,body.strip(),re.I)
            if hit and not BLOCK.search(body) and len(re.findall(c,body,re.I))==1:
                return b+' '+' '.join(hit[1].upper().split())
        return
    if BLOCK.search(title+' '+body) or re.search(
            r'(?i)\b(?:вал|диски?|ремень|ручка|провод|части|кнопка|щетка|шнур|двигатель|мотор|подошва|переходник|под|для|набор)\b',title):
        return
    brands={b.lower() for b in retail.BRANDS+[b for b,_,_ in SERIES]
            if re.search(r'(?i)\b'+re.escape(b)+r'\b',title)}
    if len(brands)!=1:return
    for brand,tool,code in SERIES:
        if brand.lower() not in brands or not tool.search(title):continue
        prefix=r'\b'+re.escape(brand)+r'\s+'
        hit=re.search(prefix+'('+code+')'+END,title,re.I)
        if brand=='Milwaukee':
            hit=re.search(prefix+'('+code+r')(?=\s+M(?:12|18) FUEL$)',title,re.I) or hit
        if brand=='Hitachi':
            hit=re.search(prefix+'('+code+r')(?=\s+Japan$)',title,re.I) or hit
        if not hit and brand=='DCK':
            hit=re.search(r'\b('+code+r')\s+DCK\s*$',title,re.I)
        if not hit:continue
        model=re.sub(r'\s*([/-])\s*',r'\1',hit[1].upper())
        model=re.sub(r'\s+',' ',model)
        if brand=='Фиолент':model=model.replace(' ','')
        # Multiple designations, including alternatives in the body, are ambiguous.
        compact=lambda s:re.sub(r'\s+','',s.upper())
        mentions=re.findall(r'(?<!\w)('+code+r')(?![\w/-])',title+' '+body,re.I)
        if any(compact(v)!=compact(model) for v in mentions):return
        if re.search(r'(?i)\b(?:flex|premium|plus|max|compact|home|car)\b',body) and brand=='Karcher' and 'FLEX' not in model:return
        query=brand+' '+model
        if VALID.fullmatch(query):return query

def exact_offer(query,name):
    """Match the full variant. Allow a bracketed manufacturer SKU or bare label."""
    brand,model=query.split(' ',1)
    parts=re.findall(r'[a-zа-яё]+|\d+|[^\w\s]',model.lower())
    suffix=r'(?:\s*\[\d{7,10}\]|\s*\(без АКБ\))?'
    if brand.lower()=='oasis':suffix=r'(?:\s+400)?'
    return bool(re.fullmatch(re.escape(brand)+r'\s+'+r'\s*'.join(map(re.escape,parts))+suffix,name,re.I))
