"""Train a small low-rank residual projection on reviewed embedding pairs."""
def adapt(vectors,pairs):
    import numpy as np
    pairs=[(a,b,float(v=='yes')) for a,items in pairs.items() for b,v in items.items()
           if a in vectors and b in vectors]
    if len(pairs)<20 or len(set(v for _,_,v in pairs))<2:return vectors,0
    diff=np.array([vectors[a]-vectors[b] for a,b,v in pairs],dtype=np.float32)
    y=np.array([v for a,b,v in pairs])
    rng=np.random.default_rng(42)
    a=rng.normal(0,.01,(diff.shape[1],8)).astype('float32')
    b=np.zeros((8,diff.shape[1]),np.float32)
    for _ in range(80):
        sample=rng.choice(len(y),size=min(128,len(y)),replace=False)
        x=diff[sample]
        z=x@a
        pred=x+z@b
        prob=1/(1+np.exp(np.clip(6*((pred**2).sum(axis=1)-.55),-25,25)))
        grad=((y[sample]-prob)[:,None]*pred*12/len(sample)).astype('float32')
        a-=.09*(x.T@(grad@b.T)+.005*a)
        b-=.09*(z.T@grad+.005*b)
    keys=list(vectors)
    data=np.array([vectors[k] for k in keys])
    data+=(data@a)@b
    data/=np.maximum(np.linalg.norm(data,axis=1,keepdims=True),1e-8)
    return dict(zip(keys,data)),len(pairs)
