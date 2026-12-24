import sqlite3,json,time,psutil
from lora_class import verified,load_brands
from lora_session import Session
c=sqlite3.connect('file:data/radar.sqlite3?mode=ro',uri=True)
rows=[json.loads(b) for b, in c.execute("select body from ml_items where length(json_extract(body,'$.text'))>=2500 order by uid limit 5")]
s=Session()
try:
 for n,batch in [(600,rows[:1])]+[(n,rows) for n in (600,1500,2500)]:
    start=time.monotonic()
    out=s.predict('run-ac2af1480cd3',batch,n,guard=lambda:psutil.virtual_memory().available>3*2**30)
    facts=[verified(r,a,load_brands('run-ac2af1480cd3'),n) for r,a in zip(batch,out)]
    fields=[{k:v for k,v in f.items() if k.casefold() in ('модель','бренд','мощность','напряжение','тип','класс')} for f in facts]
    root=psutil.Process(s.child.pid)
    rss=sum(p.memory_info().rss for p in [root,*root.children(recursive=True)] if p.is_running())
    print(json.dumps([n,s.child.pid,round(time.monotonic()-start,2),round(rss/2**30,2),list(map(len,facts)),fields],ensure_ascii=False),flush=True)
finally:s.close()
