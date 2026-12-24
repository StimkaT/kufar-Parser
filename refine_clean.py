"""Second pass over the frozen Clean pool. Source databases are read-only."""
import json
import itertools
import tempfile
from collections import Counter
from pathlib import Path
import qwen_clean as q
import passport_rules as pr
import training_data as td
import prepare_qwen as prepare

ROOT=td.AI/'qwen5000-clean'


def build():
    with td.ro(td.CENTER) as db,td.ro(td.RADAR) as radar:
        old=q.samples(db,q.OLD)
        v=q.Validator(old.values(),q.samples(db,q.NEW).values())
        reserve,_,controls=prepare.export(db,radar)
    with (ROOT/'pool.jsonl').open(encoding='utf8') as stream:
        original=[json.loads(line) for line in stream]
    reserved={str(u) for u,_,_ in controls}
    titles={td.norm(t) for _,t,_ in controls if t}
    prefixes={td.norm(d)[:80] for _,_,d in controls if d}
    ids={str(r['uid']) for r in original}
    data=[]
    audit=[]
    changes=[]
    excluded=Counter()
    numeric=Counter()
    used=set()
    seen=set()
    def accept(row,prior):
        uid=str(row['uid'])
        t,d=row['title'],row['description']
        key=(td.norm(t),td.norm(d))
        prefix=key[1][:80]
        a=row['answer']
        if not prior and max(Counter(td.norm(val) for val in a.values()).values(),default=0)>=3:
            return
        candidate=prior and not a.get('модель') and pr.CANDIDATE.search(t)
        item,why,fix=v.clean(row)
        if uid in reserved or key[0] in titles or (prefix and prefix in prefixes):
            why='control'
        if uid in used or key in seen or (prefix and prefix in seen):
            why='duplicate'
        b=item['answer'] if item and not why else {}
        if candidate:
            reason='excluded_'+why if why else 'manual' if row['source']=='manual' else pr.suggest(t,b,v.words)[1]
            if b.get('модель'):
                reason='restored'
            elif reason=='restored':
                reason='invalid'
            audit.append(dict(uid=uid,title=t,decision=reason,model=b.get('модель')))
        if why:
            if prior:
                excluded[why]+=1
                changes.append(dict(uid=uid,excluded=why))
            return
        if not prior and (len(b)<3 or not (b.get('бренд') or b.get('модель'))):
            return
        if not prior and len(b)==3 and (not d or not v.brands(t) or pr.CANDIDATE.search(t)):
            return
        for k,value in a.items():
            issue=pr.numeric_issue(k,value,t+' '+d)
            if issue:
                numeric[k+'/'+issue]+=1
        if a!=b or not prior:
            changes.append(dict(uid=uid,original=prior,edits=fix,
                diff={k:[a.get(k),b.get(k)] for k in sorted(a.keys()|b.keys()) if a.get(k)!=b.get(k)}))
        used.add(uid)
        seen.add(key)
        if prefix:
            seen.add(prefix)
        data.append(item)
    for row in original:
        accept(row,True)
    ranked=sorted(reserve,key=lambda r:(-len(r['answer']),not r['description'],r['uid']))
    for row in itertools.chain((r for r in ranked if r['answer'].get('бренд')),ranked):
        if len(data)>=5000:
            break
        if str(row['uid']) not in ids:
            accept(row,False)
    if len(used)!=5000 or len(audit)!=459:
        raise ValueError((len(used),len(audit)))
    for r in data:
        a=r['answer']
        assert a.get('класс') and a.get('тип')
        assert not any(pr.numeric_issue(k,x,r['title']+' '+r['description']) or
                       q.invalid(k,x,r['title'],a) or td.field_error(k,x) for k,x in a.items())
        if a.get('модель') and r['uid'] in ids and 'model_restored' in next((i['edits'] for i in changes if i['uid']==r['uid'] and 'edits' in i),[]):
            assert a['модель'] in r['title']
    def stats(rows):
        return dict(q.stats(rows,v),models=sum('модель' in r['answer'] for r in rows),
                    brands=sum('бренд' in r['answer'] for r in rows))
    report=dict(before=stats(original),after=stats(data),excluded=excluded,
                added=len(used-ids),decisions=Counter(i['decision'] for i in audit),
                numeric=numeric,controls=len(reserved),training_started=False,
                recovered_brands=sum('brand_restored' in i.get('edits',[]) and i.get('original',False) for i in changes))
    print(json.dumps(report,ensure_ascii=False))
    dest=td.AI/'qwen5000-clean-v2'
    if dest.exists():
        raise FileExistsError(dest)
    stage=Path(tempfile.mkdtemp(prefix='clean-v2-',dir=td.AI))
    for name,rows in [('pool',data),('model_audit',audit),('changes',changes)]:
        with (stage/(name+'.jsonl')).open('x',encoding='utf8') as f:
            for r in rows:
                print(json.dumps(r,ensure_ascii=False),file=f)
    (stage/'manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    stage.rename(dest)


if __name__=='__main__':
    build()
