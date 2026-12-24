"""Run in the existing Kufar 2.0 environment to provision another Windows PC."""
from pathlib import Path
import subprocess,sys,os
root=Path(__file__).resolve().parent
os.chdir(root)
ai=root/'.ai'
ai.mkdir(exist_ok=True)
def run(*args):
    subprocess.run(args,check=True)
uv=ai/'tools/bin/uv.exe'
if not uv.exists():run('py','-m','pip','install','--target',ai/'tools','uv')
os.environ['UV_PYTHON_INSTALL_DIR']=str(ai/'python')
exe=ai/'env/Scripts/python.exe'
if not exe.exists():run(uv,'venv','--python','3.12',ai/'env')
run(uv,'pip','install','--python',exe,'catboost==1.2.10','httpx','psutil','scikit-learn','threadpoolctl')
if not (ai/'cpu/ollama.exe').exists():run(sys.executable,'setup_cpu.py')
run('powershell.exe','-NoProfile','-Command',"if((Get-AuthenticodeSignature .ai/cpu/ollama.exe).Status -ne 'Valid'){throw 'Invalid Ollama signature'}")
models=['qwen3-embedding:0.6b','qwen3:1.7b']
if '--eco' not in sys.argv:models.append('qwen3:4b')
run(sys.executable,'setup_models.py',*models)
print('OK')
