"""Verify LoRA segments against local evidence without touching the live config."""
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from functools import lru_cache

import product_class as pc
from passport_validation import validated

LIMIT=1500
UNKNOWN=pc.LABELS['unknown']
# Stable equipment labels from the clean training pool. No car makes:
# wheel fitment is not evidence of origin.
EQUIPMENT=dict.fromkeys(('bull','parkside','asilak','fermer','webasto','ruiba',
    'dlt','stohf','tss','hitachi','зубр','kitfort','dwt','vitek','sturm',
    'rubi','gaggia','дгм','девальт','хускварна','метабо','бош','керхер'),'brand')
PRO_SERIES=re.compile(r'\b(?:bosch|бош)\s+(?:g(?:sr|sb|bh|ws|ks|sa|st|ho|dx|dr|ds|ex))\s*[-\d]')
IDENTITY=re.compile(r'^(?:марка|бренд|производитель|модель)\s*[:=]\s*([а-яёa-z0-9-]+)\b',re.M)
SEGMENTS={pc.LABELS[k].casefold():k for k in ('brand','cn')}

def brand_index(db,adapter):
    # A manufacturer alone cannot identify professional models or copies.
    observations=defaultdict(set)
    labels=defaultdict(set)
    for uid,answer in db.execute("SELECT uid,answer FROM samples WHERE run=? AND split='pool'",(adapter,)):
        try:
            item=json.loads(answer)
        except (ValueError,TypeError):
            continue
        if not isinstance(item,dict):continue
        brand=str(item.get('бренд') or '').strip().casefold()
        if not re.fullmatch(r'[а-яёa-z][а-яёa-z0-9-]{2,29}',brand):continue
        observations[brand].add(uid)
        labels[brand].add(SEGMENTS.get(str(item.get('класс')).strip().casefold()))
    return {b:next(iter(keys)) for b,keys in labels.items()
            if len(observations[b])>=3 and len(keys)==1 and None not in keys}

@lru_cache(maxsize=2)
def load_brands(adapter):
    from training_data import CENTER
    try:
        with closing(sqlite3.connect(CENTER.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
            return {**EQUIPMENT,**brand_index(db,adapter)}
    except sqlite3.Error:
        return EQUIPMENT.copy()

AUTO=re.compile(r'\b(?:bmw|бмв|audi|ауди|skoda|шкода|jaguar|ягуар|mercedes|мерседес|volkswagen|vw|ford|форд|porsche|toyota|тойота|volvo|вольво)\b')
WHEEL=re.compile(r'\b(?:диск\w*|кол[её]с\w*|шин[аы]?|r\d{2})\b')
ORIGINAL=re.compile(r'\b(?:оригинал(?:ьн\w*)?|oem)\b')
COMPAT=re.compile(r'\b(?:для|аналог|совместим\w*|под|как|вместо|не|на|подход\w*)\b')

def wheel_origin(title,text):
    if not WHEEL.search(title) or not AUTO.search(COMPAT.split(title,maxsplit=1)[0]):return False
    for part in re.split(r'[.;!?\n]',title+'\n'+text):
        primary=COMPAT.split(part,maxsplit=1)[0]
        if re.search(r'\b(?:колпак|наклейк|болт|чехол|резин)\w*',primary):continue
        origin=ORIGINAL.search(primary)
        make=AUTO.search(primary)
        if origin and make and abs(make.start()-origin.start())<45:return True
    return False

def segment(row,brands):
    key,_=pc.classify(row)
    if key in ('replica','generic','pro'):return key
    title=row['title'].casefold()
    if PRO_SERIES.search(COMPAT.split(title,maxsplit=1)[0]):return 'pro'
    if key!='unknown':return key
    if wheel_origin(title,str(row.get('text') or '').casefold()):return 'brand'
    primary=COMPAT.split(title,maxsplit=1)[0]
    tokens=set(re.findall(r'(?<!\w)[а-яёa-z][а-яёa-z0-9-]{2,29}(?!\w)',primary))
    for field in ('attrs','specs'):
        try:items=dict(row.get(field) or {}).items()
        except (ValueError,TypeError):continue
        for k,v in items:
            if str(k).strip().casefold() in ('марка','бренд','производитель','brand'):
                tokens.add(str(v).casefold().strip())
    tokens.update(IDENTITY.findall(str(row.get('text') or '').casefold()))
    matches={brands[token] for token in tokens if token in brands}
    return next(iter(matches)) if len(matches)==1 else 'unknown'

def verified(row,response,brands,chars=LIMIT):
    bounded=dict(row,title=row['title'][:140],text=row['text'][:chars])
    facts=validated(bounded['title']+'\n'+bounded['text'],response)
    if facts:
        from passport_numbers import complete
        complete(bounded, facts)
        from category_passport import supplement
        supplement(bounded, facts)
        key=segment(bounded,brands)
        facts['класс']=pc.LABELS[key]
    return facts

def radar_classes(db):
    import ml_core as ml
    adapter=ml.setting(db,'training_adapter','')
    if not adapter or not ml.config(db)['enabled']:return {}
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='passport_source'").fetchone():
        return {}
    # Do not reuse stale, fallback or unverified predictions from older workers.
    brands=load_brands(adapter)
    result={}
    for uid,body,label in db.execute("""SELECT i.uid,i.body,
            json_extract(i.parsed,'$.класс') FROM ml_items i
            JOIN passport_source s USING(uid,fingerprint)
            WHERE s.version=? AND json_valid(i.parsed)""",(adapter,)):
        if label not in (pc.LABELS['brand'],pc.LABELS['cn']):continue
        row=json.loads(body)
        key=segment(dict(row,title=row['title'][:140],text=(row.get('text') or '')[:LIMIT]),brands)
        if pc.LABELS[key]==label:result[uid]=key
    return result
