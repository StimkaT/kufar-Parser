from pathlib import Path
import json,sqlite3
from model_catalog import Directory, SEEDS
from passport_numbers import complete
from category_passport import supplement

def check(path):
    saved=dict(sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True).execute("select uid,facts from results where n<45"))
    db=sqlite3.connect('file:.ai/training.sqlite3?mode=ro',uri=True)
    directory=Directory(SEEDS)
    totals=[0]*4
    extra=gold=n=lost=0
    for uid,title,text,answer in db.execute("select uid,title,description,answer from samples where split='test' and run='run-fa81acda059e'"):
        expected={k:v.lower() for k,v in json.loads(answer).items()}
        gold+=len(expected)
        row=dict(title=title[:140],text=(text or '')[:1500])
        facts=json.loads(saved[str(uid)])
        def score(data):
            return {k for k,v in data.items() if expected.get(k)==v.lower()}
        totals[0]+=len(score(facts))
        if facts:complete(row,facts)
        totals[1]+=len(score(facts))
        if facts:supplement(row,facts)
        totals[2]+=len(score(facts))
        out=directory.apply(row,facts,{})
        totals[3]+=len(score(out['facts']))
        lost+=len(score(facts)-score(out['facts']))
        additions=sum(s=='catalog' for s in out['sources'].values())
        extra+=additions
        n+=int(bool(additions))
    print(path.name,len(saved),gold,totals,'new fields',extra,'in',n,'lost',lost)
if __name__=='__main__':
    check(Path('backups/priority11/test/gpu.sqlite'))
