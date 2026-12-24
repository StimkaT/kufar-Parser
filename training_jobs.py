"""Offline jobs use the dedicated torch environment."""
import json, os, sys, time
_on_gpu=sys.argv[1:2]==['serve'] and sys.argv[3:5]==['int8','cuda']
if _on_gpu:
    from gpu_runtime import CUDA, expand
    sys.path.insert(0,str(CUDA))
os.environ['HF_HUB_OFFLINE']='1'
os.environ['HF_HUB_DISABLE_TELEMETRY']='1'
import train_passport as tp
import training_data as td

from functools import lru_cache

def streamed_base(base):
    """Load local safetensors individually so mapped BF16 pages can be released."""
    import torch
    from accelerate import init_empty_weights
    from accelerate.utils import set_module_tensor_to_device
    from safetensors import safe_open
    from transformers import AutoConfig, AutoModelForCausalLM
    config=AutoConfig.from_pretrained(base,local_files_only=True)
    with init_empty_weights():
        model=AutoModelForCausalLM.from_config(config,dtype=torch.float32)
    expected=model.state_dict()
    seen=set()
    for path in sorted(base.glob('model*.safetensors')):
        with safe_open(str(path),framework='pt',device='cpu') as src:
            keys=src.keys()
        for key in keys:
            if key not in expected or key in seen:
                raise ValueError('unexpected model tensor')
            with safe_open(str(path),framework='pt',device='cpu') as src:
                value=src.get_tensor(key).to(dtype=torch.float32,copy=True)
            if value.shape!=expected[key].shape:
                raise ValueError('invalid model shape')
            set_module_tensor_to_device(model,key,'cpu',value=value)
            del value
            seen.add(key)
    if seen!=set(expected):
        raise ValueError('missing model weights')
    model.tie_weights()
    if (base/'generation_config.json').is_file():
        from transformers import GenerationConfig
        model.generation_config=GenerationConfig.from_pretrained(base,local_files_only=True)
    return model.eval()

def group_timeout(elapsed,tokens):
    # A busy CPU may need longer than 75s for a detailed valid passport.
    return elapsed>=120 or (elapsed>=75 and tokens>=96)


def serve(request):
    import torch, psutil
    from transformers import StoppingCriteria, StoppingCriteriaList
    started=time.monotonic()
    rows=request['rows']
    chars=request['chars']
    threads=request.get('threads',8)
    if type(threads) is not int or threads not in (1,2,4,6,8):raise ValueError('threads')
    if torch.get_num_threads()!=threads:
        torch.set_num_threads(threads)
    # A limit change must not reload the weights or duplicate them in memory.
    tok,model=load_adapter(sys.argv[2],None)
    ready=time.monotonic()
    prompts=[tok.apply_chat_template([dict(role='user',content=tp.prompt(r,chars))],
             tokenize=False,add_generation_prompt=True,enable_thinking=False) for r in rows]
    inputs=tok(prompts,padding=True,return_tensors='pt')
    if _on_gpu:inputs=inputs.to('cuda')
    width=inputs.input_ids.shape[1]
    stopped=set()
    deadline=started+request.get('seconds',150)
    grouped_cpu=not _on_gpu and len(rows)>1
    eos=getattr(model.generation_config,'eos_token_id',None) or tok.eos_token_id
    ends=set(eos if isinstance(eos,list) else [eos])
    ends.add(tok.eos_token_id)
    class Stop(StoppingCriteria):
        def __call__(self,input_ids,scores,**kwargs):
            now=time.monotonic()
            expired=now>=deadline or (grouped_cpu and group_timeout(now-ready,input_ids.shape[1]-width))
            for i,seq in enumerate(input_ids[:,width:].tolist()):
                if i not in stopped and ends.isdisjoint(seq) and (
                    expired or looping(seq)):
                    stopped.add(i)
            return torch.tensor([i in stopped for i in range(len(rows))],device=input_ids.device)
    with torch.inference_mode():
        output=model.generate(**inputs,max_new_tokens=160,do_sample=False,use_cache=True,
            pad_token_id=tok.pad_token_id,stopping_criteria=StoppingCriteriaList([Stop()]))
    texts=tok.batch_decode(output[:,width:],skip_special_tokens=True)
    for i in stopped:
        texts[i]=''
    info=psutil.Process().memory_info()
    return dict(outputs=texts,stats=dict(threads=torch.get_num_threads(),load=round(ready-started,2),
        precision=getattr(model,'kufar_precision','fp32'),
        peak_gib=round(getattr(info,'peak_wset',info.rss)/2**30,3),
        generation=round(time.monotonic()-ready,2),width=width,tokens=output.shape[1]-width,
        stopped=sorted(stopped),rss=round(psutil.Process().memory_info().rss/2**30,2)))

def looping(seq):
    return any(len(seq)>=max(24,4*k) and seq[-4*k:]==seq[-k:]*4 for k in range(1,17))

