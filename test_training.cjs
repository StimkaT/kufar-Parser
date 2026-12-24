const {JSDOM}=require('./backups/panels-v1/ui-test/node_modules/jsdom')
const fs=require('node:fs'),assert=require('node:assert/strict')
const dom=new JSDOM(fs.readFileSync('index.html','utf8'),{runScripts:'outside-only',url:'http://localhost'})
const w=dom.window,d=w.document,$=s=>d.querySelector(s)
 w.eval($('#k-loading').textContent)
 w.eval($('#k-lot-url').textContent)
const hub=$('#ai-hub')
hub.showModal=()=>hub.open=true
hub.close=()=>{hub.open=false;hub.onclose()}
let sent=[]
const data={counts:{ready:100,pending:1},controls:20,total:101,categories:{test:{total:101}},manual:10,
 runtime:{config:{mode:'auto',memory:6,enabled:true},models:[],python:true,base:true},
 settings:{target:100,threads:4,rate:.0001},runs:[],errors:[],history:[{name:'pilot100-lora',available:true,size:100,seconds:160,scores:[18,32,2],loss:[1.8,.6]}],events:[]}
w.HTMLDialogElement.prototype.showModal=function(){this.open=true}
w.HTMLDialogElement.prototype.close=function(){this.open=false;this.onclose?.()}
let params
w.fetch=async (url,options)=>{
 if(options.body)sent.push(JSON.parse(options.body))
 params=new URL(url,w.location.href).searchParams
 const row={uid:'3',title:'<img src=x>',body:'текст',status:'pending',answer:{},parsed:{},profiles:['test']}
 if(url.includes('/accuracy'))return {ok:true,json:async()=>({total:0,count:0,model:{},overall:{n:0},sales:{n:0},trades:[],trend:[],groups:{category:[],brand:[],group:[],version:[]},worst:[]})}
 if(url.includes('/buy/'))return {ok:true,json:async()=>({quote:{price:85,cap:120,title:'Пила',sale:110,cost:15},decision:{}})}
 return {ok:true,json:async()=>url.includes('items')?{total:101,rows:[row,{...row,uid:'4'}]}:data}
}
w.eval(fs.readFileSync('training.js','utf8'))
const click=async selector=>{$(selector).click();await new Promise(r=>setTimeout(r,5))}
;(async()=>{
 await click('#ai-training')
 assert(hub.open)
 for(let i=0;i<9;i++){
  await click('[data-tab="'+i+'"]')
  assert.equal($('#ai-info').textContent,'')
  assert($('#ai-content').textContent.length>50)
 }
 w.confirm=()=>false
 await click('[data-tab="2"]')
 await click('[data-do="start"]')
 await click('[data-tab="4"]')
 const adapter=$('#ai-model select[name=adapter]')
 const memory=$('#ai-model input[name=memory]')
 assert.equal(memory.value,'6')
 adapter.value='pilot100-lora'
 adapter.dispatchEvent(new w.Event('input',{bubbles:true}))
 assert.equal(memory.value,'12')
 assert.equal(memory.min,'10')
 await click('#ai-model button')
 assert.equal(sent.length,0)
 w.confirm=()=>true
 await click('[data-tab="3"]')
 w.confirm=()=>false
 assert(!$('#ai-items img'))
 const area=$('#ai-items textarea')
 area.value=JSON.stringify({тип:'Диски',шины:'205/55 R16',вылет:null},null,2)
 area.dispatchEvent(new w.Event('input',{bubbles:true}))
 await click('[data-check-json]')
 assert.match($('[data-json-note]').textContent,/Строка 4.*вылет/)
 assert.match(area.value.slice(area.selectionStart,area.selectionEnd),/вылет/)
 area.value='{"тип":"товар","вылет":46,"мощность":"1200 - 2400 Вт"}'
 await click('[data-format-json]')
 assert.equal(JSON.parse(area.value).вылет,'46')
 assert.equal(sent.length,0)
 $('#ai-items textarea').dispatchEvent(new w.Event('input',{bubbles:true}))
  await click('#ai-items form[data-row] button:not([type])')
 assert.equal(sent[0].answer.тип,'товар')
 assert.equal(d.querySelectorAll('#ai-items .pager').length,2)
 const lot=$('[data-lot="3"]'),url=lot.querySelector('summary .k-lot-url a')
 assert.equal(url.href,'https://www.kufar.by/item/3')
 assert.equal(url.textContent,url.href)
 assert.equal(url.target,'_blank')
 let copied=''
 Object.defineProperty(w.navigator,'clipboard',{value:{writeText:async text=>{copied=text}}})
 lot.open=false
 const copy=lot.querySelector('summary .k-lot-url button')
 copy.click();await new Promise(resolve=>setTimeout(resolve,0))
 assert.equal(copied,url.href)
 assert.equal(copy.textContent,'✓ Скопировано')
 assert(!lot.open)
 lot.open=true
 copy.click();await new Promise(resolve=>setTimeout(resolve,0))
 assert(lot.open)
 $('[name=size]').value=17
 await click('[data-size] button')
 assert.equal(params.get('limit'),'17')
 $('[name=jump]').value=3
 await click('[data-jump] button')
 assert.equal(params.get('offset'),'34')
 const input=$('.trait [aria-label="бренд"]')
 input.value='Bosch'
 input.dispatchEvent(new w.Event('input',{bubbles:true}))
 await click('[name=advance]')
 assert.equal(sent[1].answer.бренд,'Bosch')
 assert.equal(params.get('anchor'),'4')
 assert($('[data-lot="4"]').open)
 await click('[data-buy]')
 const buy=$('.buy-dialog [name=buy]')
 buy.value=65
 buy.dispatchEvent(new w.Event('input',{bubbles:true}))
 assert.match($('.buy-dialog output').textContent,/55 BYN.*84.6%.*30 BYN/)
 await click('.buy-dialog [type=submit]')
 assert.equal(sent[2].buy,65)
 await click('[data-tab="8"]')
 assert($('[data-do="personal-train"]').disabled)
 await click('[data-tab="3"]')
 assert.equal($('[name=size]').value,'17')
 assert($('[data-lot="4"]').open)
 $('[name=size]').value=501
 assert(!$('[name=size]').checkValidity())
 await click('[data-do="close"]')
 assert(!hub.open)
 console.log('Training UI OK')
})().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>w.close())
