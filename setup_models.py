"""Download verified local Qwen models into the private Ollama store."""
from pathlib import Path
import hashlib, httpx, json, concurrent.futures, time, sys
root=Path(__file__).resolve().parent/'.ai'
chunk=8*1024**2

def download(url,path,size,digest):
    def valid(p):
        return p.exists() and p.stat().st_size==size and hashlib.file_digest(p.open('rb'),'sha256').hexdigest()==digest
    if valid(path): return
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.partial')
    tmp.mkdir(exist_ok=True)
    def part(i):
        start=i*chunk
        end=min(start+chunk,size)-1
        file=tmp/str(i)
        if file.exists() and file.stat().st_size==end-start+1:return
        for retry in range(6):
            try:
                h={'Range':f'bytes={start}-{end}'} if size>chunk else {}
                res=httpx.get(url,headers=h,timeout=80,follow_redirects=True)
                if len(res.content)!=end-start+1:raise ValueError(res.status_code)
                file.write_bytes(res.content)
                return
            except Exception:
                time.sleep(2**retry)
        raise RuntimeError(f'part {i} failed')
    indices=range((size+chunk-1)//chunk)
    with concurrent.futures.ThreadPoolExecutor(6) as pool:list(pool.map(part,indices))
    result=tmp/'merged'
    with result.open('wb') as out:
        for i in indices:out.write((tmp/str(i)).read_bytes())
    if not valid(result):raise ValueError('checksum')
    result.replace(path)
    for i in indices:(tmp/str(i)).unlink()
    tmp.rmdir()

def model(name):
    repo,tag=name.split(':')
    u='https://registry.ollama.ai/v2/library/'+repo+'/'
    r=httpx.get(u+'manifests/'+tag,timeout=30)
    r.raise_for_status()
    m=r.json()
    for layer in m['layers']+[m['config']]:
        d=layer['digest']
        assert d.startswith('sha256:') and len(d)==71 and int(d[7:],16)
        download(u+'blobs/'+d,root/'models/blobs'/d.replace(':','-'),layer['size'],d[7:])
    dest=root/'models/manifests/registry.ollama.ai/library'/repo/tag
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_bytes(r.content)
    print(name,'OK',flush=True)

if __name__=='__main__':
    for name in sys.argv[1:] or ['qwen3-embedding:0.6b','qwen3:1.7b','qwen3:4b']:
        model(name)
