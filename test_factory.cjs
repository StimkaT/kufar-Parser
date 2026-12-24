const {JSDOM}=require('./backups/panels-v1/ui-test/node_modules/jsdom')
const fs=require('node:fs'),assert=require('node:assert/strict')
;(async()=>{
 const dom=await JSDOM.fromFile('index.html',{url:'http://localhost/',runScripts:'outside-only'})
 const w=dom.window,d=w.document,$=s=>d.querySelector(s)
 w.HTMLDialogElement.prototype.showModal=function(){this.open=true}
 const js=fs.readFileSync('radar.js','utf8')
 const data={items:[],unknown:[{brand:'Makita',model:'HR2470',count:6}],fields:{'Перфоратор':['мощность']}}
 w.api=async(url,x)=>{
  assert.equal(url,'/api/factory-models')
  if(!x)return data
  data.items=[{...x,id:1}]
  data.unknown=[]
  return data.items[0]
 }
 w.load=async()=>{}
 w.eval('const $=s=>document.querySelector(s),esc=s=>String(s);'+js.slice(js.indexOf('function factoryUI()'),js.indexOf('function passport(r)')))
 await $('#factory-open').onclick()
 $('#factory-mode').value='unknown'
 $('#factory-mode').onchange()
 $('#factory-list button').click()
 const f=$('#factory-form')
 f.elements.category.value='Перфоратор'
 f.elements.category.onchange()
 f.elements.url.value='https://example.org/doc'
 f.elements['мощность'].value='780 Вт'
 await f.onsubmit({preventDefault(){}})
 assert.equal($('#factory-error').textContent,'')
 assert.equal(data.items[0].facts['мощность'],'780 Вт')
 $('#factory-query').value='hr 2470'
 $('#factory-query').oninput()
 $('#factory-list button').click()
 assert.equal(f.elements['мощность'].value,'780 Вт')
 assert.match(w.passportFields({facts:{масса:'2 кг'},sources:{масса:'catalog'},url:'https://example.org',warnings:['Проверка']}),/Справочник.*Проверка.*Документ производителя/)
 dom.window.close()
 console.log('Factory UI OK')
})().catch(e=>{console.error(e);process.exitCode=1})
