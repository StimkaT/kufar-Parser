const fs=require('node:fs'),assert=require('node:assert/strict')
const {JSDOM}=require('./backups/panels-v1/ui-test/node_modules/jsdom')
const dom=new JSDOM(fs.readFileSync('index.html','utf8'),{runScripts:'outside-only',url:'http://localhost/'})
const w=dom.window,d=w.document
const data=JSON.parse(require('node:child_process').execFileSync('.venv/Scripts/python.exe',['-B','-c',
 'import app,json; print(json.dumps([json.loads(app.CATEGORY_JSON),app.REGION_DATA,[app.FilterRequest.model_validate(q).model_dump() for q in app.load_config()["queries"]]]))'],{encoding:'utf8',maxBuffer:20000000}))
w.CATEGORY_TREE=data[0];w.REGION_DATA=data[1]
w.KUFAR_FIELDS=JSON.parse(fs.readFileSync('kufar_fields.json','utf8'))
w.KUFAR_CODES=JSON.parse(fs.readFileSync('category_codes.json','utf8'))
w.ResizeObserver=class{observe(){}}
w.IntersectionObserver=class{observe(){}}
w.matchMedia=()=>({matches:false,addEventListener(){}})
w.sidebarUI={syncActions(){},render(){}}
w.marketUI={isMarket:p=>p.startsWith('mkt_')}
w.eval(fs.readFileSync('app.js','utf8').split('startFeed();setInterval')[0]+
  `field('section').replaceChildren(...CATEGORY_TREE.map(c=>new Option(c.name,c.name)));initRegionOptions()
   window.restore=q=>{filters=[q];profile=q.profile;fillForm(q)}
   window.save=filterPayload`)
const save=()=>JSON.parse(JSON.stringify(w.save()))
const el=id=>d.getElementById('f-'+id)
let tests=0
for(const q of data[2]){
 w.restore(q)
 const saved=save()
 if(q.category_params&&Object.keys(q.category_params).length){
   for(const [k,v] of Object.entries(q.category_params)){
     const spec=w.KUFAR_FIELDS[q.category]?.[k]
     if(spec&&v.replace(/^v\.or:/,'').split(',').every(code=>spec[1][code])){
       assert(w.kufarParameterText(q,k,v).startsWith(spec[0]))
     }
   }
 }
 for(const k of ['name','spec','resale','query_text','text_words','exclude_words','min_price_byn','max_price_byn','only_free','only_private','only_non_private','interval_seconds','category_params','category','categories','limits','purchase']){
   const actual=saved[k]??null, expected=q[k]??null
   if(k==='purchase'&&actual)assert.ok(!('criteria' in actual))
   assert.equal(w.document.getElementById('buy-fields'),null)
   assert.deepEqual(actual,expected,q.profile+' '+k)
 }
 if(q.profile==='mkt_personal_resale_1_5'){
   assert.equal(el('min').value,'400');assert.equal(el('max').value,'2000')
   assert.equal(saved.period.minutes,86400)
   assert.equal(el('subcategory').selectedOptions.length,2)
   el('min').value='';el('max').value='1234'
   const updated=save()
   assert.equal(updated.min_price_byn,null);assert.equal(updated.max_price_byn,1234)
   w.restore(updated);assert.equal(el('max').value,'1234')
 }
 tests++
}
const base={...(data[2][0]||{}),profile:'test',name:'Проверка',categories:{},section:'Ремонт и стройка',subcategory:'Строительный инструмент',category:'14010',category_params:{rtl:'10'}}
w.restore(base)
const rows=()=>[...d.querySelectorAll('.category-row')]
const parent=i=>rows()[i].querySelector('select')
const child=i=>rows()[i].querySelector('.filter-choice')
const choose=(i,value)=>{parent(i).value=value;parent(i).dispatchEvent(new w.Event('change',{bubbles:true}))}
const pick=(i,name)=>{
 child(i).click()
 const option=[...d.querySelectorAll('#filter-list [role=option]')].find(o=>o.textContent===name)
 assert(option,name)
 option.click()
 d.querySelector('.filter-popup input').dispatchEvent(new w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}))
}
w.HTMLElement.prototype.scrollIntoView=()=>{}
assert(!d.querySelector('#category-name,#category-pairs,#category-manual'))
assert.equal(el('category').type,'hidden')
assert.equal(w.kufarParameterText(base,'rtl','10'),'Тип инструмента — Измерительный инструмент')
w.restore({...base,section:'',subcategory:''})
assert.equal(parent(0).value,base.section)
assert.equal(child(0).textContent,'Измерительный инструмент')
assert.equal(save().category,'14010')
assert.deepEqual(save().category_params,{rtl:'10'})
w.restore({...base,category:'999999',category_params:{custom_key:'x:1'}})
assert.equal(save().category,'999999')
assert.deepEqual(save().category_params,{custom_key:'x:1'})
w.restore({...base,section:'',subcategory:'',category:'',category_params:{}})
assert(child(0).disabled)
assert.equal(child(0).title,'Сначала выберите категорию')
assert.equal(w.getComputedStyle(child(0)).opacity,'0.5')
choose(0,base.section)
pick(0,'Дрели')
pick(0,'Перфораторы')
rows()[0].querySelector('.row-action').click()
assert(child(1).disabled)
choose(1,'Сад и огород')
pick(1,'Триммеры')
const multi=save()
assert.deepEqual(multi.categories,{'Ремонт и стройка':['Дрели','Перфораторы'],'Сад и огород':['Триммеры']})
w.restore(multi)
assert.equal(rows().length,2)
assert.deepEqual(save().categories,multi.categories)
choose(1,'Авто и запчасти')
assert.equal(child(1).textContent,'Все подкатегории')
assert.deepEqual(save().categories[base.section],multi.categories[base.section])
rows()[1].querySelector('.row-action').click()
assert.equal(rows().length,1)
choose(0,'')
assert(child(0).disabled)
assert.deepEqual(save().categories,{})
let covered=0
for(const [section,items] of Object.entries(w.KUFAR_CODES)){
 for(const [subcategory,category] of Object.entries(items)){
  const fields=w.KUFAR_FIELDS[category]
  const k=Object.keys(fields)[0], v=Object.keys(fields[k][1])[0]
  w.restore({...base,section,subcategory,category,category_params:{[k]:v}})
  assert.equal(save().category,category)
  assert.equal(parent(0).value,section)
  assert.deepEqual(save().category_params,{[k]:v})
  covered++
 }
}
assert(!d.getElementById('purchase-zones').textContent.includes('Подходит любой выбранный регион'))
console.log('Filter forms OK',tests,'categories',covered)
setImmediate(()=>dom.window.close())
