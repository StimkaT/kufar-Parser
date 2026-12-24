"""Bounded recovery for malformed local passports."""
import json,re

def strict_object(raw,*,allow_empty=False):
    def unique(pairs):
        obj={}
        seen=set()
        for k,v in pairs:
            key=k.strip().casefold()
            if (key in seen or not re.fullmatch(r'[а-яёa-z0-9 _()/-]{1,48}',key)
                    or not isinstance(v,str) or (not allow_empty and not v.strip()) or len(v)>200):
                raise ValueError('passport field')
            seen.add(key)
            obj[k]=v
        return obj
    try:
        result=json.loads(raw,object_pairs_hook=unique)
        return isinstance(result,dict) and len(result)<=20
    except (ValueError,TypeError):
        return False

def groups(rows, limit, isolated=()):
    """Bound padded input per call and isolate long or previously timed-out rows."""
    batch=[]
    longest=0
    for i,row in enumerate(rows):
        size=len(row['title'][:140])+len(row['text'][:limit])
        single=size>600 or i in isolated
        if batch and (single or len(batch)>=3 or max(longest,size)*(len(batch)+1)>1200):
            yield batch
            batch=[]
            longest=0
        if single:
            yield [i]
        else:
            batch.append(i)
            longest=max(longest,size)
    if batch:
        yield batch


def shortened(row):
    text=row['text']
    short=text[:600].rsplit(' ',1)[0] if len(text)>600 else text[:300]
    return dict(row,text=short if short!=text else text[:len(text)//2])


def recover(session,adapter,rows,guard,limit=1500):
    first=session.predict(adapter,rows,limit,guard=guard)
    bad=[i for i,v in enumerate(first) if not strict_object(v)]
    out=list(first)
    if bad:
        if not guard():raise MemoryError('LoRA interrupted')
        shorter=[shortened(rows[i]) for i in bad]
        retry=session.predict(adapter,shorter,600,guard=guard)
        for i,v in zip(bad,retry):
            out[i]=v if strict_object(v) else None
    return first,out
