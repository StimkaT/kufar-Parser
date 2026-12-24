"""Category-aware comparison and cross-fitted price adjustments."""
import re, math, statistics
from collections import Counter,defaultdict
from functools import lru_cache

SKIP={'category','region','area','remuneration_type','delivery_enabled','exchange','delivery','city','safedeal_enabled','delivery_price','delivery_type'}
PARTS=r'на запчасти|не включается|не работает|под ремонт|разбит\w*'
DEFECTS=PARTS+r'|трещин\w*|нет зарядки|неоригинальн\w*|замен[её]н\w*|задир\w*|износ\w*|без аккумулятора|после ремонта'
PATTERNS={
 'Процессор':r'\b(?:ryzen\s*[3579]|i[3579])[\s-]*\d{4,5}[a-z]{0,3}\b',
 'ОЗУ':r'(?:озу|ram|оператив\w*)[\s:=-]*(\d{1,3})\s*(?:gb|гб)?',
 'Накопитель':r'(?:ssd|hdd|память)[\s:=-]*(\d{1,4}\s*(?:gb|гб|tb|тб))',
 'Видеокарта':r'\b(?:gtx|rtx|rx)\s*\d{3,4}(?:\s*ti)?',
 'Батарея':r'(?:акб|батаре\w*|аккумулятор\w*)[^\d\n]{0,12}(\d{1,3}%)',
 'Мощность':r'\b\d+(?:[.,]\d+)?\s*(?:к?вт|kw|ватт)\b',
 'Напряжение':r'\b\d+(?:[.,]\d+)?\s*(?:вольт|в|v)\b',
 'Объём':r'\b\d+(?:[.,]\d+)?\s*(?:л|литр\w*)\b',
 'Ёмкость':r'\b\d+\s*(?:mah|мач|а[⋅*]?ч)\b',
 'Артикул':r'(?:артикул|oem)\s*[:№-]?\s*([\w-]{4,24})',
 'Размер рамы':r'рам[аы]\s*[:=-]?\s*(xs|xl|[sml]|\d{2})\b',
 'Год':r'\b(?:19|20)\d{2}\s*г(?:од\w*)?\b',
 'Память':r'\b\d{1,4}\s*(?:gb|гб|tb|тб)\b'}
def clean(v):
    return re.sub(r'\s+',' ',str(v).lower().replace('ё','е').strip())[:100]
def features(row,extra,fix):
    title=clean(row['title'])
    text=title+' '+str(row.get('text','')).lower()
    raw={k:clean(v) for k,v in row['attrs'].items() if k not in SKIP and v not in (None,'',[])}
    try:specs=dict(row['specs'])
    except (ValueError,TypeError):specs={}
    facts={str(k):clean(v) for k,v in specs.items() if v and len(str(v))<=100}
    for key,pattern in PATTERNS.items():
        m=re.search(pattern,text,re.I)
        if m:facts[key]=re.sub(r'\s+','',m.group(1 if m.lastindex else 0)).replace('gb','гб').replace('tb','тб')
    for k,v in extra.items():facts.setdefault(k,clean(v))
    from category_passport import supplement, norm
    additions={}
    supplement(row,additions)
    reserved={norm(k) for k in (*facts,*fix,*row.get('ocr',{}))}
    for key,value in additions.items():
        if norm(key) not in reserved:facts[key]=clean(value)
    risks=[]
    for m in re.finditer(DEFECTS,text):
        if not re.search(r'(?:без|нет|не|никаких)\s+$',text[max(0,m.start()-12):m.start()]) and not re.match(r'\s*(?:нет|отсутствуют)',text[m.end():]):
            risks.append(m.group())
    if risks:facts['Дефекты']=', '.join(dict.fromkeys(risks))[:100]
    facts.update({k:clean(v) for k,v in row.get("ocr",{}).items()})
    for k,v in fix.items():
        if v:facts[k]=clean(v)
        else:facts.pop(k,None)
    common={**raw,**facts}
    words=re.sub(r'idea\s*pad','ideapad',title)
    words=re.sub(r'\b\d+\s*(?:gb|гб|tb|тб|ram|ssd)\b',' ',words)
    words=re.sub(r'\b(?:i[3579][ -]?\d{4,5}[a-z]*|ryzen\s*[3579]\s*\d{4,5}[a-z]*|\d+\s*(?:тб|tb|вт|w|гц))\b',' ',words)
    words=re.findall(r'[a-zа-я0-9]+',words)
    words=[w for w in words if w not in 'и для в на с б у бу новый новая продам продаю торг как срочно ноутбук телефон смартфон'.split()]
    name=' '.join(words) or title
    model=next((x for x in words if any(c.isdigit() for c in x) and not re.match(r'^(?:i[3579]|ryzen|rtx|gtx|ssd|\d{3,}gb)$',x)),None)
    return dict(name=name,model=model,facts=facts,all=common,
                broken=bool(re.search(PARTS,facts.get('Дефекты',''))),words=set(words))

def compare(a,b,lex,semantic):
    if a['broken']!=b['broken']:return 0,[]
    if a['model'] and b['model'] and a['model']!=b['model']:return 0,[]
    for k in ('Артикул','brand','model'):
        if k in a['all'] and k in b['all'] and a['all'][k]!=b['all'][k]:return 0,[]
    keys=a['all'].keys() & b['all'].keys()
    different=[k for k in sorted(keys) if a['all'][k]!=b['all'][k]]
    if any(k.endswith(('_brand','_model')) for k in different):return 0,[]
    if any(k.startswith(('iphone','samsung')) for k in a['words']|b['words']) and (a['words']^b['words']) & {'pro','max','plus','ultra','mini','fe'}:return 0,[]
    overlap=len(a['words'] & b['words'])/max(1,min(len(a['words']),len(b['words'])))
    if not overlap and (semantic is None or semantic<.86 or len(keys)<3):return 0,[]
    base=max(lex,.65*overlap+.35*lex)
    if semantic is not None:base=.78*base+.22*semantic
    importance=lambda k:3 if re.search('процессор|processor|состояние|condition|дефект|видеокарта',k,re.I) else 1
    agree=sum(importance(k) for k in keys if k not in different)
    conflict=sum(importance(k) for k in different)
    attr=(agree+1)/(agree+conflict+2)
    score=.57*base+.43*attr if keys else .86*base
    if not keys and len(a['words'] & b['words'])<2:score*=.65
    if ('Дефекты' in a['facts'])!=('Дефекты' in b['facts']):score*=.8
    # A generic family name is insufficient evidence of the same model.
    if bool(a['model'])!=bool(b['model']):score=min(score,.56)
    variants={'slim','gaming','pro','mini','max','ultra','lite','plus','air'}
    if (a['words']^b['words']) & variants:score=min(score,.56)
    if a['model'] and b['model'] and not (a['words']&b['words']-{a['model']}):score=min(score,.54)
    if a['model'] and b['model'] and len(keys)<2:score=min(score,.68)
    important=sum(bool(re.search('processor|videocard|_ram$|condition|процессор|озу|видеокарта|состояние',k,re.I)) for k in different)
    if important>=2:score=min(score,.58)
    elif important:score*=.91
    return round(100*score),different
