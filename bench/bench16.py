import time,datetime,json,sqlite3,csv,shutil,collections,sys
from pathlib import Path
from unittest.mock import patch
start=time.monotonic()
import radar,autoquote,retail,marketplaces
p=Path('safe15')
assert Path.cwd().name=='bench'
for suffix in ('.sqlite3','-valuation.sqlite3'):
 shutil.copyfile(Path('trial15'+suffix),'trial16'+suffix)
stamp=Path('safe10/repeat.json').stat().st_mtime
class Day(datetime.date):
 @classmethod
 def today(cls):return cls.fromtimestamp(stamp)
class Moment(datetime.datetime):
 @classmethod
 def now(cls,tz=None):return cls.fromtimestamp(stamp,tz)
radar.DB=Path.cwd()/'trial16.sqlite3'
old=json.load(open('safe5/after.json'))
base=json.load(open(p/'baseline.json'))
previous_base=json.load(open('safe14/baseline.json'))
def select(*args):
 return ({uid:set(r['aiSources']) for uid,r in old.items()},
 {uid:stamp+86400 if r.get('status') in ('sold','removed','expired','absent') else 0 for uid,r in old.items()})
original=autoquote.Queue.inputs
def inputs(*args):
 data=original(*args)
 quotes=data[1]
 for path in sorted((p/'positions').glob('*.json')):
  d=json.load(open(path))
  q=d['query']
  ref=d['ref']
  if not d['merchants'] or not retail.matches(q,ref['name']):continue
  offer=dict(name=ref['name'],url=ref['url'],host='catalog.onliner.by',merchants=d['merchants'],price=min(o['price'] for o in d['merchants']))
  k='q:'+autoquote.key(q)
  if any(k=='q:'+autoquote.key(r[1]) and r[0].startswith('Оценено') for r in previous_base.values() if r[1]):continue
  if ref['key']=='dwtaws20125d':
   offer['bareOnly']=True
   for o in offer['merchants']:o['bareOnly']=True
  quotes[k]=dict(query=q,offers=[offer],price=offer['price'],at=stamp,searchVersion=3,status='priced',sources={offer['host']:'hit'})
  data[4]['partial'].pop(k,None)
 for q,o in map(json.loads,(p/'offers.jsonl').open()):
  if q not in ('Edon JS-65/550R','Makita DJV184Z','DeLonghi EC685.W','Makita DTD172Z'):continue
  assert o['merchants'] and retail.matches(q,o['name'])
  k='q:'+autoquote.key(q)
  if quotes.get(k,{}).get('price'):print('cached',q,quotes[k]['price'])
  if any(v[0].startswith('Оценено') and v[1] and autoquote.key(v[1])==autoquote.key(q) for v in base.values()):continue
  quotes[k]=dict(query=q,offers=[o],price=o['price'],at=stamp,searchVersion=3,status='priced',sources={o['host']:'hit'})
  data[4]['partial'].pop(k,None)
 import httpx
 for host in marketplaces.SITES:
  probes=json.loads(Path('safe16',host+'.json').read_text(encoding='utf8'))
  assert len(probes)==20 and {r['query'] for r in probes}==set(json.loads(Path('safe16/models.json').read_text(encoding='utf8')))
  total=0
  for probe in probes:
   if probe['status']!='cards' or probe['http']!=200 or probe['domain']!=host: continue
   q=probe['query']
   k='q:'+autoquote.key(q)
   offers=[]
   for block in probe.get('ld',[]):
    response=httpx.Response(200,content=block.encode(),headers={'content-type':'application/json'})
    offers.extend(marketplaces.entries(host,response,q))
   if not offers: continue
   total+=len(offers)
   record=quotes.setdefault(k,dict(query=q,offers=[],sources={},at=stamp,searchVersion=3))
   if record.get('price'):continue
   record.setdefault('marketOffers',[]).extend(offers)
   record.setdefault('sources',{})[host]='hit'
  print(host,collections.Counter(r['status'] for r in probes),total)
 return data
autoquote.queue.running=True
with patch.object(radar.ai_scope,"select",select),patch.object(time,"time",lambda:stamp),patch.object(datetime,"date",Day),patch.object(datetime,"datetime",Moment),patch.object(autoquote.Queue,'inputs',inputs):
 result=radar.dashboard()
new={x['id']:x for x in result['cards'] if x.get('valuation')}
assert new.keys()==base.keys() and len(new)==2074 and len(result['filterValuations'])==19
out={}
idx=collections.Counter()
for k,r in new.items():
 q=r.get('autoQuote') or {}
 value=(r.get('market') or {}).get('current') or r.get('estimate') or {}
 offers=q.get('offers') or []
 out[k]=[r['valuation'],r.get('retailQuery'),r.get('valuationReason'),q.get('price') or q.get('candidatePrice'),value.get('low'),value.get('high'),len(offers),sorted({o['host'] for o in offers})]
 if r['valuation']==autoquote.STORE:idx.update(out[k][-1])
 if base[k][0]!=out[k][0] or base[k][1]!=out[k][1]:print(k,base[k][:2],out[k][:4],len(offers))
 if k in ('1100428539','1102077902','1096691234','1102506720'):print(k,len(r['photos']),str(r['image'])[:24],r.get('modelEvidence'),r.get('pricing',{}).get('bare'),r.get('priceRejected'),(r.get('vision') or {}).get('model'))
prior=json.load(open('safe15/second.json'))[0]
diff=[(k,v,out[k]) for k,v in prior.items() if v[0].startswith('Оценено') and out[k]!=v]
print('diff',len(diff),diff[:3])
assert not diff and sum(v[0].startswith('Оценено') for v in prior.values())==618
print('all baseline changes',sum(out[k]!=v for k,v in prior.items()))
print(collections.Counter(v[0] for v in out.values()),idx)
print(collections.Counter(v[2] for v in out.values() if v[0]==autoquote.NONE))
for suffix,tables in [('.sqlite3',['journal','price_log','ml_config','history','ml_labels']),('-valuation.sqlite3',['quotes','product_history'])]:
 a=sqlite3.connect(Path('trial15'+suffix));b=sqlite3.connect('trial16'+suffix)
 for t in tables:
  sql='select * from '+t
  x=a.execute(sql).fetchall()
  assert x==b.execute(sql).fetchall(),t
  print(t,len(x))
p=Path('safe16')
name=sys.argv[1]
data=[out,result['filterValuations']]
json.dump(data,open(p/(name+'.json'),'w'),ensure_ascii=False)
if name=='second':assert data==json.load(open(p/'first.json'))
with open(p/(name+'.csv'),'w',encoding='utf-8-sig',newline='') as f:
 w=csv.writer(f)
 w.writerow(['id','before','oldQuery','oldReason','status','query','reason','storeOrCandidate','low','high','offers','sources'])
 for k,v in out.items():w.writerow([k,*base[k],*v])
print('seconds',round(time.monotonic()-start,3))
