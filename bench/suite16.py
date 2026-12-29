import subprocess,sys,pathlib,time,os
assert pathlib.Path.cwd().name=='bench'
for name,cmd in [('server',[sys.executable,'-m','unittest','discover'])]+[(p.name,['node',str(p)]) for p in sorted(pathlib.Path().glob('test_*.cjs'))]:
 with open('safe16/'+name+'.log','wb') as f:
  t=time.monotonic()
  env=dict(os.environ,CHECK_OCR='1')
  if name!='server':env['PYTHONPATH']=str(pathlib.Path('../../../.venv/Lib/site-packages').resolve())
  print(name,subprocess.run(cmd,stdout=f,stderr=f,env=env).returncode,round(time.monotonic()-t,2),flush=True)
