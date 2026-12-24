'''Supplement validated passports only with unambiguous literal measurements.'''
import re
from collections import defaultdict

UNITS = {
    'мощность': r'к?вт|k?w|ватт(?:а|ов)?|л\.?[ \t]*с\.?',
    'напряжение': r'вольт(?:а|ов)?|v|В',
    'ёмкость аккумулятора': r'(?:м?а|m?a)[ \t]*[·*.-]?[ \t]*(?:ч|h)',
    'давление': r'бар(?:а|ов)?|bar|мпа|mpa',
    'объём': r'литр(?:а|ов)?|л|l',
    'вес': r'кг|kg',
    'момент': r'[нn][ \t]*[·*]?[ \t]*[мm]',
}
NUMBER = r'(?<![\w.,])\d{1,5}(?:[.,]\d{1,3})?[ \t]*'
RULES = {k:re.compile(NUMBER+'(?:'+unit+r')(?!\w)',re.I) for k,unit in UNITS.items()}
WHEELS = re.compile(r'\b(?:кол[её]с\w*|шин[аы]?|резин\w*|автодиск\w*|диски?\b|дисков\b)',re.I)
RIM = re.compile(r'(?<!\w)[rр] *(?:1[0-9]|2[0-6])\b',re.I)
TYRE = re.compile(r'\b[1-3]\d\d */ *\d\d *[rр] *\d\d\b',re.I)
PCD = re.compile(r'\b[3-8] *[xх×] *(?:[89]\d|1\d\d)(?:[.,]\d)?(?!\w)',re.I)
OFFSET = re.compile(r'\b[еe][тt] *-?\d{1,2}\b',re.I)
HUB = re.compile(r'\b(?:dia|цо|ступиц\w*|центральное отверстие)\s*[:=]?\s*(\d{2,3}(?:[.,]\d+)? *мм)\b',re.I)
BLADE = re.compile(r'\b(?:болгарк\w*|ушм|штроборез\w*|плиткорез\w*|пил[аы])\b',re.I)
DIAMETER = re.compile(r'(?:диаметр(?:ом)?\s+диска|диск\s*[Øø⌀])\s*[:=]?\s*(\d{2,3} *мм)\b',re.I)
EXCLUDE = re.compile(r'\b(?:совместим\w*|подходит|вместо|от|до|без|не|под|для|около|примерно)\s*[^,.;\n]{0,24}$|(?:\d\s*[-–—/×xх])\s*$',re.I)


def complete(row, facts):
    if not facts:
        return
    title = row['title']
    text = title+'\n'+row['text']
    found = defaultdict(dict)
    def collect(key, pattern, group=0):
        for m in pattern.finditer(text):
            value = m[group]
            before, after = text[max(0,m.start()-55):m.start()], text[m.end():m.end()+24]
            if re.search(r'[-−]\s*$',before) and key in UNITS:
                continue
            if EXCLUDE.search(before) or re.match(r'\s*(?:/|[-–—]\s*\d|в минуту|в час)',after,re.I):
                continue
            if key in UNITS:
                num = float(re.match(r'[\d.,]+',value)[0].replace(',','.'))
                if num<=0 or (re.search(r'\d $',before) and re.match(r'\d{3}\D',value)):
                    continue
                if key=='напряжение' and value.endswith('В') and re.match(r'\s*1\b(?!\s*(?:А|Ah))',after):
                    continue
                if key=='напряжение' and (num>1000 or value.endswith('в') and not re.search(r'напряжени[ея]\s*[:=]?\s*$',before,re.I)):
                    continue
                if key=='объём' and re.match(r'[\s.]*[сc]\b',after,re.I):
                    continue
            norm = re.sub(r'\s+','',value.casefold()).replace(',','.')
            found[key].setdefault(norm,value)
    for k,pattern in RULES.items():
        collect(k,pattern)
    if BLADE.search(title):
        collect('диаметр',DIAMETER,1)
    elif WHEELS.search(title) and (RIM.search(text) or TYRE.search(text) or OFFSET.search(text)):
        collect('диаметр',RIM)
        collect('размер',TYRE)
        collect('разболтовка',PCD)
        collect('вылет',OFFSET)
        collect('ступица',HUB,1)
        if RIM.fullmatch(facts.get('модель','')):
            del facts['модель']
        if facts.get('бренд','').casefold() in ('диск','диски','колеса','колёса'):
            del facts['бренд']
    present={k.casefold().replace('ё','е') for k in facts}
    for key,values in found.items():
        if len(values)==1 and key.replace('ё','е') not in present:
            facts[key]=next(iter(values.values()))
