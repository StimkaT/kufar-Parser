"""Перепродажа: география, тип продавца и вес для оценки."""
import json
import math
import purchase_rules
import re
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT = dict(fanipol=30, uruchye=30, ipWeight=55, localBoost=10,
               fanLat=53.7465074, fanLon=27.3263128, uruLat=53.945833, uruLon=27.689722,
               minsk=True, private=True, ip=False)
FANIPOL = (53.7465074, 27.3263128)
URUCHYE = (53.945833, 27.689722)
IP = re.compile(r'\b(?:ип|индивидуальный предприниматель)\b',re.I)
SHOP = re.compile(r'\b(?:ооо|оао|зао|чуп|уп|одо|иностранное предприятие|магазин|интернет-магазин)\b',re.I)

def applies(profile):
    return bool(re.fullmatch(r'(?:mkt_(?:personal_)?)?(?:resale_\d+_\d+|mow_work|mow_service|[a-f0-9]{10,32})',profile or ''))

def normalize(q):
    spec = q.get("spec")
    if q.get("resale") and spec in ("2_2","4_3","mow_work","mow_service") and q.get("limits") is None:
        from mowing import TRIGGERS
        lo,hi = {"2_2":(3,6),"4_3":(17,20),"mow_service":(40,130)}.get(spec,(None,None))
        q["limits"] = dict(enabled=True,minimum=lo,maximum=hi,require_engine=True,skip_parts=True,
                           driven=220 if spec=="mow_service" else None,
                           triggers=list(TRIGGERS) if spec=="mow_service" else [])
    if applies(q.get('profile')):
        purchase_rules.migrate(q)
        if q.get('purchase') is None:
            q['only_private'] = not q.get('only_non_private')
            q['purchase'] = default_purchase()
            q.setdefault('only_non_private', False)
        q.update(region='', area=[], locations={})
    return q


def default_purchase():
    return dict(regions={'7': []}, circles={'5:144': 30, 'uruchye': 30})


@lru_cache(maxsize=1)
def purchase_centers():
    result = {}
    for r in json.loads((ROOT/'regions.json').read_text(encoding='utf-8')):
        if r.get('area') and r.get('bbox') and r['type'] in ('city','urban_settlement','working_village','district'):
            west,south,east,north = r['bbox']
            result[f"{r['region']}:{r['area']}"] = ((south+north)/2, (west+east)/2)
    result.update({'5:144': FANIPOL, '5:158': (53.9905,27.6757), 'uruchye': URUCHYE})
    return result


@lru_cache(maxsize=4)
def _load_rules(path, revision):
    from config import load_config
    return {q['profile']: q for q in load_config(path)['queries'] if applies(q.get('profile'))}


def rules():
    import locations
    path = Path(locations.filters('config.yaml')).resolve()
    if not path.exists():
        return {}
    return _load_rules(path, path.stat().st_mtime_ns)


def matches_market(q, card, details=None, summary=None):
    f = {**(card.get('facts') or {}), **((details or {}).get('facts') or {})}
    price = (summary or {}).get('price')
    return purchase_rules.matches(q, card, details or {}, f, card.get('price_byn') if price is None else price)


def matches_area_seller(q, card, details=None):
    f = {**(card.get('facts') or {}), **((details or {}).get('facts') or {})}
    return accepts_purchase(q, f, card_kind(card, details))


def matches_purchase(q, card, details=None, summary=None):
    return matches_area_seller(q, card, details) and matches_market(q,card,details,summary)


def accepts_purchase(q, f, kind):
    if q.get('only_private', not q.get('only_non_private')) and kind != 'private':
        return False
    if q.get('only_non_private') and kind not in ('ip','shop','company'):
        return False
    buy = q.get('purchase') or default_purchase()
    regions, circles = buy['regions'], buy.get('circles',{})
    if not regions and not circles:
        return True
    region, area = str(f.get('region_code','')), str(f.get('area_code',''))
    if region in regions and (not regions[region] or area in regions[region]):
        return True
    centers_by_code = purchase_centers()
    xy = point(f) or centers_by_code.get(f'{region}:{area}')
    return bool(xy and any(key in centers_by_code and distance(xy, centers_by_code[key]) <= km + 1e-9
                           for key, km in circles.items()))

def validate(data):
    if not isinstance(data,dict) or set(data)-set(DEFAULT):
        raise ValueError()
    data={**DEFAULT,**data}
    for k,v in data.items():
        if type(DEFAULT[k]) is bool:
            if type(v) is not bool:
                raise ValueError()
            continue
        lo,hi=(50,57) if k.endswith('Lat') else (20,34) if k.endswith('Lon') else (0,100)
        if type(v) not in (int,float) or not lo<=v<=hi:
            raise ValueError()
    if not (data['private'] or data['ip']):
        raise ValueError()
    return data

