const {JSDOM}=require('./backups/panels-v1/ui-test/node_modules/jsdom')
const fs=require('node:fs'),assert=require('node:assert/strict')
const dom=new JSDOM(fs.readFileSync('index.html','utf8'),{runScripts:'outside-only',url:'http://localhost/'})
const w=dom.window,d=w.document,$=s=>d.querySelector(s)
w.HTMLDialogElement.prototype.showModal=function(){this.open=true}
w.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new w.Event('close'))}
w.eval($('#k-loading').textContent)
w.eval(fs.readFileSync('training.js','utf8'))
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms))
async function main(){
 const host=$('#grid')
 const fast=w.kBusy.start(host,'Быстро')
 assert($('.k-line'))
 fast.finish()
 assert(!$('.k-wait')&&!$('.k-line'))
 const one=w.kBusy.start(host,'Старое')
 const next=w.kBusy.start(host,'Лента',{cards:true,delay:0})
 one.finish()
 await wait(10)
 assert.equal($('.k-notice span').textContent,'Лента…')
 assert($('.k-cards')&&host.hasAttribute('aria-busy'))
 let n=0
 next.fail('Ошибка',()=>n++)
 next.finish()
 $('.k-notice button').click()
 assert.equal(n,1)
 assert(!$('.k-wait')&&!host.hasAttribute('aria-busy'))
 const dlg=$('#archive-dialog')
 dlg.showModal()
 const job=w.kBusy.start(dlg,'Настройки',{mask:true,lock:$('#archive-form'),delay:0})
 await wait(15)
 assert($('#archive-dialog .k-wait.mask')&&$('#archive-form').inert)
 dlg.close()
 assert(!$('#archive-form').inert&&!$('.k-wait'))
 job.finish()
 let saved=[],release
 w.fetch=async (url,opt)=>{
  if(url==='/api/training/label?uid=17')return {ok:true,json:async()=>({answer:{тип:'Дрель'}})}
  assert.equal(url,'/api/training')
  saved.push(JSON.parse(opt.body))
  await new Promise(resolve=>release=resolve)
  return {ok:true,json:async()=>({ok:true})}
 }
 await w.editRadarJSON({id:17,title:'Товар <b>1</b>'})
 const input=$('#json-fields'),save=$('#dataset-json [type=submit]')
 assert.equal(JSON.parse(input.value).тип,'Дрель')
 assert(!$('#dataset-json p b'))
 for(const invalid of ['{','[]','{}','{"тип":false}','{"тип":"a","тип":"b"}','{"диск":"@somebody"}']){
  input.value=invalid
  save.click()
  assert($('#dataset-json .bad'))
 }
 assert.equal(saved.length,0)
 input.value=JSON.stringify({тип:'Колесо',размер:'',вылет:46},null,2)
 $('#dataset-json [data-check]').click()
 assert.match($('#dataset-json .bad').textContent,/Строка 3.*размер/)
 assert.match(input.value.slice(input.selectionStart,input.selectionEnd),/размер/)
 input.value='{"тип":"Дрель","бренд":"Bosch","диаметр":16}'
 $('#dataset-json [data-format]').click()
 assert.equal(JSON.parse(input.value).диаметр,'16')
 assert.equal(saved.length,0)
 save.click();save.click()
 assert(save.disabled&&save.classList.contains('k-saving'))
 assert.deepEqual(saved,[{op:'label',uid:'17',answer:{тип:'Дрель',бренд:'Bosch',диаметр:'16'},expected:{тип:'Дрель'}}])
 release();await wait(5)
 assert(!save.disabled&&!$('.k-saving'))
 assert.match($('#dataset-json [role=status]').textContent,/Сохранено/)
 $('#dataset-json [data-cancel]').click()
 assert(!$('#dataset-json'))
 console.log('Loaders and Radar JSON OK')
}
main().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>w.close())