@lru_cache(maxsize=1)
def load_adapter(name,threads):
    import torch, psutil
    from transformers import AutoModelForCausalLM,AutoTokenizer
    import lora_int8
    packed = sys.argv[1:4]==['serve',name,'int8'] and name==lora_int8.ADAPTER
    if psutil.virtual_memory().available<(7 if packed else 10)*2**30:
        raise MemoryError()
    if threads is not None:torch.set_num_threads(threads)
    base=td.AI/'qwen17-pilot'
    tok=AutoTokenizer.from_pretrained(base,local_files_only=True)
    tok.padding_side='left'
    if packed:
        # Windows schedules the below-normal parent mostly on efficiency cores.
        # Keep the UI/worker priorities untouched, use normal for this child only.
        if os.name == 'nt':
            try:
                psutil.Process().nice(psutil.NORMAL_PRIORITY_CLASS)
            except psutil.Error:
                pass
        model=lora_int8.load(base,td.adapter_path(name))
        return tok,expand(model) if _on_gpu else model
    from peft import PeftModel
    core=(streamed_base(base) if sys.argv[1:2]==['serve'] else
          AutoModelForCausalLM.from_pretrained(base,local_files_only=True,use_safetensors=True,dtype=torch.float32))
    model=PeftModel.from_pretrained(core,td.adapter_path(name),
        local_files_only=True).eval()
    return tok,model

def infer(name,rows,threads=4,chars=600):
    import torch
    tok,model=load_adapter(name,threads)
    for i in range(0,len(rows),5):
        prompts=[tok.apply_chat_template([dict(role='user',content=tp.prompt(r,chars))],
            tokenize=False,add_generation_prompt=True,enable_thinking=False) for r in rows[i:i+5]]
        inputs=tok(prompts,padding=True,return_tensors='pt')
        with torch.inference_mode():
            output=model.generate(**inputs,max_new_tokens=160,do_sample=False,
                use_cache=True,pad_token_id=tok.pad_token_id)
        yield from tok.batch_decode(output[:,inputs.input_ids.shape[1]:],skip_special_tokens=True)

def compare(name,tests,threads):
    ok=pairs=exact=gold=0
    rows=[dict(title=t,text=b) for _,t,b,a in tests]
    for (_,t,b,a),s in zip(tests,infer(name,rows,threads)):
        expected={k:v.lower() for k,v in json.loads(a).items()}
        gold+=len(expected)
        try:
            obj=json.loads(s)
        except ValueError:
            continue
        if not isinstance(obj,dict):
            continue
        ok+=1
        values={k:str(v).lower() for k,v in obj.items()}
        pairs+=sum(v==expected.get(k) for k,v in values.items())
        exact+=values==expected
    return dict(scores=[ok,pairs,exact],gold=gold,control=len(tests))

def run(name):
    start=time.time()
    metrics=dict(pid=os.getpid())
    def update(state,final=False):
        metrics['seconds']=round(time.time()-start)
        with td.center() as db:
            db.execute('UPDATE runs SET state=?,metrics=? WHERE id=?',(state,json.dumps(metrics),name))
            if final:
                td.log(db,name+' · '+state)
    try:
        with td.center() as db:
            params=json.loads(db.execute('SELECT params FROM runs WHERE id=?',(name,)).fetchone()[0])
            rows=list(db.execute("SELECT title,description,answer FROM samples WHERE run=? AND split='pool' ORDER BY rowid",(name,)))
            tests=list(db.execute("SELECT uid,title,description,answer FROM samples WHERE run=? AND split='test' ORDER BY rowid",(name,)))
        tp.BASE=str(td.AI/'qwen17-pilot')
        tp.TARGET=td.adapter_path(name)
        samples=[(tp.prompt(dict(title=t,text=b)),a) for t,b,a in rows]
        def progress(step):
            metrics['step']=step
            update('Обучение')
        update('Обучение')
        baseline,score=tp.train(samples,threads=params['threads'],rate=params['rate'],progress=progress)
        metrics['loss']=[round(baseline,4),round(score,4)]
        if not td.available(name):
            update('Нет улучшения',True)
            return
        update('Проверка')
        metrics.update(compare(name,tests,params['threads']))
        update('Готово',True)
    except Exception as exc:
        update('Ошибка · '+type(exc).__name__,True)
        raise

if __name__=='__main__':
    if sys.argv[1]=='serve':
        from contextlib import redirect_stdout
        for line in sys.stdin.buffer:
            request=json.loads(line)
            with redirect_stdout(sys.stderr):
                try:
                    if 'seconds' in request:
                        result=serve(request)
                    else:
                        # A worker started before the upgrade expects a plain list.
                        result=list(infer(sys.argv[2],request['rows'],threads=8,chars=request['chars']))
                except (ValueError,TypeError) as exc:
                    if 'seconds' not in request or load_adapter.cache_info().currsize==0:
                        raise
                    result=dict(outputs=['']*len(request['rows']),stats=dict(error=type(exc).__name__))
                except Exception as exc:
                    result=dict(fatal=type(exc).__name__)
            print(json.dumps(result),flush=True)
    elif sys.argv[1]=='batch':
        rows=json.load(sys.stdin.buffer)
        print(json.dumps(list(infer(sys.argv[2],rows))))
    else:
        run(sys.argv[1])