@lru_cache(maxsize=1)
def settings():
    path=ROOT/'data/radar.sqlite3'
    if path.exists():
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='journal'").fetchone():
                row=db.execute("SELECT body FROM journal WHERE uid='options'").fetchone()
                if row:
                    return validate(json.loads(row[0]).get('trade',DEFAULT))
    return dict(DEFAULT)

@lru_cache(maxsize=1)
def centers():
    out={}
    for r in json.loads((ROOT/'regions.json').read_text(encoding='utf-8')):
        if r.get('region')==5 and r.get('area') and r.get('bbox') and r.get('type') in ('city','urban_settlement','working_village'):
            west,south,east,north=r['bbox']
            out[str(r['area'])]=((south+north)/2,(west+east)/2)
    out['144']=FANIPOL
    out['158']=(53.9905,27.6757)  # Боровляны Минского района
    return out

def distance(a,b):
    lat,lon=map(math.radians,a)
    y,x=map(math.radians,b)
    h=math.sin((lat-y)/2)**2+math.cos(lat)*math.cos(y)*math.sin((lon-x)/2)**2
    return 12742*math.asin(math.sqrt(min(1,h)))

def point(item):
    coords=item.get('coordinates') or item.get('geo') or item
    if isinstance(coords,(list,tuple)) and len(coords)==2:
        lon,lat=coords
    elif isinstance(coords,dict):
        lat=coords.get('latitude',coords.get('lat'))
        lon=coords.get('longitude',coords.get('lon',coords.get('lng')))
    else:
        return
    try:
        lat,lon=float(lat),float(lon)
        if 20<=lat<=34 and 50<=lon<=57:
            lat,lon=lon,lat
        if 50<=lat<=57 and 20<=lon<=34:
            return lat,lon
    except (TypeError,ValueError):
        return

def metadata(item):
    info={}
    xy=point(item)
    if xy:
        info.update(lat=xy[0],lon=xy[1])
    name=' '.join(str(p.get('v','')) for p in item.get('account_parameters') or []
                  if isinstance(p,dict) and p.get('p') in ('name','company_name','legal_form'))
    kind=str(item.get('seller_type','')).casefold()
    if SHOP.search(name) or kind in ('shop','organization','store','legal_entity'):
        info['trade_kind']='shop'
    elif IP.search(name) or kind in ('ip','individual_entrepreneur'):
        info['trade_kind']='ip'
    return info

def nearby(f,policy):
    region=str(f.get('region_code',''))
    if policy['minsk'] and region=='7':
        return True
    xy=point(f)
    if not xy and region=='5':
        xy=centers().get(str(f.get('area_code','')))
    return bool(xy and any(policy[key]>0 and distance(xy,(policy[tag+'Lat'],policy[tag+'Lon']))<=policy[key]+1e-9
                           for key,tag in [('fanipol','fan'),('uruchye','uru')]))

def classify(f,text,policy=None):
    # Seller identity is independent of the purchase area.
    kind=f.get('trade_kind')
    if kind=='shop' or SHOP.search(text):
        return 'shop'
    if kind=='ip':
        return 'ip'
    if f.get('private_confirmed') is True and not f.get('is_company') and not IP.search(text):
        return 'private'
    return 'company' if f.get('is_company') else 'unknown'

def card_kind(card,details=None,policy=None):
    details=details or {}
    f={**(card.get('facts') or {}),**(details.get('facts') or {})}
    return classify(f,(card.get('subject') or '')+' '+(details.get('description') or card.get('description') or ''),policy)

def visible(profile,card,details=None):
    if not applies(profile):
        return True
    return matches_purchase(rules().get(profile,{}),card,details)

def local(card,details=None):
    return nearby({**(card.get('facts') or {}),**((details or {}).get('facts') or {})},settings())

def purchasable(card,details=None):
    return local(card,details) and settings().get(card_kind(card,details)) is True

def ad_kind(ad,text=''):
    f=dict(getattr(ad,'trade_facts',None) or {},region_code=ad.region_code,area_code=ad.area_code,
           is_company=ad.is_company,private_confirmed=ad.private_confirmed)
    return classify(f,text)

def accepts(q,ad,text=''):
    kind=ad_kind(ad,text)
    if q['profile'].startswith('mkt_'):
        return True
    facts=dict(getattr(ad,'trade_facts',None) or {},region_code=ad.region_code,area_code=ad.area_code)
    return accepts_purchase(q, facts, kind)
