"""Offline export only. Inputs opened read-only, no training or activation."""
import json,re
import training_data as td
from qwen_clean import parsed_ok, build
import product_class as pc

TYPES=re.compile(r'\b(?:кофемашина|кофеварка|стеллажи?|отопитель|плиткорез|мотоблок|нивелир|лазерный уровень|диски|полуавтомат|генератор|коляска|мойка высокого давления|кровать|витрина|шкаф|бензопила|пылесос|багажник|осушитель|культиватор|виброплита|ларь|поперечины|бензогенератор|шины|мотокультиватор|автобокс|штроборез|электростанция|кол[её]са|шурупов[её]рт|болгарка|пила|дрель|перфоратор|шлифмашинк?а|фрезер|винтов[её]рт|гайков[её]рт|лобзик|электролобзик|ушм|импакт|бензорез|шлифовальная машина|сварочный аппарат|электропила)\b',re.I)
PART=re.compile(r'\b(?:для|запчасти|ремонт|аренда|прокат|куплю|чехол|адаптер|патрон|редуктор|якорь|щетки|аккумулятор для)\b',re.I)
UNITS={'мощность':r'\d+(?:[.,]\d+)?\s*(?:к?вт|kw|ватт|w)','напряжение':r'\d+(?:[.,]\d+)?\s*(?:вольт|в|v)','давление':r'\d+\s*(?:бар|bar)','вес':r'\d+(?:[.,]\d+)?\s*кг','размер':r'\d{2,4}\s*[xх×]\s*\d{2,4}(?:\s*[xх×]\s*\d{2,4})?'}
CODE=re.compile(r'\b(?=[a-z0-9-]{4,20}\b)[a-z]{2,6}-?\d{2,6}[a-z0-9-]*\b',re.I|re.ASCII)
def rules(title,body):
    out={}
    if PART.search(title):return out
    m=TYPES.search(title)
    if m:out['тип']=m.group()
    matches={m.group().lower() for pat in (pc.PRO,pc.BRAND,pc.CN) for m in pat.finditer(title)}
    if len(matches)==1:out['бренд']=next(iter(matches))
    for k,pat in {
        'бренд':r"daewoo|thule|stihl|solaris|husqvarna|eland|karcher|dgm|skiper|de['’ ]?longhi|heiler|philips|bort|ballu|мтз|hyundai|shtenli|melitta|edon|штиль|siemens|lifan|royal clima|saeco|jura|krups|nivona|rancilio|gaggia|вортекс|wortex",
        'материал':r'металлическ(?:ий|ие|ая)|деревянн(?:ый|ые|ая)|пластиков(?:ый|ые|ая)',
        'топливо':r'дизельн(?:ый|ая)|бензинов(?:ый|ая)',
        'исполнение':r'аккумуляторн(?:ый|ая)|инверторн(?:ый|ая)|электрическ(?:ий|ая)|ручн(?:ой|ая)|автономн(?:ый|ая)|торцовочная|циркулярная|сабельная|дисковая|бесщ[её]точн(?:ый|ая)',
        'назначение':r'инвалидная|медицинская|строительный|торговый|складской|для гаража',
        'диаметр':r'r\s?(?:1[3-9]|2[0-4])',
        'разболтовка':r'[456][xх×](?:98|100|108|110|112|114[.,]3|120|130)',
    }.items():
        matches=set(re.findall(r'\b(?:'+pat+r')\b',title,re.I))
        if len(matches)==1:out.setdefault(k,next(iter(matches)))
    codes={c for c in CODE.findall(title) if not re.match(r'(?:ip|usb|din|ah|li|ac|dc|led|iso|sds|en|gb|rpm)\d',c,re.I)}
    if len(codes)==1:out['модель']=next(iter(codes))
    for k,p in UNITS.items():
        vals=set(re.findall(r'(?<![\w.,])'+p+r'\b(?!\s*/)',title+'\n'+body,re.I))
        if len(vals)==1:out[k]=next(iter(vals))
    return out

def norm(s):return td.norm(td.clean(s))
def export(db,radar):
    current,tests,*_=td.dataset(db)
    controls=[x[:3] for x in tests.values()]+list(db.execute("SELECT uid,title,description FROM samples WHERE split='test'"))
    ids={str(u) for u,_,_ in controls}
    titles={norm(t) for _,t,_ in controls if t}
    prefixes={norm(b)[:80] for _,_,b in controls if norm(b)}
    for r in current:
        if r['status']=='test' and r['uid'] in ids and r['body']:prefixes.add(norm(r['body'])[:80])
    past={}
    for u,t,b,a in db.execute("SELECT uid,title,description,answer FROM samples WHERE split='pool' ORDER BY rowid DESC"):
        past.setdefault(str(u),(t,b,td.fields(a)))
    parsed={}
    extras=[]
    for u,raw,p,personal in radar.execute("""SELECT uid,body,parsed,exists(select 1 from origins o where o.uid=i.uid and profile glob 'mkt_personal_*') FROM ml_items i ORDER BY created DESC,uid"""):
        item=json.loads(raw)
        t,b=item['title'],item.get('text') or ''
        parsed[u]=td.fields(p)
        extras.append((u,t,b,{},'archive' if personal else 'tools'))
    candidates=[(r['uid'],r['title'],r['body'],r['answer'],r['origin'] or 'current') for r in current if r['status']!='test']
    candidates.extend((u,t,b,a,'previous') for u,(t,b,a) in past.items())
    candidates+=extras
    seen=set()
    texts=set()
    short=set()
    pending=[]
    selected=[]
    for u,t,b,a,origin in sorted(candidates,key=lambda x:({'manual':0,'radar':0,'previous':2,'archive':4,'tools':5}.get(x[4],1 if x[3] else 3),x[0])):
        t,b=td.clean(t)[:140],td.clean(b)[:600]
        if td.SENSITIVE.search(t+' '+b):continue
        key=norm(b)[:80]
        if not norm(t) or u in ids or norm(t) in titles or u in seen or key in prefixes:continue
        if origin=='tools' and not key:
            if norm(t) in short:continue
        elif not key or key in texts:continue
        # Validate each extracted value before merging.
        prev=past.get(u)
        if not a and prev and norm(prev[0])==norm(t) and norm(prev[1])[:80]==key:
            a,origin=prev[2],'previous'
        source=origin
        if not a:
            a=rules(t,b)
            source='rules'
            for k,v in parsed.get(u,{}).items():
                if (k.casefold() in ('модель','мощность','материал','артикул','процессор','видеокарта','размер','напряжение','объём','озу')
                        and k.casefold() not in a and parsed_ok(k.casefold(),v,t,b,a)):
                    a[k.casefold()]=v
                    source='rules+parsed'
        a=td.fields(json.dumps(a,ensure_ascii=False))
        r=dict(uid=u,title=t,description=b,answer=a,source=source,origin=origin)
        if not a or (not key and ('тип' not in a or len(a)<2)) or set(a)=={'класс'}:
            pending.append(r)
            continue
        selected.append(r)
        seen.add(u)
        if key:texts.add(key)
        short.add(norm(t))
    return selected,[r for r in pending if r['uid'] not in seen],controls
def main():
    with td.ro(td.CENTER) as db,td.ro(td.RADAR) as radar:
        rows,review,controls=export(db,radar)
        build(db,rows+review,controls,rules)
if __name__=='__main__':main()
