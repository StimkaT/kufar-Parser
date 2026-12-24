const {JSDOM}=require('./backups/panels-v1/ui-test/node_modules/jsdom')
const fs=require('fs'), assert=require('assert/strict')
const dom=new JSDOM(fs.readFileSync('index.html','utf8'),{runScripts:'outside-only'})
const w=dom.window
const src=fs.readFileSync('radar.js','utf8')
w.eval('const $=s=>document.querySelector(s);'+src.slice(src.indexOf('function mlStatus('),src.indexOf('const mlPanel='))+';window.display=mlStatus')
const runtime={at:Date.now()/1000,device:'GPU',gpu:{gpu:84,total:6144,free:1500},
 cpu:20,ram:18,total:32,worker:3.6,switches:2,elapsed:3600,counts:{15:75,60:320},reason:'Запрос Ollama'}
runtime.reservations=[{pid:113,model:'qwen3-vl',seconds:42}]
const data={settings:{gpu:true},queue:{reserve:3,remaining:640},status:{runtime},evaluation:{}}
w.display(data,true)
const state=w.document.querySelector('#ml-state')
assert(state.textContent.includes('qwen3-vl (PID 113) · 42 с'))
runtime.reservations=[]
for(const x of ['GPU 84%', 'LoRA GPU','300 / 320','≈ 2 ч','4644 / 6144','переключений 2','Запрос Ollama'])assert(state.textContent.includes(x),x)
runtime.timings={CPU:{seconds:30,rows:4,counts:{15:1,60:3},saved:3},GPU:{seconds:90,rows:10,counts:{15:6,60:9},saved:9}}
runtime.device='CPU'
runtime.counts[60]=0
w.display(data)
assert(state.textContent.includes('LoRA CPU'))
for(const x of ['75%','GPU · сохранено 9','24 / 9 лотов/ч','4 / 3 лотов/ч'])assert(state.textContent.includes(x),x)
assert(!state.textContent.includes('PID 113'))
assert(!state.textContent.includes('≈ 2 ч'))
runtime.at-=200
w.display(data)
assert(!state.textContent.includes('VRAM'))
data.settings={loraDevice:'gpu',loraThreads:2,gpu:true}
w.display(data,true)
const mode=w.document.querySelector('#ml-loraDevice'), threads=w.document.querySelector('#ml-loraThreads')
assert(threads.disabled && threads.value==='2')
mode.value='cpu';mode.dispatchEvent(new w.Event('change'))
w.display(data)
assert(!threads.disabled && mode.value==='cpu')
assert.deepEqual([...threads.options].map(x=>Number(x.value)),[1,2,4,6,8])
w.close()
console.log('Device UI OK')
