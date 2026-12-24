"""Local decision history. Training is opt-in and separate from market prices."""
import json, math, statistics, time, re
from collections import defaultdict
from fastapi import APIRouter, HTTPException, Request
import training_data as td
import ml_core as ml

router=APIRouter()
OFFERS={}
def publish(cards, db):
    global OFFERS
    config=ml.metrics(db)
    version=ml.setting(db,'training_adapter','') or config['status'].get('model') or 'Ollama'
    OFFERS={u:(r,version) for u,r in cards.items()}
    if td.CENTER.exists():
        with td.ro(td.CENTER) as src:
            if src.execute("SELECT 1 FROM sqlite_master WHERE name='ml_config'").fetchone():
                model=ml.setting(src,'personal',{})
                if model.get('active'):return model
    return None

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS buy_reviews(
        id INTEGER PRIMARY KEY,uid TEXT,stamp REAL,quote TEXT,decision TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS by_lot ON buy_reviews(uid,id)")

def current(db):
    return [(u,ts,json.loads(q),json.loads(d)) for u,ts,q,d in db.execute(
        'SELECT uid,stamp,quote,decision FROM buy_reviews WHERE id IN (SELECT max(id) FROM buy_reviews GROUP BY uid) ORDER BY id')]

def check(ok,msg='Проверьте данные'):
    if not ok:raise HTTPException(400,msg)

def number(v):
    check(v is None or (type(v) in (float,int) and 0<=v<=1e9 and math.isfinite(v)),'Сумма должна быть от 0 до 1 млрд BYN')
    return v

def deals():
    if td.RADAR.exists():
        with td.ro(td.RADAR) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='journal'").fetchone():
                return {u:json.loads(b) for u,b in db.execute("SELECT uid,body FROM journal WHERE uid!='options'")}
    return {}

def measure(rows):
    errors=[q['cap']-d['buy'] for u,t,q,d in rows]
    pct=[abs(q['cap']-d['buy'])*100/d['buy'] for u,t,q,d in rows if d['buy']]
    return dict(n=len(rows),mae=round(statistics.mean(map(abs,errors)),2) if errors else None,
        median=round(statistics.median(pct),1) if pct else None,denom=len(pct),
        high=sum(e>0 for e in errors),low=sum(e<0 for e in errors),near=sum(p<=10 for p in pct))

def groups(rows,key):
    result=defaultdict(list)
    for r in rows:result[str(r[2].get(key) or 'Не указано')].append(r)
    return [[k,measure(v)] for k,v in sorted(result.items())]

def eligible(rows,db):
    blocked=set()
    controls=list(td.pilots()[1].values())+list(db.execute("SELECT uid,title,description FROM samples WHERE split='test'"))
    blocked.update(x[0] for x in controls)
    excluded={td.norm(td.clean(x[1])) for x in controls if x[1]}
    prefixes={td.norm(td.clean(x[2]))[:80] for x in controls if x[2]}
    return [r for r in rows if r[0] not in blocked and td.norm(td.clean(r[2]['title'])) not in excluded
            and td.norm(td.clean(r[2].get('text','')))[:80] not in prefixes
            and r[2]['cap']>0 and r[3]['buy']>0 and r[3].get('vote') not in ('Не стал бы покупать','Недостаточно информации')]

@router.get('/api/training/accuracy')
def accuracy():
    with td.center() as db:
        init(db)
        allrows=current(db)
        rows=[r for r in allrows if r[2].get('cap') is not None and r[3].get('buy') is not None]
        count=len(eligible(rows,db))
        model=ml.setting(db,'personal',{})
    journal=deals()
    sales=[]
    trades=[]
    for u,ts,q,d in allrows:
        j=journal.get(u,{})
        if j.get('stage')=='Продано' and j.get('sold') and q.get('sale') is not None and not q.get('alreadySold'):
            sales.append((u,ts,dict(q,cap=q['sale']),dict(buy=float(j['sold']))))
            purchase=float(j.get('purchase') or 0)
            costs=sum(float(j.get(k) or 0) for k in ('delivery','repair','promo'))+float(j.get('extra',q.get('defaultCost',0)) or 0)
            if purchase>0:
                trades.append([q['title'],q['cap'],purchase,q['sale'],float(j['sold']),round(costs,2),round(float(j['sold'])-purchase-costs,2)])
    trend=[]
    for u,ts,q,d in rows:q['day']=td.when(ts).split()[0]
    for day in dict.fromkeys(q['day'] for u,ts,q,d in rows):
        trend.append([day,measure([r for r in rows if r[2]['day']==day])['mae']])
    return dict(trades=trades[::-1],total=len(allrows),overall=measure(rows),sales=measure(sales),count=count,model=model,
        trend=trend[-30:],groups={k:groups(rows,k) for k in ('category','brand','group','version')},
        worst=sorted([[q['title'],q['cap'],d['buy'],round(q['cap']-d['buy'],2)] for u,t,q,d in rows],
            key=lambda r:-abs(r[3]))[:10])

def predict(model,q):
    if not model or not q.get('cap') or q['cap']<=0:return None
    return round(q['cap']*model['rates'].get(q.get('category'),model['ratio']),2)

@router.post('/api/training/personal')
def personal(request:Request,body:dict):
    check(request.headers.get('x-kufar')=='2' and body.get('confirmed') is True)
    with td.center() as db:
        init(db)
        model=ml.setting(db,'personal',{})
        if body.get('action')=='train':
            check(not model.get('active'),'Сначала отключите подсказки')
            rows=eligible([r for r in current(db) if r[2].get('cap') and r[3].get('buy')],db)
            check(len(rows)>=30,'Нужно 30 разных лотов с оценкой')
            cut=len(rows)*4//5
            hold=rows[cut:]
            titles={td.norm(r[2]['title']) for r in hold}
            fit=[r for r in rows[:cut] if td.norm(r[2]['title']) not in titles]
            check(len(fit)>=15,'Мало независимых примеров')
            parts=defaultdict(list)
            for u,ts,q,d in fit:parts[q['category']].append(d['buy']/q['cap'])
            model=dict(ratio=statistics.median([d['buy']/q['cap'] for u,ts,q,d in fit]),
                rates={k:statistics.median(v) for k,v in parts.items() if len(v)>=5},
                baseline=measure(hold)['mae'],control=len(hold),active=False)
            model['error']=measure([(u,ts,dict(q,cap=predict(model,q)),d) for u,ts,q,d in hold])['mae']
        elif body.get('action')=='activate':
            check(model.get('control') and model['error']<model['baseline'],'Нет улучшения на независимых лотах')
            model['active']=True
        else:
            check(body.get('action')=='disable')
            model['active']=False
        ml.put(db,'personal',model)
        td.log(db,'Персональная оценка · '+body['action'])
        return model

def offer(uid,profile=''):
    r,version=OFFERS.get(uid,({},'Нет данных'))
    if not r:
        with td.ro(td.MARKET) as src:
            rec=src.execute('SELECT snapshot FROM favorites WHERE ad_id=?',(uid,)).fetchone()
        if not rec:raise HTTPException(404,'Откройте лот после обновления Радара')
        raw=json.loads(rec[0])
        r=dict(title=raw.get('subject',''),text=raw.get('description',''),price=raw.get('price_byn'))
        if td.RADAR.exists():
            with td.ro(td.RADAR) as src:
                if src.execute("SELECT 1 FROM sqlite_master WHERE name='ml_items'").fetchone():
                    item=src.execute('SELECT parsed FROM ml_items WHERE uid=?',(uid,)).fetchone()
                    if item:r['ai']=dict(facts=td.fields(item[0]))
                if src.execute("SELECT 1 FROM sqlite_master WHERE name='product_classes'").fetchone():
                    item=src.execute("SELECT coalesce(nullif(manual,''),automatic) FROM product_classes WHERE uid=?",(uid,)).fetchone()
                    if item:r['productClass']=item[0]
    opts={}
    deal={}
    if td.RADAR.exists():
        with td.ro(td.RADAR) as src:
            if src.execute("SELECT 1 FROM sqlite_master WHERE name='journal'").fetchone():
                info={u:json.loads(b) for u,b in src.execute('SELECT uid,body FROM journal WHERE uid IN (?,?)',(uid,'options'))}
                opts=info.get('options',{})
                deal=info.get(uid,{})
    opts={**opts,**opts.get('byFilter',{}).get(profile,{})}
    outlook=r.get('market') or {}
    price=outlook.get('current') or r.get('estimate') or {}
    sale=round(price['low']*(1+outlook.get('shift',0)/100),2) if price.get('low') else None
    cost=sum(float(deal.get(k) or 0) for k in ('delivery','repair','promo'))+float(deal.get('extra',opts.get('cost',0)) or 0)
    goal=float(opts.get('profit',100) or 0)
    cap=round(sale-cost-goal,2) if sale is not None else None
    facts=(r.get('ai') or {}).get('facts',{}) or {}
    return dict(title=r['title'],text=r.get('text',''),price=r.get('price'),category=deal.get('category') or r.get('category') or profile,
        brand=deal.get('brand') or facts.get('бренд') or facts.get('brand'),group=r.get('productClass','unknown'),
        version='Radar 2 · '+str(version),cost=cost,goal=goal,profile=profile,cap=cap,market=price.get('median'),sale=sale,
        defaultCost=float(opts.get('cost') or 0),
        peers=r.get('peers',[]),confidence=price.get('confidence'),facts=facts,photo=r.get('image'),
        dealAtReview={k:deal[k] for k in ('stage','purchase','sold','delivery','repair','promo','extra') if k in deal},
        alreadySold=deal.get('stage')=='Продано',weights=opts.get('weight',[30,25,20,10,10,5]))

@router.get('/api/training/buy/{uid}')
def read_buy(uid:str,profile:str=''):
    check(re.fullmatch('[0-9]{1,20}',uid))
    q=offer(uid,profile)
    with td.center() as db:
        init(db)
        row=db.execute('SELECT quote,decision FROM buy_reviews WHERE uid=? ORDER BY id DESC LIMIT 1',(uid,)).fetchone()
        model=ml.setting(db,'personal',{})
    return dict(quote=q,previous=json.loads(row[0]) if row else None,decision=json.loads(row[1]) if row else {},
                personal=predict(model,q) if model.get('active') else None)

@router.post('/api/training/buy/{uid}')
def write_buy(uid:str,body:dict,request:Request):
    check(re.fullmatch('[0-9]{1,20}',uid) and request.headers.get('x-kufar')=='2')
    q=offer(uid,str(body.get('profile',''))[:150])
    check(q['cap']==body.get('cap') and q['price']==body.get('price'),'Цена изменилась. Откройте оценку заново.')
    q['score']=number(body.get('score'))
    with td.center() as db:
        correction=db.execute('SELECT answer FROM corrections WHERE uid=?',(uid,)).fetchone()
        if correction:
            manual=td.fields(correction[0])
            q['manualFacts']=manual
            q['brand']=manual.get('бренд') or q['brand']
            q['group']=next((k for k,v in td.pc.LABELS.items() if v==manual.get('класс')),q['group'])
    vote=body.get('vote','')
    check(vote in ('','Согласен с ИИ','Цена завышена','Цена занижена','Не стал бы покупать','Недостаточно информации'))
    reasons=body.get('reasons',[])
    check(isinstance(reasons,list) and len(reasons)<=15 and all(isinstance(s,str) and len(s)<=80 for s in reasons))
    decision=dict(buy=number(body.get('buy')),resale=number(body.get('resale')),expenses=number(body.get('expenses')),
                  vote=vote,reasons=reasons,note=str(body.get('note',''))[:1000])
    check(decision['buy'] is not None or vote,'Укажите цену или выберите быструю оценку')
    if vote=='Согласен с ИИ':check(q['cap'] is not None and decision['buy']==q['cap'],'Проверьте цену выкупа')
    with td.center() as db:
        init(db)
        db.execute('INSERT INTO buy_reviews(uid,stamp,quote,decision) VALUES(?,?,?,?)',
            (uid,time.time(),ml.pack(q),ml.pack(decision)))
    return dict(ok=True)
