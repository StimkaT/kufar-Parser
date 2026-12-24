const {JSDOM}=require('./backups/panels-v1/ui-test/node_modules/jsdom')
const fs=require('node:fs'),assert=require('node:assert/strict')
const dom=new JSDOM('<html><head></head><body><details id="ocr-settings"><summary>OCR</summary><div></div></details><button data-ocr="72">OCR</button></body></html>',{runScripts:'outside-only'})
const w=dom.window,d=w.document
w.HTMLDialogElement.prototype.showModal=function(){this.open=true}
w.HTMLDialogElement.prototype.close=function(){this.open=false;this.onclose()}
let saved
w.fetch=async (url,opt)=>({ok:true,json:async()=>{
 if(url==='/api/ocr')return {settings:{cpu:85,depth:0,free:3072,qwen:true,auto:true}}
 if(opt?.method==='PUT')saved=JSON.parse(opt.body)
 return {status:'OK',pages:[{hash:'abc',kind:'Системный экран',lines:[{score:.95,box:[.1,.2,.3,.1],text:'RTX 3070 <img onerror=alert()>'}],traits:[{key:'Видеокарта',line:0,value:'RTX 3070'}]},{hash:'bcd',lines:[]}],accepted:saved?.value?{Видеокарта:saved}:{}}
}})
w.eval(fs.readFileSync('photo-ocr.js','utf8'))
const click=async s=>{d.querySelector(s).click();await new Promise(r=>setTimeout(r,15))}
;(async()=>{
 await click('#ocr-settings summary')
 assert.equal(d.querySelectorAll('[data-opt]').length,5)
 await click('[data-ocr]')
 assert.equal(d.querySelectorAll('img').length,1)
 assert.equal(d.querySelector('mark').style.left,'10%')
 await click('[data-index="1"]')
 assert.ok(d.querySelector('img').src.endsWith('bcd'))
 await click('[data-index="0"]')
 d.querySelector('.pair input').value='RTX 3070 Ti'
 await click('[data-accept]')
 assert.equal(saved.value,'RTX 3070 Ti')
 await click('[data-undo]')
 assert.equal(saved.value,'')
 await click('[data-close]')
 assert.equal(d.querySelector('dialog').open,false)
 dom.window.close()
 console.log('OCR UI OK')
})().catch(e=>{console.error(e);process.exitCode=1})