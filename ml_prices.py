from ml_match import compare
import math, statistics
def fit(rows,profiles,ids,learn,sales):
    import numpy as np
    # Hold out the target and its entire fold when estimating premiums.
    if not learn or len(ids)<80:return {},{}
    from catboost import CatBoostRegressor
    from sklearn.feature_extraction import DictVectorizer
    examples=[]
    for uid in ids:
        x=profiles[uid]
        examples.append({**{str(k)+'='+v:1 for k,v in x['all'].items()},
                         **{'word='+w:1 for w in x['words']}})
    matrix=DictVectorizer(dtype=np.float32).fit_transform(examples)
    if matrix.shape[1]<2:return {},{}
    y=np.log([rows[i]['price'] for i in ids])
    predictions=np.zeros(len(y))
    groups=np.arange(len(y))%3
    np.random.default_rng(42).shuffle(groups)
    base=np.zeros(len(y))
    for group in range(3):
        train=groups!=group
        test=~train
        if np.ptp(y[train])<.001:return {},{}
        model=CatBoostRegressor(iterations=65,depth=5,learning_rate=.13,loss_function='MAE',
            thread_count=2,verbose=False,allow_writing_files=False,random_seed=42)
        model.fit(matrix[train],y[train])
        predictions[test]=model.predict(matrix[test],thread_count=2)
        base[test]=np.median(y[train])
    error=float(np.median(abs(np.exp(predictions-y)-1)))
    baseline=float(np.median(abs(np.exp(base-y)-1)))
    usable=error<min(.5,baseline*.93)
    stats=dict(n=len(ids),error=round(error*100,1),base=round(baseline*100,1),used=bool(usable))
    realized=[abs(math.exp(predictions[i])/sales[uid]-1) for i,uid in enumerate(ids) if uid in sales]
    if realized:stats.update(sales=len(realized),realError=round(100*statistics.median(realized),1))
    return (dict(zip(ids,np.exp(predictions).tolist())) if usable else {}),stats

def rank(rows,profiles,ids,vectors,votes,learn,sales):
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer
    ids=sorted(ids)
    pred,stats=fit(rows,profiles,ids,learn,sales)
    matrix=TfidfVectorizer(analyzer='char_wb',ngram_range=(2,4),dtype=np.float32).fit_transform(
        [profiles[k]['name'] or '?' for k in ids])
    lookup={uid:i for i,uid in enumerate(ids)}
    embeddings=None
    if vectors:
        embeddings=np.zeros((len(ids),len(next(iter(vectors.values())))),np.float32)
        for i,k in enumerate(ids):
            if k in vectors:embeddings[i]=vectors[k]
    results={}
    for start in range(0,len(ids),96):
        sim=(matrix[start:start+96]@matrix.T).toarray()
        semantic=embeddings[start:start+96]@embeddings.T if embeddings is not None else None
        for offset,line in enumerate(sim):
            i=start+offset
            uid=ids[i]
            p=profiles[uid]
            best=set(np.argpartition(-line,min(35,len(ids)-1))[:36])
            if semantic is not None and uid in vectors:
                v=semantic[offset]
                best.update(np.argpartition(-v,min(9,len(ids)-1))[:10])
            labels=votes.get(uid,{})
            best.update(lookup[o] for o in labels if o in lookup)
            found=[]
            rejected=0
            for j in best-{i}:
                other=ids[j]
                q=profiles[other]
                cosine=float(semantic[offset,j]) if uid in vectors and other in vectors else None
                score,diff=compare(p,q,float(line[j]),cosine)
                if labels.get(other)=='yes':score=100
                if labels.get(other)=='no':score=0
                if score<40:
                    rejected+=1
                    continue
                ratio=1
                if pred and diff and score>=60:
                    ratio=round(max(.75,min(1.25,math.sqrt(pred[uid]/max(1,pred[other])))),3)
                found.append([other,score,ratio,diff[:4]])
            found.sort(key=lambda t:(-t[1],t[0]))
            results[uid]=dict(facts=p['facts'],links=found[:30],excluded=rejected,
                adjusted=bool(pred),semantic=uid in vectors)
    return results,stats
