"""Conservative model and unit checks for passport labels."""
import re

BRANDS = set("""bull asilak parkside webasto fermer ruiba ikea tnyan kitfort hitachi tenyn
talim dwt cimar sturm pirelli continental michelin eberspacher rubi maunfeld katana
vitek kaffit startul wmf lavor nikkey stiga einhell husqvarna nespresso nivona edon
thule dunlop bort wortex huter bosch dewalt makita stihl karcher festool""".split())
ALIASES = {'бош':'bosch','bosh':'bosch','девалт':'dewalt','девольт':'dewalt',
           'скипер':'skiper','хитачи':'hitachi','булл':'bull',
           'асилак':'asilak','руиба':'ruiba','никкей':'nikkey',
           'парксайд':'parkside','китфорт':'kitfort','штиль':'stihl'}
CANDIDATE = re.compile(r'(?i)\b[a-z]{2,6}[- ]?\d{3,}[a-z]*\b')
CODE = re.compile(r'(?i)\b([a-z]{2,6})[- ]?(\d{3,5})(?:[.]\d{1,3})?[a-z]{0,4}(?:\d[a-z]{0,2})?(?:[-/][a-z0-9]{1,5})*(?!\w)')
AMBIGUOUS = set('mig mag mma tig rpm mah ssd ddr ram usb lux max pro mm cm led w rms din iso bmw audi ford mercedes bao'.split())
PARTS = re.compile(r'(?i)\b(?:для|аналог|совместим\w*|вместо|под акб|запчаст\w*|насадк\w*|аккумулятор\w*|зарядн\w*|кейс|шина|диски)\b')
UNITS = {
    'напряжение':r'(?:в|v|вольт(?:а|ов)?)',
    'мощность':r'(?:[кk]?(?:вт|w|ватт(?:а|ов)?)|л[./]?с[.]?)',
    'давление':r'(?:бар|bar|мпа|атм|psi)',
    'объём':r'(?:м?л|литр(?:а|ов)?|см[³3]|смкуб[.]?|м[³3])',
    'вес':r'(?:к?г|kg|g)',
    'озу':r'(?:[гм]б|[gm]b)',
}
UNITS['объем']=UNITS['объём']


def numeric_issue(k,v,text):
    if k=='размер' and re.fullmatch(r'(?i)\d+(?:[.,]\d+)?\s*(?:л|мл|кг|вт|бар)',v):
        return 'unit'
    if k=='мощность' and re.fullmatch(r'(?i)\d{1,2}w',v) and (
            re.search(re.escape(v)+r'[- ]?\d{2}',text,re.I) or
            re.search(r'(?i)\d+\s*л[.]?\s*с\b',text)):
        return 'oil_grade'
    if k not in UNITS:
        return ''
    val=re.sub(r'\s+','',v.casefold()).replace(',','.').rstrip('.').replace('см.куб','смкуб')
    if k=='мощность' and re.fullmatch(r'\d+(?:\.\d+)?лошад(?:ей|ок)',val):
        return ''
    match=re.fullmatch(r'(\d+(?:\.\d+)?(?:[/–-]\d+(?:\.\d+)?)*)('+UNITS[k]+')',val)
    if not match:
        return 'unit'
    numbers=[float(x) for x in re.split(r'[/–-]',match[1])]
    if not min(numbers)>0:
        return 'zero'
    if k=='напряжение':
        if max(numbers)>1000:
            return 'voltage_range'
        if match[2]=='в':
            if re.fullmatch(r'\d\s+в',v) and not re.search(
                    r'(?i)(?:напряжени\w*|питание|акб)\s*[:=-]?\s*'+re.escape(v)+r'\b',text):
                return 'voltage_context'
            pattern=r'(?<![\d.,])'+re.escape(v.strip())+r'(?!\w)'
            hits=list(re.finditer(pattern,text,re.I))
            if not any(not re.match(r'\s*(?:1(?![\d.,])(?:\s|$|[),.;])|одном\b|комплекте\b|наличии\b)',text[h.end():],re.I)
                       and '\n' not in h.group() for h in hits):
                return 'voltage_context'
    return ''


def suggest(title,y,brands):
    if y.get('модель') or not CANDIDATE.search(title):
        return '', 'outside'
    hits=list(CODE.finditer(title))
    if (len(hits)==2 and re.search(r'(?i)\b(?:с насадкой|с адаптером|с переходником)\b',
                                   title[hits[0].end():hits[1].start()])):
        hits=hits[:1]
    if len(hits)>1 and len({(h[1].lower(),h[2]) for h in hits})==1:
        hits=hits[:1]
    if len(hits)!=1:
        return '', 'multiple_or_partial'
    h=hits[0]
    prefix=h[1].casefold()
    if PARTS.search(title[:h.start()]) or re.search(r'(?i)\b(?:набор|комплект)\b',title):
        return '', 'compatibility_or_set'
    if prefix=='makita' and len(h[2])==4 and y.get('бренд','').lower()=='makita':
        suffix=re.match(r' [A-Z]{1,3}\b',title[h.end():])
        return title[h.start(2):h.end()+(suffix.end() if suffix else 0)], 'restored'
    if prefix in brands or prefix in AMBIGUOUS or prefix in ('donlop','accord','yamaha','line','series','top','dec','fr','black'):
        return '', 'brand_or_spec'
    if re.match(r'(?i)\s*(?:nm|нм|мм|mm|вт|w|л\.с\.|гб|gb|ватт)\b',title[h.end():]):
        return '', 'compatibility'
    if not y.get('бренд'):
        return '', 'brand_uncertain'
    if re.match(r'[./-]\w|\s+\d{2,}\b',title[h.end():]):
        return '', 'possible_suffix'
    if h.start()>3 and re.search(r'(?i)\b(?:tc|te|tp)-$',title[:h.start()]):
        return title[h.start()-3:h.end()], 'restored'
    return h.group(), 'restored'
