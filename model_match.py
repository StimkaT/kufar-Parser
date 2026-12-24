"""Model evidence used by both cached matches and time series."""
import re
from collections import defaultdict
from typing import NamedTuple

# Marketing names identify a family. Distinct factory codes remain distinct.
FAMILIES = {
    'magnifica s cappuccino': ('22360', '22366'),
    'magnifica evo': ('29061', '29083'),
    'magnifica start': (), 'magnifica s smart': (), 'magnifica plus': (),
    'magnifica pronto': (), 'eletta': (), 'autentica': (), 'dinamica': (),
    'primadonna': (), 'maestosa': (),
}
ECAM = re.compile(r'\becam[\s.-]*(\d{2,3})[.\s-]?(\d{2,3})(?:[.\s-]?([bsw]))?\b')
CODE = re.compile(r'\b([a-z]{2,6})[ -]?(\d{3,5}[a-z]{0,3})\b')
SERIES = re.compile(r'\b(magnifica|eletta|autentica|dinamica|primadonna|maestosa)\b')


class Model(NamedTuple):
    family: str = ''
    code: str = ''
    color: str = ''
    brand: str = ''


def identify(row, profile, facts):
    confirmed = row.get('ocr_confirmed') or {}
    photo = row.get('photoModel') or {}
    def model(d):
        return d.get('Модель') or d.get('модель') or d.get('model') or ''
    title = row.get('title') or ''
    desc = re.split(r'(?i)\b(?:подходит для|совместим\w* с|в отличие от|аналог)\b',
                    (row.get('text') or '')[:600])[0]
    evidence = ' '.join(map(str, (model(confirmed), title, desc, model(photo),
                                  model(facts), profile.get('query') or ''))).lower()
    text = ' '.join(evidence.replace('de longhi','delonghi').split())
    hit = ECAM.search(text)
    if hit:
        key = hit[1]+hit[2]
        family = next((name for name, ids in FAMILIES.items() if key in ids), 'ecam '+key)
        return Model(family,'ecam'+key,hit[3] or '', 'delonghi')
    if SERIES.search(text) and ('delonghi' in text or 'кофе' in text or profile['kind']=='automatic'):
        name = next((name for name in FAMILIES if name in text), '')
        return Model(name or ('magnifica s' if re.search(r'\bmagnifica s\b',text)
                              else 'magnifica'),brand='delonghi')
    brand = str(facts.get('Бренд') or facts.get('бренд') or facts.get('brand') or '').casefold()
    query = str(profile.get('query') or '').casefold()
    if not brand and ' ' in query:
        brand = query.split()[0]
    # Do not infer arbitrary model codes from incidental numbers in prose.
    source = ' '.join(map(str, (model(confirmed),title,model(photo),model(facts),query))).lower()
    if brand and brand in desc.lower():
        source += ' '+desc.lower().split(brand,1)[1][:28]
    for code in CODE.finditer(source):
        if code[1] not in ('вт','mah','usb','rpm','iso','din','www','tel','gb','ram','ssd','ip'):
            return Model(code[1],code[1]+code[2],brand=brand)
    return Model()


def prepare(pool,cards,profiles,learned):
    models, lookup = {}, defaultdict(set)
    for uid,entry in pool.items():
        item = identify(cards.get(uid) or {'title':entry[0]}, profiles[uid],
                        (learned.get(uid) or {}).get('facts') or {})
        models[uid] = item
        if item.family and item.brand:
            lookup[item.brand,item.family if item.brand=='delonghi' else item.code].add(uid)
    return models, lookup


def extra(model, lookup):
    return lookup.get((model.brand,model.family if model.brand=='delonghi' else model.code),())


def compare(a,b):
    # Relative weight, evidence tier, explanation. Never infer identity from price.
    if not a.family:
        return 1,0,''
    if a.brand and b.brand and a.brand!=b.brand:
        return 0,0,'другая марка'
    if not b.family:
        return .05,0,'модель не подтверждена'
    if a.code and a.code==b.code:
        if a.color and b.color and a.color!=b.color:
            return .95,2,'тот же индекс, другой цвет'
        return 1,2,'совпадает индекс модели'
    if a.family==b.family:
        if a.code and b.code:
            return .30,0,'другая модификация'
        if a.family in ('magnifica','magnifica s','eletta','autentica','dinamica','primadonna','maestosa'):
            return .30,0,'совпадает только серия'
        return .75,1,'совпадает модель, индекс уточнить'
    if a.brand==b.brand=='delonghi':
        if a.family in ('magnifica','magnifica s') or b.family in ('magnifica','magnifica s'):
            if a.family.startswith('magnifica') and b.family.startswith('magnifica'):
                return .30,0,'серия без точной модификации'
        return 0,0,'другая линейка DeLonghi'
    return 0,0,'разные индексы моделей'


def balance(rows):
    exact = sum(w for _,w,t in rows if t)
    rest = sum(w for _,w,t in rows if not t)
    scale = min(1,exact/(3*rest)) if exact and rest else 1
    return [(v,w if t else w*scale) for v,w,t in rows]


def estimate(rows,days,weighted):
    anchors = [(v,w) for v,w,t in rows if t]
    if not anchors:
        return weighted(balance(rows),days)
    # A large number of weak matches must not discard the anchors as outliers.
    pairs = sorted(balance(rows))
    total = sum(w for v,w in pairs)
    def quantile(q):
        acc = 0
        for value,w in pairs:
            acc += w
            if acc >= q*total:
                return round(value,2)
    result = weighted(anchors,days) if len(anchors)>=3 else {}
    result.update(low=quantile(.25),median=quantile(.5),high=quantile(.75),
                  anchors=len(anchors),preliminary=len(anchors)<3)
    if len(anchors)<3 or not result.get('confidence'):
        result.update(confidence='низкая',days=None)
    return result
