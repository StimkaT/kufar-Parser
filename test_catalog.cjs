const {JSDOM}=require('./backups/panels-v1/ui-test/node_modules/jsdom')
const assert=require('node:assert')
;(async()=>{
 const dom=await JSDOM.fromFile('index.html',{url:'http://localhost/',runScripts:'outside-only'})
 const w=dom.window,d=w.document,$=s=>d.querySelector(s)
 w.eval($('#k-loading').textContent)
 w.eval($('#k-lot-url').textContent)
 const filters=['a','b','mkt_personal_a','mkt_personal_b'].map(profile=>({profile,name:profile}))
 const layout={folders:[{name:'Folder',ids:['a','b']},{name:'',ids:[]}],collapsed:false,revision:''}
 const data={cards:['a','b'].map((k,i)=>({id:String(i+1),title:'Lot'+k,price:11,photos:i?['/api/a']:['/api/a','/api/b','/api/c'],estimate:{},peers:[],sources:['mkt_personal_'+k]})),options:{profit:30},blocked:{},receipts:{},sellers:{},records:{1:{title:'Lota',stage:'Торг'},2:{title:'Lotb',stage:'Торг'}},history:2,historyIds:['1','2']}
 data.cards[1].liked=true
 Object.assign(data.cards[0],{productClass:'generic',autoClass:'generic'})
 data.localAI={settings:{enabled:true},status:{model:'run-test'}}
 Object.assign(data.cards[1],{identity:'full',productClass:'pro',autoClass:'pro'})
 data.cards[1].ai={facts:{ОЗУ:'16 ГБ'},votes:{},excluded:2,adjusted:true,semantic:true,llm:true}
 data.cards[1].peers=[['1','Lota',45,1,null,85,40,['ОЗУ']]]
 data.cards[1].market={current:{median:50,low:40,high:55},curve:[[7,55],[0,50]],changes:{7:-9.1},shift:-9.1,forecast:45.45,risk:'Высокий',season:null}
 const errors=[]
 w.alert=message=>{console.error(message);errors.push(message)}
 w.addEventListener('error',e=>errors.push(e.message))
 Object.assign(w,{refresh(){},toastTimer:0,matchMedia:()=>({matches:false,addEventListener(){}}),toast:m=>{if(!/Переоценка завершена|Сохранено|отменена|Аналитика очищена/.test(m))errors.push(m)},filters,profile:'',foundByProfile:new Map(),attrEsc:String,esc:String,marketUI:{isMarket:x=>x.startsWith('mkt_'),show(){}},fetch:async(url,opt)=>({ok:true,json:async()=>url==='/api/sidebar'?layout:url==='/api/filters'?filters:data}),select:id=>w.profile=id})
 w.HTMLElement.prototype.hidePopover=()=>{}
 w.HTMLDialogElement.prototype.showModal=function(){this.open=true}
 w.HTMLDialogElement.prototype.close=function(){this.open=false;this.dispatchEvent(new w.Event('close'))}
 let clock=0,decision=null,target=null
 w.HTMLElement.prototype.showPopover=function(){}
 w.busy=false
 Object.defineProperty(w.performance,'now',{value:()=>clock})
 const fetch=w.fetch
 let repriceCalls=0,finishReprice
 w.fetch=async (url,opt)=>{
  if(url==='/api/radar/1/reprice'){
   assert.equal(opt.method,'POST')
   repriceCalls++
   await new Promise(resolve=>{finishReprice=resolve})
   data.cards[0].valuation='Оценено по магазинам'
   return {ok:true,json:async()=>({status:'ok'})}
  }
  if(url==='/api/radar/1/class'){
   const k=JSON.parse(opt.body).key
   data.cards[0].manualClass=k||null
   data.cards[0].productClass=k||'generic'
   return {ok:true,json:async()=>({ok:true})}
  }
  if(url==='/api/rating-policy'){
   data.ratingPolicy=opt?.body?JSON.parse(opt.body):w.ratingDefaults
   return {ok:true,json:async()=>data.ratingPolicy}
  }
  if(url==='/api/trade-policy'){
   data.options.trade={fanipol:30,uruchye:30,ipWeight:55,fanLat:53.7465,fanLon:27.3263,uruLat:53.9458,uruLon:27.6897,localBoost:10,private:true,ip:false,minsk:true,...data.options.trade,...JSON.parse(opt?.body||'{}')}
   return {ok:true,json:async()=>data.options.trade}
  }
  if(!url.includes('analytics-reset'))return fetch(url,opt)
  if(url.endsWith('prepare-filter'))target=JSON.parse(opt.body).profile
  if(url.endsWith('prepare'))target=null
  if(url.endsWith('stage'))assert.strictEqual(JSON.parse(opt.body).profile,target)
  if(url.endsWith('finish'))decision=JSON.parse(opt.body).commit
  return {ok:true,json:async()=>({operation:'test',count:2,committed:decision})}
 }
 const fs=require('node:fs')
 // Run the actual popup on the four form fields with grouped test options.
 const app=fs.readFileSync('app.js','utf8')
 const regions=JSON.parse(fs.readFileSync('regions.json','utf8'))
 const zones={regions:{7:[]},circles:{'5:144':30,uruchye:30}}
 w.REGION_DATA=regions
 w.CATEGORY_TREE=[]
 w.changed=()=>{}
 w.renderCategoryOptions=()=>{}
 w.eval(app.slice(app.indexOf('const field = id'),app.indexOf('const phraseGroups'))+
   ';window.zoneTest={initRegionOptions,restoreChoices,choicePayload}')
 const z=w.zoneTest
 for(const id of ['region','area','section','subcategory'])$('#f-'+id).multiple=true
 z.initRegionOptions()
 z.restoreChoices({purchase:zones})
 assert.equal($('#f-region').selectedOptions[0].text,'Минск')
 assert.equal($('#purchase-list select').selectedOptions[0].text,'Фаниполь')
 assert.deepEqual(z.choicePayload().purchase,zones)
 $('#purchase-list input').value='14'
 assert.equal(z.choicePayload().purchase.circles['5:144'],14)
 $('#purchase-add').click()
 assert.equal($('#purchase-list').children.length,3)
 $('#purchase-list button').click()
 const savedZones=z.choicePayload().purchase
 assert.equal(Object.keys(savedZones.circles).length,2)
 assert.equal(savedZones.circles.uruchye,30)
 z.restoreChoices({purchase:savedZones})
 assert.deepEqual(z.choicePayload().purchase,savedZones)
 z.restoreChoices({profile:'test'})
 assert($('#purchase-zones').hidden)
 const spoken=[]
 w.speechSynthesis={getVoices:()=>[],speak:m=>spoken.push(m),cancel:()=>spoken.push('stop')}
 w.SpeechSynthesisUtterance=class{constructor(text){this.text=text}}
 $('#speech-toggle').dataset.after='0'
 w.eval(app.slice(app.indexOf('function initSpeechAlerts()'),app.indexOf('async function refresh(more')))
 w.speechAlerts.inheritRadar(true)
 assert.equal($('#speech-toggle').getAttribute('aria-pressed'),'true')
 w.speechAlerts.receive([{id:1,profile:'mkt_a',name:'Телефоны',count:3}])
 w.speechAlerts.speak('Радар')
 assert.equal(spoken.length,1)
 assert(spoken[0].text.includes('Телефоны'))
 spoken[0].onend()
 assert.equal(spoken[1].text,'Радар')
 $('#speech-toggle').click()
 w.speechAlerts.speak('Недоступно')
 assert.equal(spoken.pop(),'stop')
 assert.equal(w.localStorage.getItem('kufar.speech.enabled'),'0')
 w.HTMLElement.prototype.scrollIntoView=function(){}
 w.eval(app.slice(app.indexOf('function initFilterChoices()'),app.indexOf('initFilterChoices();')+'initFilterChoices();'.length))
 for(const select of d.querySelectorAll('#f-region,#f-area')){
  select.disabled=false
  select.innerHTML='<optgroup label="A"><option>Аист</option><option selected>Бобр</option></optgroup><optgroup label="B"><option>Кот</option><option selected>Слон</option></optgroup>'
  select.dispatchEvent(new w.Event('change'))
  const open=()=>select.previousElementSibling.click()
  open()
  const input=$('.filter-popup input[type=search]')
  const rows=()=>[...d.querySelectorAll('#filter-list [role=option]')]
  const check=(names,n)=>{
   assert.deepEqual(rows().map(el=>el.textContent),names)
   const mixed=n>0&&n<names.length
   assert.equal(d.querySelectorAll('#filter-list hr').length,Number(mixed))
   if(mixed)assert.equal($('#filter-list hr').previousElementSibling,rows()[n-1])
   rows().forEach((el,i)=>assert.equal(el.firstChild.checked,i<n))
  }
  check(['Бобр','Слон','Аист','Кот'],2)
  rows()[3].click()
  check(['Бобр','Кот','Слон','Аист'],3)
  input.dispatchEvent(new w.KeyboardEvent('keydown',{key:'Enter',bubbles:true}))
  check(['Бобр','Слон','Аист','Кот'],2)
  const search=value=>{input.value=value;input.dispatchEvent(new w.Event('input'))}
  search('о')
  check(['Бобр','Слон','Кот'],2)
  $('.filter-bulk button').click()
  check(['Бобр','Кот','Слон'],3)
  search('нет такого')
  check([],0)
  search('')
  $('.filter-bulk button:last-child').click()
  check(['Аист','Бобр','Кот','Слон'],0)
  $('.filter-bulk button').click()
  check(['Аист','Бобр','Кот','Слон'],4)
  open()
 }
 assert.equal(d.querySelectorAll('select[multiple]').length,4)
 assert(!$('#f-buy-cat')&&!$('#buy-fields'))
 w.eval(fs.readFileSync('analytics.js','utf8')+'\nwindow.marketUI=marketUI')
 w.stopping=null
 w.withFilter=task=>task()
 w.select=id=>{w.profile=id;w.renderTabs()}
 w.eval(fs.readFileSync('sidebar.js','utf8')+'\nwindow.sidebarUI=sidebarUI')
 await w.sidebarUI.load()
 w.renderTabs=w.sidebarUI.render
 w.renderTabs()
 // Progress must be painted before restoring scroll.
 {
  const proto=w.HTMLElement.prototype, offsets=new WeakMap(), original=w.profile
  const timers={mkt_personal_a:{phase:'checking',elapsed:2,rows:100,pages:1}}
  w.sidebarUI.status(Object.keys(timers),null,timers)
  w.sidebarUI.setAiProgress({mkt_personal_a:{done:75,processed:92,unpriced:17,left:8,refreshing:6,total:100,recent:12}})
  Object.defineProperty(proto,'scrollTop',{configurable:true,
   get(){return offsets.get(this)??0},
   set(value){
    const empty=this.id==='market-list'&&!this.querySelector('.ai-progress')?.textContent
    offsets.set(this,empty?0:value)
   }})
  try {
   $('#market-list').scrollTop=320
   $('#catalog').scrollTop=90
   for(const id of ['mkt_personal_a','mkt_personal_b']){
    $('#market-list .filter-link[data-id="'+id+'"]').click()
    assert.equal($('#market-list').scrollTop,320)
    assert.equal($('#catalog').scrollTop,90)
    w.sidebarUI.status(Object.keys(timers),null,timers)
    assert.equal($('#market-list').scrollTop,320)
    const bar=$('#market-list .filter-link[data-id="'+id+'"] .ai-progress')
    assert.deepEqual(Array.from(bar.querySelectorAll('span'),s=>s.textContent),id.endsWith('_a')?
     ['Обработано ИИ 92/100 · 92%','Успешно оценено 75/100 · 75%','Осталось обработать — 8']:
     ['Обработано ИИ 0/0 · 0%','Успешно оценено 0/0 · 0%','Осталось обработать — 0'])
    assert.equal(bar.querySelectorAll('i').length,2)
    assert.equal(bar.style.getPropertyValue('--processed'),id.endsWith('_a')?'92%':'0%')
    assert.equal(bar.style.getPropertyValue('--evaluated'),id.endsWith('_a')?'75%':'0%')
    if(id.endsWith('_a')){
     const hint=w.sidebarUI.filterHint(bar.closest('.filter-link'))
     assert.match(hint,/Для покупки — 88\nСняты менее 72 ч назад — 12\nВсего — 100\nОбработано — 92\nУспешно оценено ИИ — 75[\s\S]*Осталось обработать — 8\nФоновое обновление цен — 6/)
    }
   }
  } finally {
   delete proto.scrollTop
   w.profile=original
   w.sidebarUI.status([])
   w.renderTabs()
  }
 }
 w.localStorage.radarAlerts=JSON.stringify([{id:'2',msg:'Похожее фото · Lotb',time:123}])
 w.eval(fs.readFileSync('radar.js','utf8').replace('function assess(r){','window.testRanked=ranked; window.testSavedSort=savedSort; window.ratingDefaults=ratingDefaults; window.testAssess=assess; window.refreshRadarForTest=()=>{recalc();renderList()}; window.quotes=quotes; function assess(r){'))
 const tick=()=>new Promise(r=>setTimeout(r,25))
 await tick()
 
 const pick=id=>click('.filter-link[data-id="'+id+'"]')
 const click=s=>{assert($(s),s);$(s).click()}
 assert($('#rail #load-open + #global-settings'))
 w.eval(fs.readFileSync('traffic.js','utf8'))
 click('#load-open')
 assert($('#load-panel').open)
 click('#load-close')
 assert(!$('#load-panel').open)
 assert(!$('.tab-row :is(#speech-toggle,#archive-settings,#load-open)'))
 assert(!$('#radar [data-action="load"]'))
 click('#global-settings')
 assert($('#archive-dialog[open] #speech-toggle'))
 $('#rating-settings').open=true
 await tick()
 assert.equal($('#rating-settings [name=cap3]').value,'40')
 $('#rating-settings [name=sellerLoss1]').value='6'
 $('#rating-settings form').dispatchEvent(new w.Event('submit',{cancelable:true}))
 await tick()
 assert.equal(data.ratingPolicy.sellerLoss[1],6)
 assert(!$('#geography')&&!$('#geo-policy'))
 assert($('#archive-dialog #import-filter')&&$('#archive-dialog #erase-open'))
 assert($('#archive-form [data-help-switch]'))
 click('#archive-close')
 assert(!$('#archive-dialog').open)
 assert($('#radar').hidden)
 pick('a')
 assert(!$('#to-radar')&&$('#market-report').hidden)
 pick('mkt_personal_a');await tick()
 assert(d.body.classList.contains('inline-feed')&&!$('#market-report').hidden)
 function checkToolbar(){
  assert(!$('#radar main > .bar')&&!$('#radar [data-action="allRadar"]'))
  assert(!$('#radar [data-id="В истории цен"]'))
  assert.equal(d.querySelectorAll('#radar [data-action="reload"]').length,1)
  assert($('#radar .toolbar [data-id="Компактно"] + [data-action="reload"]'))
 }
 checkToolbar()
 const failedSelector='#radar .counter[data-id="Не удалось оценить"]'
 Object.assign(data.cards[0],{aiEligible:true,valuation:'Невозможно оценить',status:'removed'})
 click('#radar .toolbar [data-action="reload"]');await tick()
 assert.equal($(failedSelector+' strong').textContent,'1')
 $('#query2').value='Lota'
 $('#query2').dispatchEvent(new w.Event('input'))
 click(failedSelector)
 assert.equal($('#query2').value,'Lota')
 assert($('.valuation-reason'))
 click('#radar .toolbar [data-id="Таблица"]')
 const retry=$('#items .reprice')
 retry.click();retry.click()
 assert(retry.disabled)
 assert.equal(repriceCalls,1)
 finishReprice();await tick()
 assert.equal($(failedSelector+' strong').textContent,'0')
 assert(!$('#items .reprice'))
 delete data.cards[0].status
 click('#radar .toolbar [data-id="Карточки"]')
 click('#radar .pills [data-id="Все"]')
 $('#query2').value=''
 $('#query2').dispatchEvent(new w.Event('input'))
 click('#radar .toolbar [data-action="reload"]');await tick()
 assert($('#items .reprice'))
 delete data.cards[0].aiEligible
 delete data.cards[0].valuation
 click('#radar .toolbar [data-action="reload"]');await tick()
 checkToolbar()
 // Exercise combined data for the remaining scenarios without a public menu.
 function combinedScope(){
  const b=d.createElement('button')
  b.dataset.action='allRadar'
  $('#radar .toolbar').append(b)
  b.click()
  b.remove()
 }
 combinedScope();await tick()
 const example={id:'9999',title:'Дрель Makita HP1630, отличное состояние',identity:'full',retailQuery:'Makita HP1630',price:150}
 w.quotes.set(example.retailQuery,{price:400,offers:[],confidence:'средняя'})
 const priceCheck=w.testAssess(example)
 assert.equal(priceCheck.sale,300)
 const welder={id:'1100247089',title:'сварочный полуавтомат',text:'Полуавтомат на гарантии.состояние хорошее',price:600,identity:'full',retailQuery:'TOPMIG 226',autoQuote:{price:948,offers:[{price:864},{price:948}],confidence:'средняя'}}
 const check=w.testAssess(welder)
 assert.equal(check.sale,604.8)
 assert(Math.abs(check.gain-4.8)<1e-8)
 assert(Math.abs(check.roi-.8)<1e-8)
 for(const [text,sale] of [['новый в коробке',734.4],['как новый',691.2],['отличное',648],['хорошее',604.8],['изношенный',475.2],['требует ремонта',302.4]]){
  assert.equal(w.testAssess({...welder,text}).sale,sale,text)
 }
 assert.equal(priceCheck.gain,150)
 assert.equal(priceCheck.roi,100)
 assert.equal(w.testAssess({...example,estimate:{median:164,low:154}}).sale,154)
 assert.equal(w.testAssess({...example,text:'не работает'}).sale,140)
 assert.equal(w.testAssess({...example,text:'без аккумулятора'}).sale,260)
 assert.equal(w.testAssess({...example,pricing:{kind:'part'}}).sale,null)
 const damage=w.testAssess({...example,count:4,estimate:{median:300,low:300},pricing:{broken:true}})
 assert.equal(damage.repairReserve,90)
 assert.equal(damage.gain,60)
 assert(!damage.hot)
 assert.equal(w.testAssess({...example,count:4,estimate:{median:300,low:300},pricing:{ceiling:215}}).sale,215)
 const external='#items article[data-row="1"] [data-action=externalPrice]'
 assert($(external))
 assert.equal($(external).textContent,'Оценить по другим ресурсам')
 click(external)
 assert($('#offer-review [name=model]'))
 $('#offer-review button[type=button]').click()
 await tick()
 const savedFetch=w.fetch, savedToast=w.toast
 const requests=[]
 w.toast=()=>{}
 w.fetch=async (url,opt)=>{
  if(url!=='/api/retail')return savedFetch(url,opt)
  requests.push(JSON.parse(opt.body))
  return {ok:true,json:async()=>requests.length===1?{at:Date.now()/1000,offers:[]}:
   {at:Date.now()/1000,price:400,confidence:'средняя',offers:[{price:400,url:'https://shop.by/example',host:'shop.by'}]}}
 }
 const first=data.cards[0]
 first.count=2
 first.retailQuery='Bosch GSB16RE'
 await w.refreshRadarForTest()
 click(external)
 await tick()
 assert(requests.some(q=>q.query===first.retailQuery&&q.refresh===true))
 assert($('#items').textContent.includes('Нет цены точной модели'))
 click(external)
 await tick()
 assert($('#items a[href="https://shop.by/example"]'))
 assert($('#items').textContent.includes('220 BYN'))
 assert($('#items').textContent.includes('209 BYN'))
 w.quotes.delete(first.retailQuery)
 first.count=3
 await w.refreshRadarForTest()
 assert(!$(external))
 delete first.count
 delete first.retailQuery
 w.fetch=savedFetch
 w.toast=savedToast
 await w.refreshRadarForTest()
 click('#items article[data-row="1"] [data-action=offerReview]')
 click('#offer-review [name=decision][value="Невыгодно"]')
 click('#offer-review footer button')
 await tick()
 assert.equal(data.records['1'].offerReview.decision,'Невыгодно')
 assert.equal(data.records['1'].offerReview.snapshot.verdict,null)
 const chooseVote=value=>{
  const sort=$('#catalog-review')
  sort.value=value
  sort.dispatchEvent(new w.Event('change'))
 }
 chooseVote('rated')
 assert($('#items [data-row="1"]'))
 assert(!$('#items [data-row="2"]'))
 chooseVote('pending')
 assert(!$('#items [data-row="1"]'))
 assert($('#items [data-row="2"]'))
 chooseVote('')
 const cardUrl=$('#items article[data-row="1"] .k-lot-url a')
 assert.equal(cardUrl.href,'https://www.kufar.by/item/1')
 let copiedUrl
 Object.defineProperty(w.navigator,'clipboard',{value:{writeText:async text=>{copiedUrl=text}}})
 cardUrl.nextElementSibling.click()
 await tick()
 assert.equal(copiedUrl,cardUrl.href)
 assert(!$('#inspector').open)
 click('#items [data-action="open"][data-id="1"]')
 assert.equal($('#inspector .bar .k-lot-url a').href,cardUrl.href)
 const labels=[]
 w.editRadarJSON=r=>labels.push(r.id)
 click('#inspector [data-action="datasetJSON"]')
 assert.deepEqual(labels,['1'])
 assert($('#items [data-action="datasetJSON"][data-id="1"]'))
 $('#trade [name="delivery"]').value='33'
 for(const k of ['brand','']){
  const field=$('#inspector select[data-class-uid="1"]')
  field.value=k
  field.dispatchEvent(new w.Event('change',{bubbles:true}))
  await tick()
  assert.equal($('#trade [name="delivery"]').value,'33')
  assert.equal($('#inspector select[data-class-uid="1"]').value,k)
  assert($('#inspector .product-tag.'+(k||'generic')))
 }
 click('#inspector [data-action="close"]')
 assert(!$('#radar').hidden)
 const gallery='#items article[data-row="1"] .visual'
 const step=(direction,number)=>{
  click(gallery+' [data-action='+direction+']')
  assert.equal($(gallery+' .photo-count').textContent,number+' / 3')
  assert.equal($(gallery+' .photo img').getAttribute('src'),'/api/'+'abc'[number-1])
  assert(!$('#inspector').open)
 }
 assert(!$('#items article[data-row="2"] :is(.photo-step,.photo-count)'))
 assert.equal($(gallery+' .photo-count').textContent,'1 / 3')
 step('prev',3);step('next',1);step('next',2);step('prev',1)
 assert(!$('#market-report').textContent.includes('Причина снятия'))
 assert($('#market-tabs [data-market-tab="9"]').title.includes('Причина снятия'))
 assert($('#market-tabs [data-market-tab="8"]').title.includes('выгодные'))
 const sort=$('#sort2')
 assert.equal(d.querySelectorAll('#items .product-tag').length,2)
 sort.value='По классу'
 sort.dispatchEvent(new w.Event('change'))
 assert($('#items .product-tag.pro')===$('#items .product-tag'))
 click('#reverse-sort')
 assert($('#items .product-tag.generic')===$('#items .product-tag'))
 click('#reverse-sort')
 click('.class-picker summary')
 click('.class-picker input[value="generic"]')
 assert(!$('#items .product-tag.generic'))
 assert($('#items .product-tag.pro'))
 assert(!JSON.parse(w.localStorage.radarClasses).includes('generic'))
 click('.class-picker button')
 assert($('#items .product-tag.generic'))
 click('.class-picker summary')
 assert.equal(w.testAssess({id:'100',title:'Bosch GSR 18',identity:'full',price:100,estimate:{median:255,low:255,confidence:'низкая'}}).score,79)
 assert.equal(sort.options.length,8)
 const lo={score:0,posted:1,d:{km:'0'},price:2,gain:-3,roi:-5,localScore:-1,productClass:'generic'}
 const hi={score:70,posted:2,d:{km:'12'},price:4,gain:2,roi:7,localScore:1,productClass:'pro'}
 const absent={d:{km:''},productClass:'unknown',score:null}
 for(const option of sort.options){
  const key=option.textContent
  sort.value=key
  sort.dispatchEvent(new w.Event('change'))
  for(let i=0;i<2;i++){
   const asc=$('#reverse-sort').textContent==='↑'
   assert.equal(sort.selectedOptions[0].textContent,key)
   assert.deepEqual([...w.testSavedSort()],[key,asc])
   assert.deepEqual(w.testRanked([absent,lo,hi],key,asc),asc?[lo,hi,absent]:[hi,lo,absent])
   click('#reverse-sort')
   assert.notEqual($('#reverse-sort').textContent,asc?'↑':'↓')
  }
 }
 sort.value='По оценке'
 sort.dispatchEvent(new w.Event('change'))
 pick('a');await tick()
 assert($('#radar').hidden)
 pick('mkt_personal_a')
 assert(!$('#radar').hidden&&!$('#market-report').hidden)
 const inlineRequest=JSON.parse(w.sidebarUI.feedOptions().body)
 assert(inlineRequest.inline_stats)
 assert(!inlineRequest.market_ids)
 click('[data-market-tab="0"]')
 assert($('#radar').hidden&&!d.body.classList.contains('inline-feed'))
 assert(!JSON.parse(w.sidebarUI.feedOptions().body).inline_stats)
 const countStart=app.indexOf('const sidebarDeals =')
 w.eval(app.slice(countStart,app.indexOf('\n}',app.indexOf('function updateCounts(',countStart))+2)+';window.testCounts=updateCounts')
 const countFor=k=>$('#tabs [data-count-for="mkt_personal_'+k+'"]')
 w.showSidebarDeals(new Map([['mkt_personal_a',{hot:5,total:20}]]))
 assert.equal(countFor('a').textContent,'5/20')
 w.testCounts({mkt_personal_a:0})
 assert.equal(countFor('a').textContent,'5/20')
 w.renderTabs()
 assert.equal(countFor('a').textContent,'5/20')
 assert.equal(countFor('a').getAttribute('aria-label'),'Выгодных — 5\nДля покупки — 20')
 const counter=countFor('a')
 const filterLink=counter.closest('.filter-link')
 filterLink.getClientRects=()=>[filterLink.getBoundingClientRect()]
 const testId=filterLink.dataset.id
 w.sidebarUI.status([testId],null,{[testId]:{phase:'checking',elapsed:2,rows:100,pages:1}})
 filterLink.querySelector('.ai-progress').dispatchEvent(new w.MouseEvent('pointerover',{bubbles:true}))
 await new Promise(resolve=>setTimeout(resolve,450))
 assert.match($('#kufar-help').textContent,/Страниц — 1\nПроверено объявлений — 100/)
 w.sidebarUI.status([testId],null,{[testId]:{phase:'waiting',seconds:120}},{[testId]:{pages:2,rows:200,elapsed:12}})
 clock+=1000
 await new Promise(resolve=>setTimeout(resolve,1100))
 assert.match($('#kufar-help').textContent,/Длительность — 00:00:12\nДо обновления — 00:01:59/)
 clock-=1000
 w.sidebarUI.status([])
 assert.match(w.sidebarUI.filterHint(filterLink),/Поиск остановлен/)
 filterLink.dispatchEvent(new w.MouseEvent('pointerout',{bubbles:true}))
 counter.getClientRects=()=>[counter.getBoundingClientRect()]
 counter.dispatchEvent(new w.MouseEvent('pointerover',{bubbles:true}))
 await new Promise(resolve=>setTimeout(resolve,450))
 assert.equal($('#kufar-help').textContent,'Выгодных — 5\nДля покупки — 20')
 counter.dispatchEvent(new w.MouseEvent('pointerout',{bubbles:true}))
 assert(!$('#kufar-help')||$('#kufar-help').hidden)
 w.showSidebarDeals(new Map([['mkt_personal_a',{hot:0,total:20}]]))
 assert.equal(countFor('a').textContent,'0/20')
 assert.equal(countFor('b').textContent,'0/0')
 assert.equal(d.querySelectorAll('#market-tabs button').length,5)
 assert($('#market-tabs').textContent.includes('Сняты с продажи'))
 assert(!/Проданные|Не проданные/.test($('#market-tabs').textContent))
 w.marketUI.update({counts:[94,0,0,0,0,0,0],verified:3,live:2,withdrawn:1,cycle:3600})
 assert($('#market-metrics').textContent.includes('3 из 94'))
 assert.equal(d.querySelectorAll('#market-metrics div').length,1)
 assert($('#market-tabs [data-market-tab="9"]').textContent.includes('(1)'))
 assert.equal($('#market-tabs button[aria-pressed=true]').dataset.marketTab,'0')
 $('#grid').innerHTML='<article class="card" data-id="1" data-observed="1"><div class="price"></div></article>'
 w.paintMarketMetrics($('#grid .card'))
 assert($('#grid .market-valuation').textContent.includes('ROI'))
 const ordinary=$('#grid .card')
 ordinary.catalogAd={subject:'Обычный товар',price_byn:150}
 w.catalogReview(ordinary)
 assert($('.catalog-vote').textContent.includes('Невыгодно'))
 click('.catalog-vote')
 assert($('#offer-review [name=decision][value="Невыгодно"]').checked)
 click('#offer-review header button')
 pick('mkt_personal_b')
 assert(!$('#grid .market-valuation'))
 assert(!$('#radar').hidden);await tick()
 assert($('#contents').textContent.includes('Lotb'))
 assert(!$('#contents').textContent.includes('Lota'))
 const like='#items .votes [data-action="like"]'
 assert.equal($(like).textContent,'👍')
 assert($(like).classList.contains('on'))
 assert.equal($(like).getAttribute('aria-label'),'Открыть избранное')
 assert.equal($('#items .votes [data-action="block"]').textContent,'👎')
 assert.deepEqual([...$('#quick-tools').children].slice(0,3).map(b=>b.id),['open-rail','hide-rail','trade-open'])
 assert(!$('.tab-row #open-rail'))
 assert.equal($('#open-rail span').textContent,'Фильтры')
 assert.equal($('#trade-open').getAttribute('popovertarget'),'trade-links')
 click('#trade-open')
 click('#trade-links [data-trade="Мои сделки"]')
 pick('mkt_personal_a')
 assert.equal($('#radar h1').textContent,'Мои сделки')
 assert($('#contents').textContent.includes('Lota'))
 assert(!$('#contents').textContent.includes('Lotb'))
 click('#trade-open')
 click('#trade-links [data-trade="Отчёты"]')
 assert.equal($('#radar h1').textContent,'Отчёты')
 click('#radar [data-action="classic"]')
 assert.equal(w.profile,'mkt_personal_a')
 assert(!$('#radar').hidden&&$('#items'))
 click('#trade-open')
 click('#trade-links [data-trade="Мои сделки"]');await tick()
 assert.equal($('#radar h1').textContent,'Мои сделки')
 click('#radar [data-action="classic"]')
 assert.equal($(like).textContent,'👍')
 assert(!$(like).classList.contains('on'))
 assert.equal($(like).getAttribute('aria-label'),'Добавить в избранное')
 assert(!$('#radar').hidden&&!$('#market-report').hidden)
 assert(!$('#rail').inert)
 assert(!$('#radar aside')&&!$('#radar nav'))
 assert.equal(d.querySelectorAll('#radar .pills button').length,12)
 assert($('.tab-row #ai-toggle + #filter-settings'))
 assert($('#ai-readout').hidden && $('.tab-row #query2') && !$('#query2').hidden)
 click('#ai-toggle');assert(!$('#ai-readout').hidden && $('#ai-readout [data-model-launch]'))
 click('#ai-toggle');assert($('#ai-readout').hidden)
 assert.equal(d.querySelectorAll('#radar .counter').length,3)
 assert($('#market-tabs [data-market-tab="7"] svg'))
 click('#hide-rail');await tick()
 assert(d.body.classList.contains('rail-off'))
 assert(d.body.classList.contains('rail-off'))
 click('#open-rail');await tick()
 assert(!d.body.classList.contains('rail-off'))
 click('#hide-rail');await tick()
 click('.open-catalog');await tick()
 assert(!$('#market-list .folder'))
 assert($('#filter-tools + #catalog')&&$('#filter-tools #new-folder'))
 assert(!$('#to-radar'))
 click('#filters-toggle')
 assert($('#catalog').hidden&&!$('#market-list').hidden)
 assert($('#filter-tools').hidden)
 click('#market-toggle')
 assert($('#catalog').hidden&&$('#market-list').hidden)
 assert($('#filter-tools').hidden)
 click('#filters-toggle');click('#market-toggle')
 click('.filter-link[data-id="mkt_personal_a"]')
 assert($('#contents').textContent.includes('Lota'))
 assert(!$('#contents').textContent.includes('Lotb'))
 combinedScope()
 assert($('#contents').textContent.includes('Lotb'))
 // Exercise the existing notification view without adding it back to the sidebar.
 const alertTab=d.createElement('button')
 alertTab.dataset.action='tab'
 alertTab.dataset.id='Уведомления'
 $('#radar .toolbar').append(alertTab)
 alertTab.click()
 const notification='#contents button.alert-row[data-id="2"]'
 $(notification).focus()
 const space=new w.KeyboardEvent('keydown',{code:'Space',key:' ',bubbles:true,cancelable:true})
 assert($(notification).dispatchEvent(space)&&!$('dialog[open]'))
 for(const part of ['', ' small',' .alert-message',' .alert-open']){
  click(notification+part)
  assert.equal($('dialog[open] h2').textContent,'Lotb')
  click('dialog[open] [data-action="close"]')
 }
 click('#radar [data-action="classic"]')
 combinedScope()
 const dealCard=data.cards[1]
 let record=w.testAssess(dealCard).d
 const originalPrice=dealCard.price
 const classic=d.createElement('article')
 classic.className='card'
 classic.dataset.id=dealCard.id
 classic.catalogAd={subject:dealCard.title}
 classic.innerHTML='<div class="info"><div class="price"></div></div>'
 $('#grid').append(classic)
 w.catalogReview(classic)
 w.catalogReview(classic)
 const label='Выгодная сделка'
 const marker='[data-deal-id="2"]:not(:empty)'
 record.forecast=900
 w.refreshRadarForTest()
 assert(w.testAssess(dealCard).hot)
 assert.equal(countFor('b').textContent,'1/1')
 assert.equal(countFor('a').textContent,'0/1')
 const priorSources=dealCard.sources, priorOverrides=data.options.byFilter
 dealCard.sources=[...priorSources,'mkt_personal_a','mkt_personal_a']
 data.options.byFilter={...priorOverrides,mkt_personal_a:{profit:100000}}
 w.refreshRadarForTest()
 assert.equal(countFor('a').textContent,'0/2')
 assert.equal(countFor('b').textContent,'1/1')
 const previousStatus=dealCard.status
 dealCard.status='sold'
 w.refreshRadarForTest()
 assert.equal(countFor('a').textContent,'0/1')
 assert.equal(countFor('b').textContent,'0/0')
 dealCard.status=previousStatus
 dealCard.sources=priorSources
 data.options.byFilter=priorOverrides
 w.refreshRadarForTest()
 assert.equal(classic.querySelectorAll(marker).length,1)
 assert.equal(classic.querySelector(marker).textContent,label)
 for(const mode of ['Компактно','Таблица','Карточки']){
  click('[data-action="view"][data-id="'+mode+'"]')
  const item=$('#items [data-row="2"]')
  assert.equal(item.querySelectorAll(marker).length,1,mode)
  assert.equal(item.querySelector(marker).textContent,label)
  if(mode!=='Таблица')assert(item.querySelector('.rating + '+marker))
  assert(!$('#items [data-row="1"] [data-deal-id]:not(:empty)'))
 }
 click('#items [data-action="open"][data-id="2"]')
 assert($('#inspector '+marker))
 const beforeAI=w.fetch
 w.fetch=async (url,opt)=>{
  if(url==='/api/radar-ai/2')return {ok:true,json:async()=>({model:'qwen3-vl:4b-instruct',photos:3,text:'Модель — Дрель',warnings:[]})}
  if(url==='/api/radar/2')return {ok:true,json:async()=>({})}
  return beforeAI(url,opt)
 }
 click('#inspector [data-action="ai"]')
 await tick()
 w.fetch=beforeAI
 record=w.testAssess(dealCard).d
 assert.match(record.analysis,/qwen3-vl:4b-instruct\nОбработано фото: 3\nМодель — Дрель/)
 assert.equal($('#aiResult').textContent,record.analysis)
 click('#inspector [data-action="close"]')
 dealCard.price=1000
 w.refreshRadarForTest()
 assert(!classic.querySelector(marker))
 assert(!$('#items '+marker))
 dealCard.price=originalPrice
 dealCard.status='removed'
 w.refreshRadarForTest()
 assert(!classic.querySelector(marker))
 delete dealCard.status
 delete record.forecast
 const beforeCheck={...dealCard}
 Object.assign(dealCard,{identity:'full',pricing:{doubtful:true},market:null,price:100,count:4,estimate:{median:900,low:900}})
 w.refreshRadarForTest()
 const pending=w.testAssess(dealCard)
 assert(pending.potential&&!pending.hot)
 assert.equal(countFor('b').textContent,'0/1')
 assert.match(pending.dealReason,/работоспособность/)
 assert.equal(classic.querySelector(marker).textContent,'Потенциально выгодная сделка')
 assert(classic.querySelector(marker).hasAttribute('data-potential'))
 dealCard.pricing={query:'Makita 9404'}
 w.refreshRadarForTest()
 assert.equal(classic.querySelector(marker).textContent,label)
 assert(!classic.querySelector(marker).hasAttribute('data-potential'))
 const low=w.testAssess({...dealCard,price:1000})
 assert(!low.hot&&!low.potential&&low.dealReason.includes('Прибыль'))
 for(const key of Object.keys(dealCard))if(!(key in beforeCheck))delete dealCard[key]
 Object.assign(dealCard,beforeCheck)
 classic.remove()
 w.refreshRadarForTest()
 const sample={id:'9999',identity:'full',price:85,title:'Bosch GSR 18',estimate:{median:400,low:360,days:2}}
 const score=w.testAssess(sample).score
 for(const [age,loss] of [[3,0],[4,5],[7,5],[8,15],[15,25],[31,35],[61,45]]){
  const a=w.testAssess({...sample,posted:Date.now()/1000-age*86400})
  assert.equal(a.score,score-loss)
  assert.equal(a.penalty.liquidity,94-loss)
 }
 const discounted=w.testAssess({...sample,posted:Date.now()/1000-18*86400,previous:100})
 assert.equal(discounted.penalty.ageLoss,12.5)
 for(const [count,loss] of [[5,0],[6,6],[11,15],[16,30],[31,45]])assert.equal(w.testAssess({...sample,ratingEvidence:{listed:count}}).score,score-loss)
 for(const [identity,limit] of [['brand',60],['model',50],['generic',65],['replica',35]])assert.equal(w.testAssess({...sample,identity}).score,limit)
 const blank=w.testAssess({...sample,identity:'unknown'})
 assert.equal(blank.hot,false)
 assert.equal(blank.median,null)
 assert.equal(blank.gain,null)
 const lot={...data.cards[1],identity:'full',price:36}
 const down=w.testAssess(lot),up=w.testAssess({...lot,market:{...lot.market,shift:9.1}})
 for(const field of ['sale','gain','roi','cap','score'])assert(down[field]<up[field],field)
 down.d.forecast=49
 assert.equal(w.testAssess(lot).sale,49)
 delete down.d.forecast
 assert($('#contents').textContent.includes('Недостаточно истории'))
 assert($('#contents').textContent.includes('Падение'))
 click('#contents [data-action="open"][data-id="2"]');await tick()
 assert($('dialog[open]').textContent.includes('16 ГБ'))
 assert($('dialog[open]').textContent.includes('85%'))
 assert($('dialog[open] [data-action="mlYes"]'))
 assert.equal(d.querySelectorAll('.market-chart svg circle').length,2)
 assert($('.market-chart').textContent.includes('45,45 BYN'))
 assert($('.market-chart').textContent.includes('36,36 BYN'))
 click('dialog[open] [data-action="close"]')
 click('.filter-link[data-id="a"]')
 assert($('#radar').hidden)
 const marketNames=filters.slice(2).map(f=>f.name)
 filters.slice(2).forEach(f=>f.name='Одинаковое название')
 click('.filter-link[data-id="mkt_personal_a"]')
 assert(!$('#radar').hidden)
 click('#filter-settings')
 assert($('#filter-options').open)
 assert.equal($('#settings2 [name="profit"]').value,'30')
 assert(!$('#settings2 [name="ipWeight"]'))
 $('#settings2 [name="profit"]').value='99'
 $('#settings2').dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}))
 await tick()

 assert.equal($('#settings2 [name="profit"]').value,'99')
 click('#filter-options [aria-label="Закрыть"]')
 pick('mkt_personal_b')
 click('#filter-settings')
 assert.equal($('#settings2 [name="profit"]').value,'30')
 assert(!$('#settings2 [name="fanipol"]'))
 click('#filter-options [aria-label="Закрыть"]')
 pick('mkt_personal_a')
 click('#filter-settings')
 filters.slice(2).forEach((f,i)=>f.name=marketNames[i])
 assert.equal($('#settings2 [name="profit"]').value,'99')
 click('#filter-options [aria-label="Закрыть"]')
 await tick()
 const beforeExcludeFetch=w.fetch
 let excludedUrl=''
 w.fetch=async (url,opt)=>{
  excludedUrl=url
  assert.equal(opt.method,'PUT')
  assert.equal(opt.headers['X-Kufar-Archive'],'1')
  return {ok:true,json:async()=>({})}
 }
 await w.marketUI.exclude(w.profile,'1')
 assert.equal(excludedUrl,'/api/market/mkt_personal_a/excluded/1?excluded=true')
 w.fetch=beforeExcludeFetch
 for(const i of [0,9,6,7,8]){
  click('[data-market-tab="'+i+'"]')
  assert.equal($('#radar').hidden,i!==8)
  assert.equal(d.body.classList.contains('inline-feed'),i===8)
  assert(!$('#filter-settings').hidden)
 }
 assert($('#items [data-action="excludeLot"]'))
 const wait=()=>new Promise(r=>setTimeout(r,140))
 const more=id=>click('.filter-row[data-profile="'+id+'"] [data-action="more"]')
 const beforeMenu=$('#contents')
 const previousProfile=w.profile
 const trigger=$('.filter-row[data-profile="mkt_personal_b"] [data-action="more"]')
 assert(!$('#radar').hidden)
 trigger.click()
 assert(!$('#radar').hidden && !$('#filter-menu').inert)
 assert.strictEqual($('#contents'),beforeMenu)
 assert.strictEqual(w.profile,previousProfile)
 assert(trigger.isConnected)
 assert.deepEqual([...d.querySelectorAll('#filter-menu button')].map(b=>b.textContent),
  ['Изменить','Копировать','Экспортировать фильтр','Очистить аналитику','Удалить'])
 trigger.click()
 more('a')
 assert(!$('#filter-menu').textContent.includes('Очистить аналитику'))
 for(const scoped of [true,false])for(const cancel of [true,false]){
  if(scoped){
   more('mkt_personal_b')
   const item=$('#filter-menu button:nth-last-child(2)')
   assert.equal(item.textContent,'Очистить аналитику')
   item.click()
   assert($('#erase-title').textContent.includes('mkt_personal_b'))
   assert.equal(target,'mkt_personal_b')
  }else{
   click('#global-settings');click('#erase-open')
   assert.equal($('#erase-title').textContent,'Очистить всю аналитику?')
   assert.strictEqual(target,null)
  }
  await tick()
  assert($('#erase-confirm').disabled)
  clock+=9999;await wait();assert($('#erase-confirm').disabled)
  clock+=1;await wait();assert(!$('#erase-confirm').disabled)
  click('#erase-confirm');await tick();assert(!$('#erase-note').hidden)
  assert.equal(d.querySelectorAll('.reset-row').length,scoped?1:0)
  if(scoped)assert.equal($('.reset-row').dataset.profile,'mkt_personal_b')
  decision=null;clock+=2999;await wait();assert.equal(decision,null)
  if(cancel)click('#erase-undo');else clock+=1
  await wait();assert.strictEqual(decision,!cancel);assert($('#erase-note').hidden)
 }
 assert.deepEqual(errors,[])
 console.log('UI OK')
 await tick();process.exit(0)
})().catch(e=>{console.error(e.stack.slice(0,500));process.exit(1)})
