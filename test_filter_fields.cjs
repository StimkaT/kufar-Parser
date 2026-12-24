const fs=require('node:fs'),assert=require('node:assert/strict')
const {JSDOM}=require('./backups/panels-v1/ui-test/node_modules/jsdom')
const dom=new JSDOM(fs.readFileSync('index.html','utf8'),{runScripts:'outside-only',url:'http://localhost/'})
const w=dom.window,d=w.document
const data=JSON.parse(require('node:child_process').execFileSync('.venv/Scripts/python.exe',['-B','-c',
 'import app,json; print(json.dumps([json.loads(app.CATEGORY_JSON),app.REGION_DATA,[app.FilterRequest.model_validate(q).model_dump() for q in app.load_config()["queries"]]]))'],{encoding:'utf8',maxBuffer:20000000}))
w.CATEGORY_TREE=data[0];w.REGION_DATA=data[1]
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
console.log('Filter forms OK',tests)
setImmediate(()=>dom.window.close())
