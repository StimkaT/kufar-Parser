"""Literal evidence and bounded classifier outputs have different contracts."""
import json,re
from product_class import LABELS

CLASSES={v.casefold():v for v in LABELS.values()}
UNITS={
    'power':r'[кмkm]?(?:вт|w|ватт(?:а|ов)?)|л\.?\s*с\.?|hp',
    'voltage':r'[кмkm]?(?:в|v|вольт(?:а|ов)?)',
    'weight':r'кг|kg|г|g|килограмм(?:а|ов)?|грамм(?:а|ов)?',
    'volume':r'м?л|m?l|литр(?:а|ов)?|[мmсc]{1,2}[³3]',
    'pressure':r'бар(?:а|ов)?|bar|атм|[км]па|па|psi|[km]?pa',
    'size':r'[смкcmk]?[мm]|дюйм(?:а|ов)?|["″]',
    'other':r'гц|hz|а|a|ма[чh]|ah|а[⋅·* ]?ч|об/мин|%',
}
UNIT=re.compile(r'(?<=\d)\s*(?:'+'|'.join(f'(?P<{k}>{v})' for k,v in UNITS.items())+r')(?!\w)',re.I)
KEYS={'power':'мощност','voltage':'напряжен','weight':'вес|масс',
      'volume':'объем|вместимост','pressure':'давлен',
      'size':'размер|габарит|длин|ширин|высот|диаметр|толщин|глубин'}

def compatible(key,value):
    expected=next((k for k,p in KEYS.items() if re.search(r'\b(?:'+p+')',key)),None)
    if not expected or not re.search(r'\d',value):return True
    found={m.lastgroup for m in UNIT.finditer(value)}
    if found:return found=={expected}
    return expected=='size' and bool(re.fullmatch(r'(?:\d{3}/\d{2}\s*)?[rр]\s*\d{2}|\d+(?:\s*[xх×]\s*\d+){1,2}',value,re.I))

def validated(source,response):
    try:obj=json.loads(response)
    except (ValueError,TypeError):return {}
    if not isinstance(obj,dict):return {}
    facts={}
    source=source.casefold()
    for k,v in list(obj.items())[:20]:
        if not re.fullmatch(r'[А-Яа-яЁё -]{2,30}',k) or not isinstance(v,str):continue
        k,v=k.strip(),v.strip()
        if not k or not 0<len(v)<90 or re.search(r'\d{9}',v):continue
        key=k.casefold().replace('ё','е')
        if re.search(r'телефон|адрес|цен[аы]|контакт',key):continue
        if key=='класс':
            if v.casefold() in CLASSES:facts['класс']=CLASSES[v.casefold()]
        elif v.casefold() in source and compatible(key,v):
            left=r'(?<!\d)(?<!\d[.,])' if v[0].isdigit() else ''
            right=r'(?![а-яёa-z])' if v[-1].isalpha() else r'(?!\d)' if v[-1].isdigit() else ''
            if not re.search(left+re.escape(v.casefold())+right,source):continue
            facts[k]=v
    return facts
