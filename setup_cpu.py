import concurrent.futures,httpx,zipfile,io,time
from setup_models import root
start=1772815984
size=1808745969
url='https://github.com/ollama/ollama/releases/download/v0.40.25/ollama-windows-amd64.zip'
step=1048576
def fetch(off):
    for i in range(5):
        end=min(off+step,size)-1
        try:
            r=httpx.get(url,headers={'Range':f'bytes={off}-{end}'},follow_redirects=True,timeout=60)
            if r.status_code==206 and len(r.content)==end-off+1:return r.content
        except httpx.HTTPError:pass
        time.sleep(2)
    raise RuntimeError(off)
class Window(io.BytesIO):
    def seek(self,offset,whence=0):
        return super().seek(offset-start if whence==0 else offset,whence)+start
    def tell(self):return super().tell()+start
with concurrent.futures.ThreadPoolExecutor(8) as pool:
    buf=Window(b''.join(pool.map(fetch,range(start,size,step))))
with zipfile.ZipFile(buf) as z:
    for entry in z.infolist():
        if entry.header_offset>=start and (entry.filename=='ollama.exe' or entry.filename.startswith('lib/ollama/')):
            z.extract(entry,root/'cpu')
print('OK')
