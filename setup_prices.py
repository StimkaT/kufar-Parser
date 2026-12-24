from setup_models import root,download
import httpx,subprocess
j=httpx.get('https://pypi.org/pypi/catboost/1.2.10/json',timeout=50).json()
f=next(x for x in j['urls'] if 'cp312-cp312-win_amd64' in x['filename'])
dest=root/f['filename']
download(f['url'],dest,f['size'],f['digests']['sha256'])
subprocess.run([root/'tools/bin/uv.exe','pip','install','--python',root/'env/Scripts/python.exe',dest,'psutil','httpx','scikit-learn','threadpoolctl'],check=True)
