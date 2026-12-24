const {JSDOM}=require('./backups/panels-v1/ui-test/node_modules/jsdom')
const fs=require('node:fs'),assert=require('node:assert/strict')
;(async()=>{
 const dom=await JSDOM.fromFile('index.html',{url:'http://localhost/',runScripts:'outside-only'})
 const w=dom.window,d=w.document,$=s=>d.querySelector(s)
 w.HTMLDialogElement.prototype.showModal=function(){this.open=true}
 const js=fs.readFileSync('radar.js','utf8')
 const doc={url:'https://makita.in/product/lh1201fl/',facts:{мощность:'1650 Вт'},kind:'manufacturer',detail:'1650W'}
 const job={brand:'makita',model:'lh1201fl',count:3,category:'Электроинструмент',reason:'Сверьте индекс',docs:[doc],state:'review'}
 const settings={enabled:false,start:0,end:24,interval:60,threads:1,manufacturer:true,manuals:true,dealer:true,independent:true,ai:'',gpu:false,sources:[]}
 const data={items:[],unknown:[],fields:{'Электроинструмент':['мощность']},auto:{settings,history:[{...job,state:'added'}],jobs:[job,{...job,state:'conflict'}]}}
 data.auto.brands=[{key:'makita',name:'Makita',aliases:['Макита'],enabled:true,site:'https://makita.in/',manual:'',feed:'',categories:[],count:1,hits:3,unknown:2}]
 let saved
 w.api=async(url,x)=>{
  if(url==='/api/factory-auto'){
   if(x.op==='settings')data.auto.settings=x.settings
   if(x.op==='brand')saved=x
   return {}
  }
  if(!x)return data
  data.items=[{...x,id:1}]
  return data.items[0]
 }
 w.load=async()=>{}
 w.eval('const $=s=>document.querySelector(s),esc=s=>String(s);'+js.slice(js.indexOf('function factoryUI()'),js.indexOf('function passport(r)')))
 await $('#factory-open').onclick()
 const click=async label=>{
  const button=[...d.querySelectorAll('#factory button')].find(x=>x.textContent===label)
  assert.ok(button,label)
  await button.onclick()
  assert.equal($('#factory-error').textContent,'')
 }
 assert.equal(d.querySelectorAll('#factory-nav button').length,7)
 await click('Производители')
 const brand=$('#factory-auto details')
 assert.match(brand.textContent,/Makita/)
 brand.open=true;brand.ontoggle()
 await click('Сохранить производителя')
 assert.deepEqual([...saved.aliases],['Макита'])
 assert.equal(saved.enabled,true)
 await click('Все модели')
 await click('Настройки')
 await click('Запустить')
 assert.equal(data.auto.settings.enabled,true)
 await click('Остановить')
 assert.equal(data.auto.settings.enabled,false)
 await click('История пополнения')
 assert.match($('#factory-auto').textContent,/Добавлено/)
 await click('Противоречия')
 await click('Проверить и добавить')
 assert.equal($('#factory-form').elements['мощность'].value,'')
 await click('Назад')
 await click('На проверке')
 await click('Проверить и добавить')
 assert.equal($('#factory-form').elements['мощность'].value,'1650 Вт')
 await $('#factory-form').onsubmit({preventDefault(){}})
 assert.equal(data.items[0].model,'LH1201FL')
 assert.equal($('#factory-error').textContent,'')
 dom.window.close()
 console.log('Auto catalog UI OK')
})().catch(e=>{console.error(e);process.exitCode=1})
