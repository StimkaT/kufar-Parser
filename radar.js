(() => {
const $=s=>document.querySelector(s), root=$('#radar'), panel=$('#inspector')
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const num=x=>Number(x)||0, fmt=x=>x==null?'—':Number(x).toLocaleString('ru-RU',{maximumFractionDigits:2}), money=x=>x==null?'—':fmt(x)+' BYN'
const date=t=>t?new Date(t*1000).toLocaleString('ru-RU',{timeZone:'Europe/Minsk',dateStyle:'short',timeStyle:'short'}):'—'
const now=()=>Date.now()/1000, days=86400
const age=t=>!t?'Нет даты':now()-t<3600?Math.max(0,Math.floor((now()-t)/60))+' мин назад':now()-t<days?Math.floor((now()-t)/3600)+' ч назад':Math.floor((now()-t)/days)+' дн назад'
const btn=(a,t,id='',cls='')=>`<button type="button" class="${cls}" data-action="${a}" data-id="${esc(id)}">${t}</button>`
const link=id=>`<a href="https://www.kufar.by/item/${encodeURIComponent(id)}" target="_blank" rel="noopener">На Куфар ↗</a>`
const defaults={cost:0,profit:100,radius:30,roi:0,threshold:70,discount:15,budget:0,kmCost:.3,weight:[30,25,20,10,10,5],blocked:[],terms:[]}
const stages=['Наблюдаю','Написал','Торг','Договорились','Куплено','Подготовка','На продаже','Продано','Упущено']
const reasons=['Слишком дорого','Неликвидный товар','Сломано','Не та модель','Неполный комплект','Подозрительное объявление','Не интересует категория','Далеко ехать','Профессиональный продавец']
const groups=['Все','Новые','Выгодные','Снижение цены','Быстрые','Ниже рынка','Под ремонт','Залежались','Рядом','Комплекты','Моя цена','Повторы']
const sortModes={
 'По оценке':[r=>r.score,'Сначала высокие баллы','Сначала низкие баллы'],
 'По новизне':[r=>r.posted>0?r.posted:null,'Сначала новые','Сначала старые'],
 'По удалённости':[r=>r.d.km,'Сначала дальние','Сначала ближайшие'],
 'По цене':[r=>r.price,'Сначала дорогие','Сначала дешёвые'],
 'По прибыли':[r=>r.gain,'Сначала большая прибыль','Сначала меньшая прибыль'],
 'По доходности':[r=>r.roi,'Сначала высокая доходность','Сначала низкая доходность'],
 'По личным интересам':[r=>r.localScore,'Сначала больше сходства','Сначала меньше сходства'],
 'По классу':[r=>classKeys.includes(r.productClass)&&r.productClass!=='unknown'?-classKeys.indexOf(r.productClass):null,'Сначала профессиональные','Сначала реплики']
}
function savedSort(){
 const old=localStorage.radarOrder
 const legacy=new Map([['По рейтингу','По оценке'],['Сначала новые','По новизне'],['Ближе','По удалённости'],['Дешевле','По цене'],['Личные интересы','По личным интересам']])
 const reverse=localStorage.radarReverse==='1'
 if(old==='С оценкой'||old==='Без оценки'){
  const filter=$('#catalog-review')
  if(filter)filter.value=(old==='С оценкой')!==reverse?'rated':'pending'
  localStorage.radarOrder='По новизне'
  localStorage.radarReverse='0'
  return ['По новизне',false]
 }
 return [Object.hasOwn(sortModes,old)?old:legacy.get(old)||'По оценке',reverse!==['Дешевле','Ближе'].includes(old)]
}
let [order,reverseOrder]=savedSort()
function ranked(items,key,ascending){
 const read=sortModes[key][0]
 const metric=r=>{
  const raw=read(r)
  if(raw==null||String(raw).trim()==='')return null
  const n=Number(raw)
  return Number.isFinite(n)?n:null
 }
 return items.sort((a,b)=>{
  const x=metric(a),y=metric(b)
  if((x==null)!==(y==null))return x==null?1:-1
  return (ascending?x-y:y-x)||(b.posted||0)-(a.posted||0)
 })
}
let db,opts={},rows=[],records={},tab='Радар',group='Все',view=localStorage.radarView||'Карточки',q='',focusId='',limit=40,busy=false,selected=new Set(),seen=new Set(JSON.parse(localStorage.radarSeen||'[]')),alerts=JSON.parse(localStorage.radarAlerts||'[]'),names={},cursor=0
let full, scopeIds=[], scopeTitle='', scopeKey='', allowed=new Set()
function projectRadar(){
 if(typeof sidebarUI!=='undefined')sidebarUI.setAiProgress?.(full.filterValuations)
 if(typeof lotAnalytics!=='undefined')lotAnalytics.sync(full)
 const matches=sources=>sources?.some(id=>id.startsWith('mkt_')&&(!scopeKey||scopeIds.includes(id)))
 const cards=full.cards.filter(c=>matches(c.sources)||matches(c.aiSources)).map(c=>
  c.aiSources&&!matches(c.aiSources)?{...c,aiEligible:false}:c)
 allowed=new Set(cards.map(c=>c.id))
 const resetProfiles=new Set(full.resetProfiles||[])
 for(const [id,d] of Object.entries(full.records)){
  const sources=d.sources||Object.keys(names).filter(k=>names[k]===d.source)
  if(matches(sources.filter(k=>!resetProfiles.has(k))))allowed.add(id)
 }
 for(const [id,src] of Object.entries(full.origins||{}))if(matches(src))allowed.add(id)
 const subset=obj=>Object.fromEntries(Object.entries(obj).filter(([id])=>allowed.has(id)))
 db={...full,cards,blocked:subset(full.blocked),records:subset(full.records)}
 db.history=(full.historyIds||[]).filter(id=>allowed.has(id)).length
 opts={...defaults,...full.options,...full.options.byFilter?.[scopeKey]}
 records=db.records
 const eligible=new Set(cards.filter(r=>r.canBuy!==false).map(r=>r.id))
 alerts=JSON.parse(localStorage.radarAlerts||'[]').filter(a=>eligible.has(a.id))
}
function setScope(ids,title){
 scopeIds=[...ids].sort()
 scopeKey=scopeIds.join('|')
 scopeTitle=title||'Вся аналитика'
 window.radarSelected=new Set(scopeIds)
}
const gear=$('#filter-settings'),optionsDialog=$('#filter-options'),optionsBody=$('#options-body')
let activeId='',activeView=-1,allMarkets=false
function showOptions(){
 if(!full||!scopeKey||scopeKey!==profile)return
 optionsBody.innerHTML=settings()
 optionsDialog.dataset.profile=scopeKey
 if(!optionsDialog.open)optionsDialog.showModal()
}
gear.onclick=showOptions
optionsDialog.querySelector('button').onclick=()=>optionsDialog.close()
optionsDialog.addEventListener('close',()=>{if(!optionsDialog.open)optionsBody.replaceChildren()})
$('#catalog-review')?.addEventListener('change',()=>{
 if(!root.hidden&&tab==='Радар'&&$('#items')){limit=40;renderList()}
})
function displayFeed(show){
 root.hidden=!show
 $('#query2').hidden=!show||tab!=='Радар'
 document.body.classList.toggle('inline-feed',show)
 if(!show){window.kBusy?.stop(root);radarWait=null;window.kBusy?.stop('history')}
 gear.hidden=!activeId||allMarkets
 gear.disabled=!full
}
window.syncMarketScope=(id,title,force=false)=>{
 const key=marketUI.isMarket(id)?id:''
 const mode=key?marketUI.tab:-1
 if(!force&&(key||root.hidden)&&activeId===key&&activeView===mode&&(!key||allMarkets||scopeTitle===title))return
 if(optionsDialog.open)optionsDialog.close()
 if(!key||activeView!==mode||force)tab='Радар'
 activeId=key;activeView=mode;allMarkets=false
 setScope(key?[key]:[],key?title:'')
 selected.clear();scrolls.clear();limit=40;q='';group='Все';classicRows.clear()
 document.querySelectorAll('#grid .market-valuation').forEach(el=>el.remove())
 displayFeed(!!key&&(mode===8||tab!=='Радар'))
 if(full){
  projectRadar()
  if(root.hidden)recalc(true)
  else{refreshView(true);$('#contents').scrollTop=0}
 }else if(!root.hidden)root.textContent='Загружаем объявления…'
}
function returnToFeed(){
 window.syncMarketScope(profile,filters.find(f=>f.profile===profile)?.name,true)
}
window.returnToFilter=id=>{
 if(id===profile&&(allMarkets||tab!=='Радар'))returnToFeed()
}
function showAll(){
 if(allMarkets)return returnToFeed()
 allMarkets=true
 setScope([],'Вся аналитика')
 selected.clear();limit=40;q='';group='Все'
 displayFeed(true)
 projectRadar();refreshView()
}
let saving=Promise.resolve()
const scrolls=new Map()
async function api(url,body,method='PUT'){
 const r=await fetch(url,body===undefined?{}:{method,headers:{'Content-Type':'application/json','X-Kufar':'2'},body:JSON.stringify(body)})
 if(!r.ok)throw Error((await r.json().catch(()=>({}))).detail||'Сервер недоступен')
 return r.json()
}
function persist(id,d){
 const task=saving.then(()=>api('/api/radar/'+id,d))
 saving=task.catch(()=>{})
 return task
}
const words=t=>new Set((t||'').toLowerCase().match(/[а-яёa-z0-9-]{4,}/g)||[])
function frequencies(titles){
 const map={}
 for(const t of titles) for(const w of words(t))map[w]=(map[w]||0)+1
 return Object.entries(map).sort((a,b)=>b[1]-a[1]).filter(x=>x[1]>=2).slice(0,12)
}
const ratingKeys=['full','brand','model','unknown','generic','replica']
const ratingNames=['Бренд и модель','Только бренд','Только модель','Не определено','NoName с характеристиками','Реплика']
const sellerNames=['Мало объявлений','Активный продавец','Возможный перекуп','Вероятный перекуп','Вероятный магазин']
const ratingDefaults={age:[3,7,14,30,60],ageLoss:[0,5,15,25,35,45],cut:15,seller:[5,10,15,30],sellerLoss:[0,5,15,30,45],caps:[100,60,50,40,65,35],categories:{}}
function penalties(r,cut,daysToSell){
 const c=full?.ratingPolicy||ratingDefaults, ev=r.ratingEvidence||{}
 const start=ev.first||r.posted
 const ageDays=start>0&&start<=now()?Math.floor((now()-start)/days):null
 const limits=c.categories?.[r.category]||c.age
 const discounted=cut>0&&cut+1e-8>=c.cut
 const ageLoss=ageDays==null?0:c.ageLoss[limits.filter(x=>ageDays>x).length]*(discounted ? 0.5 : 1)
 const count=ev.listed||ev.observed||0
 const tier=c.seller.filter(x=>count>x).length
 const sellerLoss=count?c.sellerLoss[tier]:0
 const identity=ratingKeys.includes(r.identity)?r.identity:'unknown'
 const ix=ratingKeys.indexOf(identity)
 const cap=Math.min(ratingDefaults.caps[ix],c.caps[ix])
 const clues=[ev.same>1?'однотипных '+ev.same:'',ev.repeated>1?'с тем же фото '+ev.repeated:'',ev.multiple?'несколько экземпляров':''].filter(Boolean)
 const label=count?sellerNames[tier]+(clues.length&&tier>=2?' · есть дополнительные признаки':''):'Нет данных о продавце'
 const seller=count?(ev.listed?'Kufar · '+count:'локально ≥ '+count)+' · '+label:label
 const liquidity=daysToSell==null?null:Math.max(0,Math.round(100-3*daysToSell-ageLoss))
 return {ageDays,ageLoss,discounted,sellerLoss,label,seller,clues,cap,identity,liquidity,tier,relisted:start>0&&start<r.posted}
}
function explanation(r){
 const x=r.penalty
 if(!x)return ''
 const details=[
 'Базовый балл · '+fmt(r.baseScore),
 'Возраст · '+(x.ageDays==null?'нет даты':x.ageDays+' дн.')+(x.relisted?' с первой публикации':'')+' · −'+fmt(x.ageLoss)+(x.discounted&&x.ageLoss?' (скидка, штраф вдвое меньше)':''),
 'Ликвидность · '+(x.liquidity==null?'мало продаж':x.liquidity+'/100'),
 x.seller+' · −'+fmt(x.sellerLoss),
 ...x.clues,
 ratingNames[ratingKeys.indexOf(x.identity)]+' · предел '+x.cap,
 x.identity==='unknown'?'Нет автоматической оценки. Исключено из выгодных.':'',
 x.low?'Низкая достоверность · предел 79':'',
 'Итог · '+(r.score==null?'нет оценки':r.score+'/100')
 ].filter(Boolean)
 const summary=[x.tier>0?x.label:'',x.ageLoss?'Возраст −'+fmt(x.ageLoss):'',x.sellerLoss?'Продавец −'+x.sellerLoss:'',x.cap<100?'Предел '+x.cap:''].filter(Boolean).join(' · ')
 return '<details class="score-why"><summary>'+esc(summary||'Расчёт рейтинга')+'</summary>'+details.map(s=>'<div>'+esc(s)+'</div>').join('')+'</details>'
}
const retailLabels=['Новый с рук','Как новый','Отличное','Хорошее','Удовлетворительное','Требует ремонта']
const discounts=[15,20,25,30,45,65]
function gradeOf(d){
 return Number.isInteger(d.retailLevel)?d.retailLevel+(d.retailVersion===2?0:1):null
}
function rates(o){
 return o.retailDiscounts?.length===6?o.retailDiscounts:discounts
}
const quotes=new Map(), awaitingQuotes=new Set()
function retailEstimate(r,d,opts,text){
 const query=d.retailModel||r.retailQuery
 const latest=quotes.get(query)
 const cached=query===r.retailQuery?r.autoQuote:null
 const quote=cached&&(!latest||latest.error||latest.at<=cached.at)?cached:latest
 const info=r.ai?.facts||{}
 const description=[text,r.vision?.grade,info.Состояние,info.состояние,info.Комплектация,r.ocr_confirmed?.Состояние].join(' ').toLowerCase()
 const defects=String(info.Дефекты||'').trim().toLowerCase()
 const damage=r.pricing?.broken||/не включается|под ремонт|требует ремонта|не работает|неисправ|разбит|на запчасти|не заводится|нет компрессии/.test(description)
 const bareQuote=r.pricing?.bare&&(/-0$/i.test(query)||quote?.offers?.some(o=>/без (акб|аккум)|тушка/i.test(o.name)))
 const missing=!bareQuote&&(r.pricing?.missing||/без (аккумулятор|заряд|акб|комплект)|нет зарядки|нет комплекта|только тушк|неполный комплект/.test(description))
 const wear=/трещин|скол|не проверял|дефект(?!ов нет)|пот[её]рт/.test(description)||!!defects&&!/^(нет|нет дефектов|отсутствуют|не указаны|неизвестно|без дефектов|-)$/.test(defects)
 const fresh=info.Состояние==='Новый'||r.vision?.grade==='Новый с рук'||/(?:^|[\s,.!])нов(?:ый|ая|ое|ые)(?:$|[\s,.!])/u.test(description)&&!/(?:не|как) нов|б\/у|бывш|пользовал|использовал|состояни[ея] хорош|отличн/.test(description)
 const detected=damage?5:wear||/удовлетворительн|изношен/.test(description)?4:/как нов/.test(description)?1:fresh?0:/не использовал|не пользовал/.test(description)?1:/отличн/.test(description)?2:/хорош/.test(description)?3:4
 const level=gradeOf(d)??detected
 const discount=Math.min(99,Math.max(0,Number(rates(opts)[level]))+(missing?10:0))
 const condition=(d.retailLevel==null&&level===4&&!wear&&!/изношен|удовлетворительн|как нов|не использовал|не пользовал|отличн|хорош/.test(description)?'Состояние неизвестно, принято «Удовлетворительное»':retailLabels[level])+(missing?' · неполный комплект +10 п.п.':'')
 if(!quote?.price)return {query,condition,level}
 const ceiling=Math.min(quote.price,...quote.offers.map(o=>o.price).filter(p=>p>0))
 const price=Math.round(ceiling*(100-discount))/100
 return {query,condition,level,ceiling,quote,discount,price,confidence:level>=4||missing?'низкая':quote.confidence}
}
function retailInfo(r){
 const x=r.retail
 const p=r.pricing||{}
 if(p.kind==='part')return '<small>Невозможно оценить · Запчасть или расходник · цена целого товара исключена</small>'
 const reasons=[p.reviewed?'Учтено описание из вашей оценки':'',p.bare?'Без АКБ или ЗУ':p.missing?'Неполный комплект':'',p.broken?'Нужна проверка ремонта':'',p.doubtful?'Не проверена работа':'',p.obsolete?'Низкая ликвидность · −15%':'',p.ceiling?'Потолок по продавцам Kufar · '+money(p.ceiling):'',r.repairReserve?'Резерв ремонта · '+money(r.repairReserve):'',r.uncertain?'Уточните модель или тип · низкая достоверность':''].filter(Boolean)
 const why=r.dealReason?'<small class="deal-why">'+(r.potential?'Проверить':'Почему нет зелёной плашки')+' · '+esc(r.dealReason)+'</small>':''
 const stage=r.d?.forecast?'Ручная оценка':r.manual?.length?'Ручные аналоги':r.valuation==='Оценено по Kufar'?r.valuation:x?.price?'Оценено по магазинам':r.valuation
 const badge=stage?'<small class="auto-stage">'+esc(stage)+(r.vision?' · Фото: '+esc([r.vision.brand,r.vision.model,r.vision.grade].filter(Boolean).join(' ')):'')+'</small><br>':''
 const hints=badge+why+(reasons.length?'<small>'+esc(reasons.join(' · '))+'</small>':'')
 if(!x)return hints
 const q=x.quote
 const note=r.valuation==='Оценено по Kufar'&&!q?'Используется цена аналогов':q?`Проверено ${new Date(q.at*1000).toLocaleDateString("ru-RU")}${r.refreshError?" · обновление не удалось, повторим":r.refreshDue?" · обновляем цену":""}<br>Новый · ${money(x.ceiling)} · −${x.discount}% · ${esc(x.condition)}<br>По магазинам · ${money(x.price)} · достоверность ${r.uncertain?'низкая':x.confidence}<br>${q.offers.map(o=>`<a target="_blank" rel="noopener noreferrer" href="${esc(o.url)}">${esc(o.host)} · ${money(o.price)}</a>`).join(' · ')}`:
 r.valuation==='Невозможно оценить'?'Нет подтверждённой цены':r.valuation==='Ошибка оценки'||quotes.get(x.query)?.error?'Повторим автоматически':!x.query?'Точная модель не определена':quotes.get(x.query)?.error?'Поиск недоступен':quotes.has(x.query)?'Нет цены точной модели':'Проверяем цены…'
 const verdict=r.score==null?'Недостаточно данных':r.potential||r.needsCheck?'Под вопросом':r.hot?'Выгодно':'Невыгодно'
 const action=r.count>=3?'':btn('externalPrice','Оценить по другим ресурсам',r.id)
 return hints+`<div class="retail-info" data-retail="${esc(r.id)}"><small>${esc(x.query||'Цена нового')} · ${note}</small><br>${action} ${btn('retailEdit','Модель и состояние',r.id)}<br><small>${verdict} · Прибыль ${money(r.gain)} · ROI ${r.roi==null?'—':fmt(r.roi)+'%'}</small></div>`
}
const retailRequests=new Map()
function loadRetail(query,refresh=false){
 if(retailRequests.has(query))return retailRequests.get(query)
 const work=api('/api/retail',{query,refresh},'POST')
  .then(result=>quotes.set(query,result))
  .catch(()=>quotes.set(query,{error:true,at:now()}))
  .finally(()=>retailRequests.delete(query))
 retailRequests.set(query,work)
 return work
}
async function externalPrice(r,b){
 const query=r.retail?.query
 if(!query)return retailEdit(r)
 b.disabled=true
 b.textContent='Ищем цены…'
 try{
  await loadRetail(query,true)
  if(!db)return
  recalc()
  if(panel.open&&focusId===r.id){
   const form=panel.querySelector('#trade'), draft=panel.querySelector('#draft')?.value
   const values=form&&new FormData(form), top=panel.scrollTop
   inspect(r.id)
   const next=panel.querySelector('#trade')
   if(next&&values){
    for(const [key,val] of values)if(next.elements.namedItem(key))next.elements.namedItem(key).value=val
    next.oninput()
   }
   if(draft!=null&&panel.querySelector('#draft'))panel.querySelector('#draft').value=draft
   panel.scrollTop=top
  }else if(!root.hidden&&!panel.open&&tab==='Радар'&&$('#items'))renderList()
  const result=quotes.get(query)
  toast(result?.price?'Цена найдена · '+money(result.price):result?.error?'Поиск недоступен':'Нет надёжной цены точной модели',!!result?.price)
 }finally{b.disabled=false;b.textContent='Оценить по другим ресурсам'}
}
let retailBusy=false
async function requestRetail(){
 if(retailBusy||full?.valuationProgress)return
 const pending=[]
 for(const el of document.querySelectorAll('[data-retail]')){
  if(!el.getClientRects().length)continue
  const rect=el.getBoundingClientRect()
  if(rect.bottom<0||rect.top>innerHeight+180)continue
  const query=rows.find(r=>r.id===el.dataset.retail)?.retail?.query
  if(!query||awaitingQuotes.has(query))continue
  const hit=quotes.get(query)
  if(hit&&now()-hit.at<(hit.price?30*days:hit.error?120:7*days))continue
  pending.push(query)
 }
 if(!pending.length)return
 const query=pending[0]
 retailBusy=true
 awaitingQuotes.add(query)
 try{await loadRetail(query)}
 finally{retailBusy=false;awaitingQuotes.delete(query)}
 if(db){
  recalc()
  if(!root.hidden&&tab==='Радар'&&!panel.open&&!root.querySelector('input:focus,select:focus')&&$('#items'))renderList()
 }
}
setInterval(requestRetail,1800)
function retailEdit(r){
 const dialog=document.createElement('dialog')
 dialog.id='offer-review'
 dialog.innerHTML=`<form><h2>Оценка от цены нового</h2>
 <label>Бренд и модель<input name="model" placeholder="Lasertank 4-360 Green" maxlength="72"></label>
 <label>Состояние<select name="grade"><option value="">Автоматически</option>${retailLabels.map((s,i)=>`<option value="${i}">${s}</option>`).join('')}</select></label>
 <p>Можно указать цвет и модификацию. В магазины отправляется весь текст поля. Для оценки используем только совпадающие предложения.</p>
 <p>Если состояние не описано, используем удовлетворительное.</p>
 <button type="submit">Применить</button><button type="button">Отмена</button></form>`
 document.body.append(dialog)
 const f=dialog.querySelector('form')
 f.elements.model.value=r.d.retailModel||r.retailQuery||''
 f.elements.grade.value=gradeOf(r.d)??''
 f.querySelector('[type=button]').onclick=()=>dialog.close()
 dialog.onclose=()=>dialog.remove()
 f.onsubmit=async e=>{
  e.preventDefault()
  const retailModel=f.elements.model.value.trim().replace(/\s+/g,' ')
  const grade=f.elements.grade.value
  try{
   if(retailModel)quotes.set(retailModel,await api('/api/retail',{query:retailModel,refresh:true},'POST'))
   await update(r.id,{retailModel,retailVersion:2,retailLevel:grade===''?null:Number(grade)})
   if(panel.open)inspect(r.id)
   dialog.close()
  }catch(err){f.elements.model.setCustomValidity(err.message);f.elements.model.reportValidity()}
 }
 f.oninput=()=>f.elements.model.setCustomValidity('')
 dialog.showModal()
}
document.getElementById('grid')?.addEventListener('click',e=>{
 const b=e.target.closest('[data-action=retailEdit],[data-action=externalPrice]')
 if(b){e.stopPropagation();const row=classicRows.get(b.dataset.id);if(row)b.dataset.action==='externalPrice'?externalPrice(row,b):retailEdit(row)}
})
function assess(r){
 return calculateAssessment(r,records,opts)
}
function calculateAssessment(r,sourceRecords,opts,cards=db.cards,hotOnly=false){
 const d=sourceRecords[r.id]||{},text=(r.title+' '+(r.text||'')).toLowerCase()
 const risk=[...new Set(text.match(/не включается|под ремонт|не работает|нет зарядки|разбит\w*|трещин[аы]|без аккумулятора|без гарантии|на запчасти|задир|не заводится|нет компрессии|не проверял|предоплат[ау]|нет комплекта/gu)||[])]
 if(r.ai?.facts?.Дефекты)risk.push(r.ai.facts.Дефекты)
 const urgent=[...new Set(text.match(/срочно|торг|переезд|освобождаю|закрытие|продали дачу/g)||[])]
 const unknown=!ratingKeys.includes(r.identity)||r.identity==='unknown'
 const e=unknown?{}:r.estimate||{},price=r.price>0?r.price:null
 const p=r.pricing||{}, part=p.kind==='part'
 const uncertain=!!r.pricing&&!d.retailModel&&(!p.query&&!p.kind?.startsWith('wheel')&&r.identity!=='full'||p.kind==='coffee'&&!p.query)
 if(p.broken)risk.push('Неисправность')
 if(p.doubtful)risk.push('Проверить работоспособность')
 if(p.missing)risk.push('Неполная комплектация')
 const manual=(d.analogs||[]).map(id=>cards.find(c=>c.id===id)).filter(x=>x?.price>0&&(!r.tradeKind||x.sources?.some(k=>r.sources.includes(k))))
  .filter(x=>!['generic','replica'].some(k=>(r.productClass===k)!==(x.productClass===k)))
  .filter(x=>!part&&(!x.pricing||!r.pricing||x.pricing.kind===p.kind&&x.pricing.bare===p.bare&&x.pricing.missing===p.missing&&!x.pricing.broken&&!x.pricing.doubtful&&(!p.query||!x.pricing.query||p.query.toLowerCase()===x.pricing.query.toLowerCase())))
 const prices=manual.map(x=>x.price).sort((a,b)=>a-b)
 const secondary=unknown||part?{}:r.market?.current?.low?r.market.current:e
 const scarce=!secondary.low||(r.count<3&&!secondary.anchors)
 const retail=part||!scarce||r.archived||prices.length>=3?null:retailEstimate(r,d,opts,text)
 const useRetail=!secondary.low&&!!retail?.price&&!prices.length&&!num(d.forecast)
 const base=useRetail?{low:retail.price,median:retail.price,high:retail.price,confidence:retail.confidence}:secondary
 const median=prices.length?(prices[Math.floor(prices.length/2)]+prices[Math.floor((prices.length-1)/2)])/2:base.median
 const quick=prices.length?prices[Math.floor((prices.length-1)*.25)]:base.low
 const high=prices.length?prices[Math.ceil((prices.length-1)*.75)]:base.high
 const raw=quick&&r.market&&!useRetail?quick*(1+num(r.market.shift)/100):quick
 const sale=num(d.forecast)||(raw?Math.round(Math.min(raw,p.ceiling||Infinity)*(p.obsolete?85:100))/100:null)
 // A repair entered by the buyer replaces the provisional reserve.
 const repairReserve=p.broken&&!num(d.repair)&&sale&&!useRetail&&!num(d.forecast)?Math.round(sale*0.3*100)/100:0
 const cost=num(d.delivery)+num(d.repair)+repairReserve+num(d.promo)+num(d.extra??opts.cost)
 const buy=num(d.purchase)||price,total=buy==null?null:buy+cost
 const gain=sale&&total!=null?sale-total:null,roi=gain!=null&&total?100*gain/total:null
 const cut=r.previous>0&&price?100*(1-price/r.previous):0
 const discount=median&&price?100*(1-price/median):null
 const cap=sale?sale-cost-num(opts.profit):null
 const weights=Object.hasOwn(opts.categories||{},d.category)?opts.categories[d.category]:opts.weight
 const projected=p.obsolete||p.ceiling?sale:median&&r.market&&!useRetail&&!num(d.forecast)?median*(1+num(r.market.shift)/100):median
 const margin=projected&&price?100*(1-price/projected):null
 const parts=[margin==null?null:margin*2,gain==null?null:gain*80/Math.max(1,num(opts.profit)),e.days==null?null:100-3*e.days,d.condition?num(d.condition):null,risk.length?Math.max(0,50-risk.length*20):null,d.km?100-100*num(d.km)/Math.max(1,num(opts.radius)):null]
 const denom=parts.reduce((s,v,i)=>s+(v==null?0:num(weights[i])),0)
 let score=denom&&gain!=null?Math.round(parts.reduce((s,v,i)=>s+Math.min(100,Math.max(0,v))*num(weights[i]),0)/denom):null
 const baseScore=score,penalty=penalties(r,cut,e.days)
 penalty.low=!num(d.forecast)&&(uncertain||p.doubtful||p.broken||base.confidence==='низкая'||(prices.length?prices.length<3:!base.median))
 if(score!=null)score=Math.max(0,Math.min(penalty.low?79:100,penalty.cap,Math.round(score-penalty.ageLoss-penalty.sellerLoss)))
 const checks=[]
 if(part)checks.push('Запчасть или расходник')
 if(!num(d.forecast)){
  if(uncertain)checks.push('Не определена точная модель или тип')
  if(p.doubtful)checks.push('Не проверена работоспособность')
  if(p.broken&&!num(d.repair))checks.push('Не указана стоимость ремонта')
  if(useRetail&&retail.confidence==='низкая')checks.push('Низкая достоверность розничной цены')
 }
 const needsCheck=checks.length>0
 if(unknown&&!useRetail)checks.push('Товар не идентифицирован')
 const limits=[]
 if(score==null)limits.push(!buy?'Нет цены покупки':!sale?'Нет оценки продажи':'Нет рейтинга')
 else if(score<opts.threshold)limits.push('Рейтинг '+score+' < '+opts.threshold)
 if(gain!=null&&gain<opts.profit)limits.push('Прибыль '+money(gain)+' < '+money(opts.profit))
 if(roi!=null&&roi<opts.roi)limits.push('ROI '+fmt(roi)+'% < '+opts.roi+'%')
 if(d.km&&num(d.km)>num(opts.radius))limits.push('Расстояние '+num(d.km)+' > '+num(opts.radius)+' км')
 if(num(opts.maxBuy)&&price>num(opts.maxBuy))limits.push('Цена '+money(price)+' выше лимита '+money(opts.maxBuy))
 const eligible=!limits.length&&gain!=null&&roi!=null
 const hot=eligible&&!checks.length
 if(hotOnly)return hot
 const potential=eligible&&!hot&&!part&&gain>0
 const dealReason=[...checks,...limits].join(' · ')
 const target=price&&num(d.target)>=price
 const tags=[!seen.has(r.id),hot,cut>0,penalty.liquidity!=null&&penalty.liquidity>=79&&e.days<=7,discount>=20,risk.length,r.posted&&now()-r.posted>=30*days,d.km&&num(d.km)<=num(opts.radius),/комплект|набор|оптом/.test(text),target,r.similar]
 const fav=frequent.filter(([w])=>text.includes(w)).map(([w])=>w)
 const localScore=personal(r.title)
 return {...r,d,repairReserve,needsCheck,uncertain,retail,penalty,baseScore,localScore,quick,high,price,risk,urgent,manual,median,sale,cost,buy,total,gain,roi,cut,discount,cap,score,hot,potential,dealReason,target,fav,tags:groups.filter((g,i)=>!i||tags[i-1]),basis:num(d.forecast)?'Ваша оценка':prices.length?'Выбранные аналоги':useRetail?'Расчёт от цены нового':retail?'Мало аналогов':r.market?'Прогноз на 14 дней':e.low?'Цена предложения':'Мало аналогов'}
}
let frequent=[],suppressed=[]
let likes=[],dislikes=[]
function personal(title){
 const t=words(title)










 const nearest=pool=>pool.reduce((max,p)=>{
 const n=[...t].filter(w=>p.has(w)).length
 return Math.max(max,n/Math.max(1,t.size+p.size-n))
 },0)
 return nearest(likes)-nearest(dislikes)
}
window.updatePersonal=model=>{
 if(!full||!db)return
 full.personal=db.personal=model
 refreshView()
}
window.reviewScore=(uid,q)=>{
 const source=full?.cards.find(x=>x.id===uid)
 if(!source||!db||!q.market)return null
 return calculateAssessment(source,{[uid]:{extra:q.cost}},{...defaults,weight:q.weights,profit:q.goal}).score





}
const classicRows=new Map()
// Use the very same verdict as the "Выгодные" list, including its visibility rules.
const dealText='Выгодная сделка'
const potentialText='Потенциально выгодная сделка'
const dealIds=new Map()
function rememberDeal(r){
 if((r.hot||r.potential)&&visible(r))dealIds.set(String(r.id),r.hot?dealText:potentialText)
}
const otherDeals=new Map()
function dealLabel(id){
 const card=otherDeals.get(id)
 if(card){
  otherDeals.delete(id)
  const settings={...defaults,...full.options}
  const r=calculateAssessment({...card,seller:full.records[id]?.seller||card.seller},full.records,settings,full.cards)
  if(!excluded(r,settings))rememberDeal(r)
 }
 return dealIds.get(id)||''
}
function dealBadge(id){
 const label=dealLabel(String(id))
 return `<span data-deal-id="${esc(id)}"${label===potentialText?' data-potential':''}>${label}</span>`
}
window.dealBadge=dealBadge
function syncDeals(){
 dealIds.clear()
 otherDeals.clear()
 for(const r of rows)rememberDeal(r)
 // Other filters can still appear in comparisons, history or the catalogue.
 if(scopeKey){
  // Only assess an out-of-scope lot when a view actually requests its badge.
  for(const card of full.cards){
   if(!allowed.has(card.id)&&card.sources?.some(s=>s.startsWith('mkt_')))
    otherDeals.set(String(card.id),card)

  }
 }
 for(const el of document.querySelectorAll('[data-deal-id]')){
  const text=dealLabel(el.dataset.dealId)
  if(el.textContent!==text)el.textContent=text
  el.toggleAttribute('data-potential',text===potentialText)
 }
}
function excluded(r,settings){
 return (r.seller&&settings.blocked.includes(r.seller))||settings.terms.some(w=>r.title.toLowerCase().includes(w))
}
function sidebarDealsForCards(assessed){
 const groups=new Map(), result=new Map()
 for(const card of full.cards){
  for(const id of new Set(card.sources||[])){
   if(!groups.has(id))groups.set(id,[])
   groups.get(id).push(card)
  }
 }
 for(const [id,cards] of groups){
  const settings={...defaults,...full.options,...full.options.byFilter?.[id]}
  const pair={hot:0,total:0}
  for(const card of cards){
   const d=full.records[card.id]||{}
   const r={...card,d,seller:d.seller||card.seller}
   if(!visible(r))continue
   pair.total++
   if(excluded(r,settings))continue
   const cached=assessed.get(card.id)
   const reuse=cached&&(scopeKey===id||(!scopeKey&&!full.options.byFilter?.[id]&&!d.analogs?.length))
   if(reuse?cached.hot:calculateAssessment(r,full.records,settings,cards,true))pair.hot++
  }
  result.set(id,pair)
 }
 return result
}
let countedSnapshot
function recalc(reuseCounts=false){
 frequent=frequencies(db.cards.filter(r=>r.liked).map(r=>r.title))
 likes=db.cards.filter(r=>r.liked).map(r=>words(r.title))
 dislikes=Object.values(db.blocked).map(words)
 // Rebuild personal examples from the latest decision, without changing the AI verdict.
 for(const d of Object.values(full.records)){
  const review=d?.offerReview
  if(!review?.snapshot?.title)continue
  if(review.decision==='Выгодно')likes.push(words(review.snapshot.title))
  if(review.decision==='Невыгодно')dislikes.push(words(review.snapshot.title))
 }
 const list=db.cards.map(r=>assess({...r,seller:records[r.id]?.seller||r.seller}))
 suppressed=list.filter(r=>excluded(r,opts))
 rows=list.filter(r=>!suppressed.includes(r)||r.d.stage||unpriced(r)).map(r=>suppressed.includes(r)?{...r,archived:true}:r)
 for(const [id,d] of Object.entries(records))if(d?.title&&!list.some(r=>r.id===id))rows.push(assess({id,title:d.title,price:d.ask,photos:[],sources:[],estimate:{},peers:[],archived:true}))
 if(window.showSidebarDeals&&(!reuseCounts||countedSnapshot!==full)){
  window.showSidebarDeals(sidebarDealsForCards(new Map(list.map(r=>[r.id,r]))))
  countedSnapshot=full
 }
 syncDeals()
 if(root.hidden)refreshClassicMetrics()
}
function refreshClassicMetrics(){
 document.querySelectorAll('#grid .card[data-id]').forEach(el=>window.catalogReview(el))
 classicRows.clear()
 for(const el of document.querySelectorAll('#grid .card[data-id]'))window.paintProductClass(el)
 if(scopeKey===profile&&scopeKey){
  for(const row of rows)classicRows.set(String(row.id),row)
  for(const card of document.querySelectorAll('#grid .card[data-observed]'))paintMetrics(card)
 }
}
function visible(r){return r.canBuy!==false&&!r.archived&&!full.blocked[r.id]&&!['sold','removed','expired','absent'].includes(r.status)&&!stages.slice(4).includes(r.d.stage)}
function notify(){
 const done=JSON.parse(localStorage.radarNotified||'{}')
 for(const r of rows){
 if(db.blocked[r.id]||r.canBuy===false)continue
 const reminder=r.d.remind&&Date.parse(r.d.remind)<=Date.now()
 const reason=reminder?'Напоминание':!visible(r)?'':r.target?'Достигнута цена':r.hot?'Выгодно':r.cut>0&&r.cut>=opts.discount?'Снижение цены':r.similar&&opts.repeat?'Похожее фото':''
 if(!reason)continue
 const key=[r.id,reason==='Снижение цены'?'Уценка':reason,reminder?r.d.remind:reason==='Похожее фото'?r.similar:r.price].join(':')
 if(done[key])continue
 done[key]=Date.now()
 const msg=`${reason} · ${r.title} · ${money(r.price)} · ${age(r.posted)}${r.gain==null?'':' · прогноз '+money(r.gain)}`
 alerts.unshift({id:r.id,msg,time:now()})
 window.speechAlerts?.speak?.(msg)
 if(opts.sound)try{const a=new AudioContext(),o=a.createOscillator(),v=a.createGain();v.gain.value=.04;o.frequency.value=r.hot?880:520;o.connect(v);v.connect(a.destination);o.start();o.stop(a.currentTime+.2);o.onended=()=>a.close()}catch{}
 }
 localStorage.radarNotified=JSON.stringify(done)
 const keep=JSON.parse(localStorage.radarAlerts||'[]').filter(a=>!allowed.has(a.id))
 alerts=alerts.slice(0,100)
 localStorage.radarAlerts=JSON.stringify([...alerts,...keep].sort((a,b)=>b.time-a.time).slice(0,100))
}
const img=(r,i=0)=>{const src=r.photos?.[i]||r.image;return /^(https:\/\/([a-z0-9-]+\.)*kufar\.by\/|\/api\/)/i.test(src)?`<img loading="lazy" src="${esc(src)}" alt="">`:'<span class="placeholder">Нет фото</span>'}
const deltaText=v=>v==null?'—':(v>0?'+':'')+v.toFixed(1).replace('.',',')+'%'
function marketBadge(r){
 const m=r.market
 if(!m)return '<small class="movement">Недостаточно истории</small>'
 const d=[30,7,90].find(k=>m.changes[k]!=null),v=m.changes[d]
 const label=Math.abs(v)<1?'⚪ Стабильно':v>0?'🟢 Рост':'🔴 Падение'
 return `<small class="movement">${label} · ${deltaText(v)} за ${d} дн.</small>`
}
function marketChart(r){
 const m=r.market
 if(!m)return '<p>Рынок · Недостаточно истории. Нужно минимум 3 аналога сегодня и 7, 30 или 90 дней назад.</p>'
 const values=m.curve.map(p=>p[1]),lo=Math.min(...values),hi=Math.max(...values)
 const pts=m.curve.map(([day,v])=>[34+252*(1-day/m.curve[0][0]),hi===lo?50:80-56*(v-lo)/(hi-lo),day,v])
 const color=m.shift<=-1?'#ff8795':m.shift>=1?'#6ee7b7':'#bccce0'
 const labels=pts.filter((p,i)=>!i||i===pts.length-1)
 return `<section class="market-chart"><strong>Цены предложений · BYN</strong> ${marketBadge(r)}
 <p>${[7,30,90].map(d=>d+' дн. '+deltaText(m.changes[d])).join(' &nbsp; · &nbsp; ')}</p>
 <svg role="img" aria-label="Медианы цен аналогов, BYN" viewBox="0 0 320 112" style="display:block;width:100%;max-width:520px">
 <path d="M34 24H286M34 52H286M34 80H286" stroke="currentColor" opacity=".16"/>
 <polyline fill="none" stroke="${color}" stroke-width="2.5" points="${pts.map(([x,y])=>x+','+y).join(' ')}"/>
 ${pts.map(([x,y,d,v])=>`<circle cx="${x}" cy="${y}" r="3" fill="${color}"><title>${d?d+' дн. назад':'Сегодня'} · ${money(v)}</title></circle>`).join('')}
 ${labels.map(([x,y,d,v])=>`<g font-size="11" text-anchor="middle" fill="currentColor"><text x="${x}" y="${y-9}">${fmt(v)}</text><text x="${x}" y="104">${d?'−'+d+' дн.':'Сегодня'}</text></g>`).join('')}</svg>
 <p>Прогноз рынка через 14 дней · <b>${money(m.forecast)}</b> (${deltaText(m.shift)})<br>
 Риск обесценивания · ${esc(m.risk)}<br>Сезонность · ${m.season==null?'нужно 2 года наблюдений':deltaText(m.season)+' за аналогичные 14 дней'}</p>
 <p>${num(r.d.forecast)?'Ваша оценка продажи': 'Быстрая продажа с поправкой на 14 дней'} · ${money(r.sale)}</p>
 <details><summary>Как рассчитан прогноз</summary><p>Сравниваем медианы цен предложений по дням наблюдения в аналитиках. Это оценка, сделки могут проходить по другим ценам. Берём половину медианного темпа за 14 дней. Если есть данные за два прошлых года, сезонное изменение получает вес 25%. Поправка ограничена ±15%. Риск высокий при снижении от 5%, умеренный от 1%. Изменение менее 1% считаем стабильным.</p></details></section>`
}
const badge=r=>r.score!=null?`<b class="score">${r.score}/100</b>`:'<small>Нет оценки</small>'
const figures=r=>`<div class="figures"><span>Рынок <b>${fmt(r.median)}</b></span><span>Прибыль <b class="${r.gain<0?'red':'mint'}">${fmt(r.gain)}</b></span><span>ROI <b>${fmt(r.roi)}${r.roi==null?'':'%'}</b></span></div>`
function paintMetrics(card){
 const row=classicRows.get(card.dataset.id)
 let box=card.querySelector('.market-valuation')
 if(!row||profile!==scopeKey||!root.hidden){box?.remove();return}
 if(!box){
  box=document.createElement('div')
  box.className='market-valuation'
  card.querySelector('.price').after(box)
 }
 const html=badge(row)+figures(row)+retailInfo(row)+marketBadge(row)+explanation(row)
 if(box.innerHTML!==html)box.innerHTML=html
}
window.paintMarketMetrics=paintMetrics
function favoriteButton(r, detailed=false){
 const label=r.liked?'Открыть избранное':'Добавить в избранное'
 const caption=detailed?(r.liked?' В избранном':' В избранное'):''
 return `<button type="button" class="${r.liked?'on':''}" data-action="like" data-id="${esc(r.id)}" aria-label="${label}">👍${caption}</button>`
}
const offerChoices=window.kufarOfferChoices=Object.freeze(['Купил бы','Купил бы дешевле','Неинтересно','Ошибка определения товара','Завышена рыночная стоимость','Не хватает информации'])
function offerVotes(review){
 const selected=Array.isArray(review?.votes)?review.votes:[review?.vote]
 return offerChoices.filter(label=>selected.includes(label))
}
window.kufarOfferVotes=offerVotes
let offerQueue=[]
const decisions=['Выгодно','Под вопросом','Невыгодно']
function decisionText(review){
 return [review?.decision,...offerVotes(review)].filter(Boolean).join(' · ')
}
function catalogRow(el){
 const ad=el.catalogAd,id=el.dataset.id
 const row=classicRows.get(id)
 if(row&&scopeKey===profile&&!row.archived)return row
 return {id,title:ad.subject,text:ad.description,price:ad.price_byn,d:full?.records?.[id]||{},sources:ad.sources||[profile]}
}
window.catalogReview=el=>{
 if(el.catalogAd&&!el.querySelector('[data-deal-id]')&&profile!=='test')
  el.querySelector('.price')?.insertAdjacentHTML('beforebegin',dealBadge(el.dataset.id))
 if(!el.catalogAd||!/^\d+$/.test(el.dataset.id)||profile==='test')return
 let button=el.querySelector('.catalog-vote')
 if(!button){
  button=document.createElement('button')
  button.type='button'
  button.className='catalog-vote reset'
  button.onclick=e=>{
   e.stopPropagation()
   if(!full)return toast('Дождитесь загрузки оценок Радара',false)
   reviewOffer(catalogRow(button.closest('.card')),Array.from(document.querySelectorAll('#grid .catalog-vote'),b=>b.closest('.card').dataset.id),true)
  }
  el.querySelector('.price')?.after(button)
 }
 const vote=decisionText(full?.records?.[el.dataset.id]?.offerReview)
 button.textContent=vote?'✓ '+vote+' · Изменить':'Оценить предложение'
}
function offerButton(r){
 const vote=decisionText(r.d.offerReview)
 return btn('offerReview',vote?'✓ '+esc(vote)+' · Изменить':'Оценить предложение',r.id,'offer-review')
}
function reviewOffer(r,queue=offerQueue.slice(),catalog=false){
 const id=r.id,prior=r.d.offerReview
 const snapshot=prior?.snapshot||{verdict:r.score==null?null:!!r.hot,roi:r.roi,basis:r.basis,category:r.category,title:r.title,price:r.price,score:r.score,sale:r.sale,gain:r.gain,median:r.median,stamp:Date.now()}
 const dialog=document.createElement('dialog')
 dialog.id='offer-review'
 dialog.setAttribute('aria-labelledby','offer-title')
 dialog.innerHTML=`<form>
 <header><strong>Оценить предложение</strong><button type="button" aria-label="Закрыть">×</button></header>
 <h2 id="offer-title">${esc(r.title)}</h2>${dealBadge(id)}${link(id)}
 <p>При первой оценке · ${money(snapshot.price)} · ${esc(snapshot.score??'—')}/100<br>Прогноз ${money(snapshot.sale)} · прибыль ${money(snapshot.gain)}</p>
 <details><summary>Описание объявления</summary>${esc(r.text||'Нет описания')}</details>
 <p>Вывод ИИ · ${snapshot.verdict==null?'Нет оценки':snapshot.verdict?'Выгодно':'Невыгодно'}</p>
 <fieldset><legend>Ваша оценка</legend>${decisions.map(label=>`<label><input type="radio" name="decision" value="${label}" ${prior?.decision===label?'checked':''}>${label}</label>`).join('')}</fieldset>
 <fieldset><legend>Причины · можно выбрать несколько</legend>${offerChoices.map((v,i)=>`<label><input type="checkbox" name="vote" value="${i}" ${offerVotes(prior).includes(v)?'checked':''}>${v}</label>`).join('')}</fieldset>
 <label hidden>Желаемая цена, BYN<input type="number" min="0.01" step="0.01" name="desired"></label>
 <label>Комментарий для анализа<textarea name="comment" rows="3" maxlength="3000" placeholder="Что повлияло на решение?"></textarea></label>
 <div role="status"></div>
 <footer><button>Сохранить</button><button value="next">Сохранить и перейти к следующему</button></footer></form>`
 document.body.append(dialog)
 const f=dialog.querySelector('form'),{vote,desired,comment}=f.elements
 comment.value=prior?.comment||''
 desired.value=prior?.target??''
 function togglePrice(){
  vote[0].setCustomValidity(f.elements.decision.value||Array.from(vote).some(box=>box.checked)?'':'Выберите оценку или причину')
  const show=vote[1].checked
  desired.parentElement.hidden=desired.disabled=!show
  desired.required=show
  if(snapshot.price>0)desired.max=(snapshot.price-.01).toFixed(2)
 }
 f.onchange=togglePrice
 togglePrice()
 let pending=false
 f.querySelector('header button').onclick=()=>dialog.close()
 dialog.oncancel=e=>{if(pending)e.preventDefault()}
 dialog.onclose=()=>dialog.remove()
 f.onsubmit=async e=>{
  e.preventDefault()
  const votes=offerChoices.filter((_,i)=>vote[i].checked)
  const decision=f.elements.decision.value
  if(pending||(!decision&&!votes.length))return
  pending=true
  const next=e.submitter?.value==='next'
  const review={decision:decision||null,votes,comment:comment.value.trim(),target:desired.disabled?null:desired.valueAsNumber,snapshot,updated:Date.now()}
  f.inert=true
  try{
   if(catalog){
    const patch=await api('/api/catalog-review/'+id,{offerReview:review,title:r.title,ask:r.price,sources:r.sources})
    full.records[id]=patch
    if(records)records[id]=patch
    document.querySelectorAll('#grid .card[data-id]').forEach(window.catalogReview)
    if(document.getElementById('catalog-review')?.value)refresh(false,true)
   }else await update(id,{offerReview:review})
  }catch(error){
   pending=f.inert=false
   f.querySelector('[role=status]').textContent='Не сохранено · '+error.message
   return
  }
  dialog.close()
  dialog.remove()
  if(panel.open)panel.querySelectorAll('[data-action="offerReview"]').forEach(b=>{if(b.dataset.id===id)b.textContent='✓ '+decisionText(review)+' · Изменить'})
  if(!next)return
  const start=queue.indexOf(id)+1
  const pool=catalog?Array.from(document.querySelectorAll('#grid .card[data-id]')).filter(el=>el.catalogAd).map(catalogRow):rows
  const candidates=new Map(pool.filter(x=>x.id!==id&&!decisionText(x.d.offerReview)&&(catalog||visible(x))).map(x=>[x.id,x]))
  const item=queue.slice(start).concat(queue.slice(0,start)).map(uid=>candidates.get(uid)).find(Boolean)
  if(!item){toast('Все загруженные предложения оценены',true);return}
  if(catalog)return reviewOffer(item,queue,true)
  limit=Math.max(limit,offerQueue.indexOf(item.id)+1)
  if(panel.open)panel.close()
  if(root.querySelector('#items')){
   renderList()
   root.querySelector('[data-row="'+item.id+'"]')?.scrollIntoView({block:'center'})
  }
  reviewOffer(item,queue)
 }
 dialog.showModal()
}
function offLabel(r){
 return ['sold','removed','expired','absent'].includes(r.status)?'<span class="lot-off-label">Снято с продажи</span>':''
}
const photoPositions=new Map()
function photoNav(id,total,index){
 if(total<2)return ''
 const arrow=(action,label,path)=>`<button type="button" class="photo-step" data-action="${action}" data-id="${esc(id)}" aria-label="${label}"><svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg></button>`
 return arrow('prev','Предыдущее фото','M13 4L7 10l6 6')+arrow('next','Следующее фото','M7 4l6 6-6 6')+
  `<span class="photo-count" aria-live="polite">${index+1} / ${total}</span>`
}
function tile(r){
 const id=r.id
 const index=(photoPositions.get(id)||0)%(r.photos.length||1)
 const model=db.personal
 const limit=model?.active&&r.cap>0&&!r.manual.length&&!num(r.d.forecast)?r.cap*(model.rates[r.d.category||r.category||scopeKey]??model.ratio):null
 return `<article data-row="${id}" class="${offLabel(r)?'lot-withdrawn':''} ${!seen.has(id)?'new':''} ${r.hot?'hot':''} ${r.d.sent?'sent':''}" tabindex="0">
 <div class="visual">${btn('open',img(r,index),id,'photo')}<div class="rating">${badge(r)}</div>${dealBadge(id)}
 ${offLabel(r)}${photoNav(id,r.photos.length,index)}
 <div class="votes">${favoriteButton(r)}${btn('block','👎',id)}</div></div>
 <div class="bio">
  ${classTag(r)}
 <small title="Время по Минску">${esc(r.place||'Район не указан')} · ${age(r.posted)}</small>
 ${btn('open',esc(r.title),id,'title')}${window.lotURL(id)}
 <div class="price2"><strong>${money(r.price)}</strong> ${r.previous&&r.previous!==r.price?`<s>${fmt(r.previous)}</s>`:''}
 ${r.discount==null?'':`<em>${r.discount>=0?'−':'+'}${fmt(Math.abs(r.discount))}% к рынку</em>`}</div>
 ${figures(r)}${retailInfo(r)}
 ${explanation(r)}
 ${marketBadge(r)}
 <small>${esc(r.basis)} · ${r.manual.length||r.count||0} аналогов ${r.d.note?' · 💬':''}</small>
 <small class="flags">${esc([...r.risk,...r.urgent,...r.fav.map(x=>'👍 '+x),r.similar?'Похожее фото':''].filter(Boolean).slice(0,3).join(' · '))}</small>
 ${limit==null?'':'<p>Персональный выкуп · '+fmt(limit)+' BYN'+(r.price>limit?' · нужен торг':'')+'</p>'}
 <div class="actions">${repriceControl(r)}${offerButton(r)}${scopeKey?btn('excludeLot','Исключить',id):''}${btn('open','Разобрать',id,'primary')}${btn('datasetJSON','JSON для датасета',id)}${btn('write','Написать',id)}${btn('compare',selected.has(id)?'✓ Сравнить':'+ Сравнить',id)}${window.buyButton?.(id,scopeKey)||""}</div></div></article>`
}
function table(items,deal=false){
 return `<div class="scroll"><table><thead><tr>${(deal?['Лот','Этап','Затраты','Продажа','Прибыль','ROI','Дней']:['Лот','Цена','Рынок','Прибыль','ROI','Срок ≈','Балл','']).map(x=>`<th>${x}</th>`).join('')}</tr></thead><tbody>${items.map(r=>{
 const f=actual(r)
 return `<tr class="${offLabel(r)?'lot-withdrawn':''}" tabindex="0" data-row="${r.id}"><td>${offLabel(r)}${btn('open',esc(r.title),r.id,'title')}${dealBadge(r.id)} ${classTag(r)} ${retailInfo(r)} ${repriceControl(r)}${offerButton(r)}${!deal&&scopeKey?btn('excludeLot','Исключить',r.id):''}${btn('datasetJSON','JSON для датасета',r.id)} ${window.buyButton?.(r.id,scopeKey)||""}</td>${(deal?[esc(r.d.stage||stages[0]),fmt(f.total),fmt(num(r.d.sold)||null),fmt(f.gain),fmt(f.roi),fmt(f.length)]:[fmt(r.price),fmt(r.median),fmt(r.gain),fmt(r.roi),fmt(r.estimate.days),badge(r)+explanation(r),btn('compare',selected.has(r.id)?'✓':'+',r.id)]).map(x=>`<td>${x}</td>`).join('')}</tr>`
 }).join('')}</tbody></table></div>`
}
const metric=(title,val)=>`<div><small>${esc(title)}</small><strong>${esc(val)}</strong></div>`
const stats=items=>`<div class="stats">${items.map(x=>metric(...x)).join('')}</div>`
const historyGroup='В истории цен'
const unpricedGroup='Не удалось оценить'
const repricing=new Set()
function unpriced(r){return r.aiEligible&&r.valuation==='Невозможно оценить'}
function failedRows(r){return unpriced(r)&&classMatch(r)}
function repriceControl(r){
 if(!r.aiEligible||r.valuation==='Ручная оценка')return ''
 const reason=r.productClass==='replica'?'Реплика · цена оригинала исключена':
  r.refreshError?(r.retailQuery?'Не удалось обновить цену магазина':'Ошибка распознавания модели'):
  r.autoQuote?'Нет предложений точной модели':r.retailQuery?'Нет подтверждённой цены':'Точная модель не определена'
 const note=unpriced(r)&&r.pricing?.kind!=='part'?'<small class="valuation-reason">'+esc(reason)+'</small>':''
 // Manual recognition never overrides the pricing rules for parts and replicas.
 const busy=repricing.has(r.id)
 const label=busy?'Идёт переоценка':'Переоценить через ИИ вне очереди'
 return note+'<button type="button" class="reprice" data-action="reprice" data-id="'+esc(r.id)+'" title="'+label+'" aria-label="'+label+'" '+(busy?'disabled':'')+'><span aria-hidden="true">↻</span></button>'
}
function counters(active){
 const values=[['Выгодные','Выгодные',active.filter(r=>r.hot).length],
   ['Снижение цены','Снижение цены',active.filter(r=>r.cut>0).length],
   [unpricedGroup,unpricedGroup,rows.filter(failedRows).length]]
 return '<div class="stats">'+values.map(([label,key,value])=>
  `<button type="button" class="counter" data-action="counter" data-id="${key}" aria-pressed="${group===key}"><small>${label}</small><strong>${value}</strong></button>`
 ).join('')+'</div>'
}

async function renderHistory(){
 const host=$('#items'), snapshot=db
 const job=window.kBusy?.start(host,'Загружаем историю цен',{key:'history'})
 if(!snapshot.historyRequest){
  host.innerHTML=empty('Загружаем историю цен…')
  snapshot.historyRequest=api('/api/radar/history')
 }
 try{
  const history=(await snapshot.historyRequest).filter(([id])=>allowed.has(id))
  if(host!==$('#items')||group!==historyGroup)return
  if(snapshot!==db)return renderHistory()
  const filter=q.trim().toLowerCase()
  const items=history.filter(([uid,title])=>(uid+' '+title).toLowerCase().includes(filter))
  $('#found').textContent=items.length+' лотов · BYN'
  if(!items.length){host.innerHTML=empty(filter?'По запросу нет совпадений.':'Пока нет сохранённых цен.');return}
  host.innerHTML='<div class="scroll"><table class="price-history"><thead><tr><th>Объявление</th><th>Было</th><th>Последняя цена</th><th>Изменение</th><th>Цена записана</th></tr></thead><tbody>'+
    items.slice(0,limit).map(([uid,title,prev,price,stamp])=>{
      const delta=prev==null?null:price-prev
      return `<tr><td>${esc(title)}${dealBadge(uid)}<small>№ ${esc(uid)} · ${link(uid)}</small></td><td>${fmt(prev)}</td><td>${fmt(price)}</td><td class="${delta<0?'mint':delta>0?'red':''}">${delta>0?'+':''}${fmt(delta)}</td><td>${date(stamp)}</td></tr>`
    }).join('')+'</tbody></table></div>'+(limit<items.length?btn('more','Показать ещё'):'')
 }catch{
  delete snapshot.historyRequest
  if(host===$('#items')&&group===historyGroup)host.innerHTML=empty('Не удалось загрузить историю цен. Нажмите «Обновить».')
  if(host===$('#items')&&group===historyGroup)job?.fail('Не удалось загрузить историю',renderHistory)
 }finally{job?.finish()}
}
const empty=t=>`<div class="blank">${esc(t)}</div>`
const options=(items,selected)=>items.map(v=>`<option ${v===selected?'selected':''}>${esc(v)}</option>`).join('')
function draw(){
 const active=rows.filter(visible), compare=rows.filter(r=>selected.has(r.id)&&visible(r)),deals=rows.filter(r=>r.d.stage)
 const catalogButton='<button data-action="catalog" class="open-catalog">☰ Каталоги</button>'
 const reloadButton=btn('reload','↻ Обновить')
 const bar=tab==='Радар'?'':`<div class="bar">${catalogButton}<h1>${esc(tab)}</h1>
 ${btn('classic','← К объявлениям')}${reloadButton}</div>`
 root.innerHTML=`<main>${bar}<div id="contents"></div></main>`
 const out=$('#contents')
 const search=$('#query2')
 search.hidden=root.hidden||tab!=='Радар'
 if(search.value!==q)search.value=q
 search.placeholder='Поиск по названию, месту или ID'
 const progress=db.valuationProgress
 if(tab==='Радар'&&progress){
  const summary=document.createElement('small')
  summary.textContent='ИИ · Для покупки и снятые менее 72 ч назад · Обработано '+(progress.processed??(progress.total-progress.left))+' из '+progress.total+' · Успешно оценено '+(progress.done??(progress.total-progress.left))+' из '+progress.total+' · Осталось '+progress.left+' · Невозможно оценить '+progress.unpriced+' · Вручную '+(progress.manual||0)+' · Обновление цен '+(progress.refreshing||0)+' · Ошибок '+progress.errors+(progress.left?(progress.minutes==null?' · Замер скорости':' · ≈ '+Math.max(1,progress.minutes)+' мин'):'')
  summary.className='valuation-progress'
  out.before(summary)
 }
 if(tab==='Радар'){
 if(!progress)out.parentElement.style.gridTemplateRows='minmax(0,1fr)'
 out.innerHTML=counters(active.filter(classMatch))+
 `<div class="pills">${groups.map(g=>btn('group',esc(g),g,g===group?'active':'')).join('')}</div>
 <div class="toolbar">${catalogButton}<small id="found"></small><details class="class-picker">${classMenu()}</details><div class="sort-controls"><select id="sort2" aria-label="Сортировка">${options(Object.keys(sortModes),order)}</select>
 <button type="button" id="reverse-sort"></button></div>
 ${['Карточки','Таблица','Компактно'].map(v=>btn('view',v,v,v===view?'active':'')).join('')}${reloadButton}</div><section id="items"></section>`
 $('#query2').oninput=e=>{q=e.target.value;limit=40;renderList()}
 bindClasses()
 const direction=$('#reverse-sort'),sort=$('#sort2')
 function syncDirection(){
  const mode=sortModes[order]
  direction.title=mode[reverseOrder?2:1]+'. Нажмите, чтобы изменить порядок'
  direction.setAttribute('aria-label',direction.title)
  direction.setAttribute('aria-pressed',String(reverseOrder))
  direction.textContent=reverseOrder?'↑':'↓'
 }
 function applySort(){
  localStorage.radarOrder=order
  localStorage.radarReverse=reverseOrder?'1':'0'
  syncDirection()
  limit=40
  renderList()
 }
 syncDirection()
 sort.onchange=()=>{
  order=sort.value
  reverseOrder=['По цене','По удалённости'].includes(order)
  applySort()
 }
 direction.onclick=()=>{
  reverseOrder=!reverseOrder
  applySort()
 }
 if(group===historyGroup){
  $('#query2').placeholder='Поиск по названию или ID в истории'
  for(const el of out.querySelectorAll('.class-picker,.sort-controls,[data-action="view"]'))el.hidden=true
 }
 renderList()
 }else if(tab==='Сравнение')out.innerHTML=compare.length?`${table(compare)}<p>Для расчёта цены конкретного лота выберите сопоставимые товары по модели, состоянию и комплекту.</p>`+compare.map(r=>`<div class="line">${esc(r.title)} ${btn('use','Остальные как аналоги',r.id)}${btn('compare','Убрать',r.id)}</div>`).join(''):empty('Отметьте «+ Сравнить» на карточках Радара.')
 else if(tab==='Мои сделки')out.innerHTML=stats(finance(deals))+`<div class="pills">${stages.map(s=>btn('stage',`${s} · ${deals.filter(r=>r.d.stage===s).length}`,s)).join('')}${btn('stage','Все')}</div><div id="deals">${deals.length?table(deals,true):empty('Откройте лот и укажите этап сделки.')}</div>`
 else if(tab==='Отчёты')out.innerHTML=report(deals)
 else if(tab==='Предпочтения')out.innerHTML=preferences()
 else if(tab==='Карта')out.innerHTML=mapView(active)
 else out.innerHTML=alerts.map(a=>btn('open',`<small>${date(a.time)}</small><span class="alert-message">${esc(a.msg)}${dealBadge(a.id)}</span><span class="alert-open">Открыть</span>`,a.id,'line alert-row')).join('')||empty('Событий пока нет. Пороги задаются в параметрах.')
}
$('#ai-toggle').onclick=e=>{
 const box=$('#ai-readout')
 box.hidden=!box.hidden
 e.currentTarget.setAttribute('aria-expanded',String(!box.hidden))
}
function renderList(){
 for(const el of root.querySelectorAll('.counter'))el.setAttribute('aria-pressed',String(group===el.dataset.id))
 if(group===historyGroup)return renderHistory()
 const reviewed=new Set()
 const review=$('#catalog-review')?.value
 const list=rows.filter(r=>(group===unpricedGroup?failedRows(r):visible(r)&&classMatch(r)&&r.tags.includes(group))&&(!review||!!decisionText(r.d.offerReview)===(review==="rated"))&&[r.title,r.place,r.id].join(' ').toLowerCase().includes(q.trim().toLowerCase()))
 for(const r of list)if(decisionText(r.d.offerReview))reviewed.add(r.id)
 const waiting=list.length-reviewed.size
 ranked(list,order,reverseOrder)
 $('#found').textContent=list.length+' лотов · BYN · С оценкой: '+reviewed.size+' · Без оценки: '+waiting
 $('#found').title='Счётчики учитывают оценённые лоты и все остальные предложения в текущей выдаче'
 offerQueue=list.map(x=>x.id)
 const page=list.slice(0,limit)
 root.dataset.loaded=page.length
 $('#items').innerHTML=(!page.length?empty('Совпадений нет. Измените условия или запустите поиск в разделе «Фильтры и аналитика».'):view==='Таблица'?table(page):`<div class="tiles ${view==='Компактно'?'compact':''}">${page.map(tile).join('')}</div>`)+(limit<list.length?btn('more','Показать ещё'):'')
}
function actual(r){
 const d=r.d,total=num(d.purchase)?num(d.purchase)+r.cost:null
 const gain=total&&d.stage==='Продано'&&num(d.sold)?num(d.sold)-total:null
 return {total,gain,roi:gain==null?null:100*gain/total,length:d.bought&&d.closed?(Date.parse(d.closed)-Date.parse(d.bought))/86400000:null}
}
function finance(deals){
 const tied=deals.filter(r=>['Куплено','Подготовка','На продаже'].includes(r.d.stage)).reduce((s,r)=>s+num(actual(r).total),0)
 return [['Вложено',money(tied)],['Остаток бюджета',opts.budget?money(opts.budget-tied):'—'],['Прибыль по сделкам',money(deals.reduce((s,r)=>s+num(actual(r).gain),0))]]
}
function report(deals){
 const mean=xs=>{const a=xs.filter(x=>x!=null);return a.length?fmt(a.reduce((a,b)=>a+b)/a.length):'—'}
 const sold=deals.filter(r=>actual(r).gain!=null)
 const grouping=(key,items)=>{
 const map=new Map()
 for(const r of items){const k=key(r)||'Без отметки';if(!map.has(k))map.set(k,[]);map.get(k).push(r)}
 return `<table><tr><th>Группа</th><th>Лотов</th><th>Цена ср.</th><th>Продано</th><th>Прибыль ср.</th><th>ROI %</th><th>Дней</th><th>BYN/день</th></tr>${[...map].map(([k,a])=>{
 const f=a.filter(r=>sold.includes(r)).map(actual)
 return `<tr><td>${esc(k)}</td><td>${a.length}</td><td>${mean(a.map(r=>r.price))}</td><td>${f.length}</td><td>${mean(f.map(x=>x.gain))}</td><td>${mean(f.map(x=>x.roi))}</td><td>${mean(f.map(x=>x.length))}</td><td>${mean(f.map(x=>x.length!=null?x.gain/Math.max(1,x.length):null))}</td></tr>`
 }).join('')}</table>`}
 return stats(finance(deals))+`<p>Средняя абсолютная ошибка прогноза продажи · ${mean(sold.filter(r=>r.d.initial).map(r=>Math.abs(r.d.initial-r.d.sold)))} BYN</p>`+
 [['Категории',r=>r.d.category||r.category],['Бренды',r=>r.d.brand],['Модели',r=>r.d.model],['Месяц продажи',r=>r.d.closed?.slice(0,7)],['Регион',r=>r.place],['Час публикации · Минск',r=>r.posted?new Date((r.posted+10800)*1000).getUTCHours()+' ч':''],['Первый фильтр',r=>names[r.sources[0]]||r.d.source]].map(([label,key])=>`<details><summary>${label}</summary><div class="scroll">${grouping(key,rows)}</div></details>`).join('')
}
function field(label,key,d,type='number'){
 return `<label>${label}<input name="${key}" type="${type}" ${type==='number'?'min="0" step="any"':''} value="${esc(d[key])}"></label>`
}
const fields=(list,d)=>list.map(args=>field(args[0],args[1],d,args[2])).join('')
function settings(){
 return `<form id="settings2"><p>${scopeKey?'Настройки для «'+esc(scopeTitle)+'» '+btn('inherit','Вернуть общие'):'Общие параметры'}</p><p>Аналитика и архив · ${((db.storageBytes||0)/1e9).toFixed(2)} ГБ · все фото без уменьшения и срока хранения</p><h2>Порог выгодности и уведомления</h2><div class="fields2">${fields([['Цель прибыли, BYN','profit'],['Доп. расходы, BYN','cost'],['Минимальный ROI, %','roi'],['Минимальный балл','threshold'],['Снижение цены от, %','discount'],['Макс. закупка, 0 без лимита','maxBuy'],['Радиус, км','radius'],['Стоимость км, BYN','kmCost'],['Бюджет, BYN','budget']],opts)}</div>
 <h2>Скидка от цены нового, %</h2><p>Если нет оценки Kufar, берём минимальную цену точной модели. Неполный комплект добавляет 10 процентных пунктов. При неизвестном состоянии применяем скидку для удовлетворительного.</p>
 <div class="fields2">${retailLabels.map((s,i)=>`<label>${s}<input type="number" name="retail${i}" required min="0" max="99" value="${esc(rates(opts)[i])}"></label>`).join('')}</div>
 ${['sound','repeat'].map((k,i)=>`<label><input type="checkbox" name="${k}" ${opts[k]?'checked':''}> ${i?'Уведомления о похожих фотографиях':'Звуковой сигнал'}</label>`).join('')}
 ${field('Ollama · имя локальной модели для разбора по кнопке','localModel',opts,'text')}
 <h2>Вес факторов рейтинга</h2><p>Пустая категория задаёт общие веса. Для отдельной категории введите её название из сделки. Пропущенные факторы исключаются из расчёта.</p>
 <div class="fields2">${field('Категория','scope',{},'text')}${['Скидка','Прибыль','Скорость','Состояние','Риски','Расстояние'].map((t,i)=>field(t,'w'+i,{['w'+i]:opts.weight[i]})).join('')}</div>
 <p>${Object.keys(opts.categories||{}).map(k=>esc(k)+' · '+opts.categories[k].join(' / ')).join('<br>')}</p>
 <button class="primary">Сохранить параметры</button></form>
 <p>Рыночный ориентир рассчитан по объявлениям за 90 дней с совпадением чисел и близким названием. Проверяйте состояние и комплектность. Быстрая цена — нижний квартиль предложений. Сделка может пройти по другой цене. Срок выводится по трём и более подтверждённым продажам.</p>
 <p>Ежедневные локальные копии баз, фильтров и структуры папок хранятся в backups до 7 дней.</p>`
}
function preferences(){
 const neg=frequencies(Object.values(db.blocked))
 return `<h2>Часто встречается в избранном</h2><p>Сортировка «Личные интересы» сравнивает слова в названиях с избранным и ЧС. Нажмите на слово для поиска.</p><div class="pills">${frequent.map(([w,n])=>btn('search',esc(w)+' · '+n,w)).join('')||'Пока мало примеров'}</div>
 <h2>Предложения из ЧС</h2><p>Нажмите на слово для исключения из Радара. Фильтры мониторинга не меняются.</p>${neg.map(([w,n])=>btn('term',esc(w)+' · '+n,w)).join('')||'Пока мало примеров'}
 <h2>Исключения</h2>${opts.terms.map(w=>btn('term','× '+esc(w),w)).join('')}${opts.blocked.map(s=>btn('seller','× Продавец '+esc(s),s)).join('')}
 <p>Скрыто в Радаре · ${suppressed.length}</p>${Object.entries(db.blocked).map(([id,t])=>`<div class="line">${esc(t)} <small>${esc(records[id]?.reason||'Причина не указана')}</small></div>`).join('')}`
}
function mapView(active){
 const points=active.filter(r=>r.d.lat&&r.d.lon).sort((a,b)=>num(a.d.km)-num(b.d.km))
 const dist=(a,b)=>6371*2*Math.asin(Math.sqrt(Math.sin((a.d.lat-b.d.lat)*Math.PI/360)**2+Math.cos(a.d.lat*Math.PI/180)*Math.cos(b.d.lat*Math.PI/180)*Math.sin((a.d.lon-b.d.lon)*Math.PI/360)**2))
 let route=0
 for(let i=1;i<points.length;i++){
 const a=points[i-1]
 let j=i
 for(let k=i+1;k<points.length;k++)if(dist(a,points[k])<dist(a,points[j]))j=k
 ;[points[i],points[j]]=[points[j],points[i]]
 route+=dist(a,points[i])
 }
 if(!points.length)return empty('Для карты введите широту и долготу в карточке лота. Координаты хранятся локально.')
 const xs=points.map(r=>num(r.d.lon)),ys=points.map(r=>num(r.d.lat))
 const x=Math.min(...xs),y=Math.min(...ys),scale=Math.max(.001,(Math.max(...xs)-x)*.6,Math.max(...ys)-y)
 return `<h2>Карта закупок · схема координат</h2><p>Между точками по прямой · ${fmt(route)} км. Порядок от ближайшей точки к следующей. Север сверху. Точки по введённым координатам, без передачи местоположения.</p><div class="map">${points.map((r,i)=>`<div style="left:${5+90*(xs[i]-x)*.6/scale}%;bottom:${5+90*(ys[i]-y)/scale}%">${btn('open',i+1,r.id,'primary')}</div>`).join('')}</div>`+points.map((r,i)=>btn('open',(i+1)+' · '+esc(r.title)+dealBadge(r.id),r.id)).join('')
}
const mlCall=body=>api('/api/ml/control',body,'POST')
function mlStatus(m,init=false){
 if(!m?.settings)return
 if(init)for(const [k,v] of Object.entries(m.settings)){
   const el=$('#ml-'+k)
   if(el)el[el.type==='checkbox'?'checked':'value']=v
 }
 if(init)loadControls()
 const s=m.status||{}
 $('#ml-state').textContent=[s.message||'Запуск обработчика',s.model,'Сравнено '+m.ready+' из '+m.count,'Разобрано моделью '+m.parsed,m.queue&&('Готово через резерв '+m.queue.reserve+' · осталось '+m.queue.remaining),'Поправок пользователя '+m.labels].filter(Boolean).join(' · ')
 const rt=s.runtime
 if(rt?.at && Date.now()/1000-rt.at<90){
  const g=rt.gpu, seconds=Math.min(rt.elapsed,3600)
  const speed=m=>rt.elapsed>0?Math.round(rt.counts[m]*3600/Math.min(rt.elapsed,m*60)):'—'
  const hours=rt.counts[60] && m.queue?m.queue.remaining*seconds/rt.counts[60]/3600:null
  const totalGen=Object.values(rt.timings||{}).reduce((sum,t)=>sum+t.seconds,0)
  const rate=(t,m)=>rt.elapsed && t.counts?Math.round(t.counts[m]*3600/Math.min(rt.elapsed,m*60)):'—'
  const lines=[
    totalGen>0 && 'Доля GPU во времени генерации LoRA — '+Math.round(100*(rt.timings.GPU?.seconds||0)/totalGen)+'%',
    'LoRA '+(rt.device||'в ожидании')+' · переключений '+rt.switches,
    ...Object.entries(rt.timings||{}).filter(([,t])=>t.rows||t.errors||t.saved).flatMap(([dev,t])=>[
      dev+' · сохранено '+(t.saved||0)+' · за 15 / 60 мин — '+rate(t,15)+' / '+rate(t,60)+' лотов/ч',
      dev+' · пик ОЗУ '+(t.peak||0)+' ГиБ · ошибок '+(t.errors||0)+' · повторов '+(t.retries||0)+
      ' · загрузка при последнем переходе '+(t.switch||0)+' с',
      dev+' с запуска · '+t.batches+' пак. · '+t.rows+' попыток · генерация '+t.seconds+' с ('+
      (t.seconds/Math.max(1,t.rows)).toFixed(2)+' с/попытку) · загрузка '+t.load+' с · прервано '+t.stopped]),
    ...(rt.reservations||[]).map(r=>'Приоритет GPU — '+r.model+(r.pid?' (PID '+r.pid+')':'')+' · '+r.seconds+' с · LoRA уступает GPU'),
    rt.reason && 'Устройство LoRA · '+rt.reason,
    'CPU '+rt.cpu+'% · ОЗУ '+rt.ram+' / '+rt.total+' ГиБ · обработчик '+rt.worker+' ГиБ',
    g?.total?'GPU '+g.gpu+'% · VRAM '+(g.total-g.free)+' / '+g.total+' МиБ':'Нет показаний GPU',
    'Скорость за 15 / 60 мин — '+speed(15)+' / '+speed(60)+' уникальных лотов в час',
    seconds<3600 && 'Наблюдение с запуска '+Math.floor(seconds/60)+' мин',
    m.queue && (hours && seconds>=300?'Осталось ≈ '+Math.ceil(hours*10)/10+' ч без новых лотов':m.queue.remaining?'Недостаточно данных для прогноза':'Очередь обработана')
  ]
  for(const line of lines.filter(Boolean)){
    const row=document.createElement('div')
    row.textContent=line
    $('#ml-state').append(row)
  }
 }
 const names={'17010':'Телефоны','16040':'Ноутбуки','16010':'Компьютеры','14010':'Инструмент'}
 $('#ml-eval').innerHTML=Object.entries(m.evaluation||{}).map(([k,v])=>`<p>${esc(names[k]||k||'Прочее')} · ${v.failed?'Модель недоступна':v.n+' лотов · медианная ошибка по ценам объявлений '+v.error+'% (базовая '+v.base+'%) · '+(v.used?'поправки включены':'поправки отключены')+(v.sales?' · по сделкам '+v.realError+'% ('+v.sales+')':'')}</p>`).join('')
}
function loadControls(){
 const mode=$('#ml-loraDevice'), gpu=$('#ml-gpu'), threads=$('#ml-loraThreads')
 const update=()=>{
  threads.disabled=mode.value==='gpu'
  $('#ml-load-note').textContent=mode.value==='gpu'
   ? (gpu.checked?'При занятой видеокарте LoRA ждёт.':'Видеокарта запрещена. LoRA будет ждать включения GPU.')
   : mode.value==='cpu'||!gpu.checked?'LoRA использует только процессор.':'При занятой видеокарте LoRA переходит на процессор.'
 }
 mode.onchange=update
 gpu.onchange=update
 update()
}
const mlPanel=$('#ml-settings')
let mlTimer
mlPanel.ontoggle=async()=>{
 clearInterval(mlTimer)
 if(!mlPanel.open)return
 const refresh=async init=>{
  const task=init?window.kBusy?.start(mlPanel,'Загружаем параметры ИИ'):null
  try{mlStatus(await mlCall({op:'status'}),init)}catch(e){$('#ml-state').textContent=e.message;task?.fail(e.message,()=>refresh(true))}finally{task?.finish()}
 }
 mlTimer=setInterval(()=>{if(mlPanel.closest('dialog').open)refresh(false)},10000)
 await refresh(true)
}
mlPanel.onclick=async e=>{
 const b=e.target.closest('button[data-ml]')
 if(!b)return
 const op=b.dataset.ml
 if(op==='reset'&&!confirm('Удалить все исправления и отзывы ИИ и пересчитать оценки? Объявления сохранятся.'))return
 if(op==='import')return $('#ml-file').click()
 const body={op}
 if(op==='settings'){
  const memory=$('#ml-memory')
  if(!memory.reportValidity())return
  body.settings={memory:Number(memory.value),mode:$('#ml-mode').value,
    loraDevice:$('#ml-loraDevice').value,loraThreads:Number($('#ml-loraThreads').value)}
  for(const k of ['enabled','learn','gpu','backlog'])body.settings[k]=$('#ml-'+k).checked
 }
 b.disabled=true
 const task=window.kBusy?.start(mlPanel,'Обновляем параметры ИИ',{button:b})
 try{
  const result=await mlCall(body)
  if(op==='export'){
    const a=document.createElement('a')
    a.href=URL.createObjectURL(new Blob([JSON.stringify(result)],{type:'application/json'}))
    a.download='kufar-training.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000)
  }else{mlStatus(result,true);await load(true)}
 }catch(err){$('#ml-state').textContent=err.message}finally{task?.finish();b.disabled=false}
}
$('#ml-file').onchange=async e=>{
 try{
  const f=e.target.files[0]
  if(!f)return
  if(f.size>10000000)throw Error('Файл больше 10 МБ')
  const {version,labels}=JSON.parse(await f.text())
  if(confirm('Объединить исправления с файла и заменить совпадающие?'))mlStatus(await mlCall({op:'import',version,labels}),true)
 }catch(err){$('#ml-state').textContent=err.message}finally{e.target.value=''}
}
function mlLabel(k){
 const labels={condition:'состояние',phones_brand:'бренд',phones_model:'модель',phablet_phones_memory:'память',phablet_phones_os:'система',computers_laptop_processor:'процессор',computer_equipment_laptops_ram:'ОЗУ',computers_laptop_hdd_volume:'объём диска',computers_laptop_hdd_type:'тип диска',computers_laptop_diagonal:'диагональ',computers_laptop_resolution:'разрешение',computers_laptop_videocard:'видеокарта',computers_laptop_os:'система',computers_display_matrix_type:'матрица',computers_ram_type:'тип памяти',computers_laptop_battery_life:'автономность',repair_tools:'тип инструмента'}
 return Object.hasOwn(labels,k)?labels[k]:k.replaceAll('_',' ')
}
function factoryUI(){
 const dialog=$('#factory')
 if(!dialog)return
 const browse=$('#factory-browse'),form=$('#factory-form'),list=$('#factory-list')
 const query=$('#factory-query'),mode=$('#factory-mode'),error=$('#factory-error')
 let data,current
 const auto=$('#factory-auto'),nav=$('#factory-nav'),status=$('#factory-status')
 const tabs=['Все модели','Неизвестные','На проверке','Противоречия','История пополнения','Настройки','Производители']
 const states={queued:'В очереди',working:'Поиск',missing:'Не найдено',retry:'Повтор',review:'На проверке',conflict:'Противоречие',added:'Добавлено',manual:'Сохранено вручную',unsupported:'Нет источника',dismissed:'Пропущено'}
 const when=t=>t?new Date(t*1000).toLocaleString('ru-RU'):''
 let tab=0
 function node(parent,tag,text){
  const n=document.createElement(tag)
  n.textContent=text
  parent.append(n)
  return n
 }
 function action(parent,label,fn){
  const b=node(parent,'button',label)
  b.type='button'
  b.onclick=async()=>{
   b.disabled=true
   error.textContent=''
   try{await fn()}catch(e){error.textContent=e.message}
   finally{b.disabled=false}
  }
  return b
 }
 function link(parent,url,label){
  if(!/^https?:[/][/]/i.test(url))return
  const a=node(parent,'a',label)
  a.href=url
  a.target='_blank'
  a.rel='noopener noreferrer'
 }
 async function control(op,values={}){
  await api('/api/factory-auto',{op,...values})
  await refresh()
 }
 function optionsUI(settings){
  const box=node(auto,'section','')
  const grid=node(box,'div','')
  grid.className='factory-grid'
  const controls={}
  for(const [k,name] of Object.entries({start:'С часа (0–23)',end:'До часа (1–24)',interval:'Интервал, сек (от 10)',threads:'Потоки ИИ (1–4)',manufacturer:'Сайты производителей',manuals:'Инструкции PDF',dealer:'Дилеры',independent:'Независимые каталоги',ai:'Локальная модель Ollama',gpu:'Разрешить ИИ одну GPU'})){
   const input=node(node(grid,'label',name),'input','')
   const v=settings[k]
   input.type=typeof v==='boolean'?'checkbox':typeof v==='number'?'number':'text'
   if(input.type==='checkbox')input.checked=v
   else input.value=v
   controls[k]=input
  }
  node(box,'p','Встроены страницы Makita (Индия и Новая Зеландия), каталог DeWalt и PDF STIHL 2023. Одно задание за раз. Пустое имя модели отключает ИИ. Поиск передаёт сайту индекс модели. ИИ получает только текст документа локально.')
  const sources=node(node(box,'label','Дополнительные источники, по одному в строке'),'textarea','')
  sources.value=settings.sources.map(s=>[s.brand,s.kind,s.url].join(' | ')).join(String.fromCharCode(10))
  sources.placeholder='Бренд | dealer | https://example.org/products/{model}'
  node(box,'small','Типы manufacturer, manuals, dealer, independent. В адресе {model} заменяется индексом без пробелов, {MODEL} — заглавными буквами. Используйте публичные страницы с характеристиками или JSON с brand, model и facts. Автосохранение также поддерживает точные Product JSON-LD на доверенных доменах. Остальное проверяется вручную.')
  function saveSettings(enabled){
   const next={enabled}
   for(const [k,n] of Object.entries(controls))next[k]=n.type==='checkbox'?n.checked:n.type==='number'?Number(n.value):n.value.trim()
   next.sources=sources.value.split(String.fromCharCode(10)).filter(v=>v.trim()).map(line=>{
    const [brand,kind,url]=line.split('|').map(v=>v.trim())
    return {brand,kind,url}
   })
   return control('settings',{settings:next})
  }
  action(box,'Сохранить настройки',()=>saveSettings(settings.enabled))
  action(box,'Запустить',()=>saveSettings(true))
  action(box,'Остановить',()=>control('settings',{settings:{...settings,enabled:false}}))
  action(box,'Обновить очередь',()=>control('scan'))
 }
 function brandsUI(rows){
  const found=rows.filter(x=>compact([x.name,...x.aliases].join(' ')).includes(compact(query.value)))
  node(auto,'p','Марок: '+found.length+' · Откройте марку для настройки источников')
  for(const x of found){
   const box=node(auto,'details','')
   node(box,'summary',x.name+' · моделей '+x.count+' · объявлений '+x.hits+' · без модели в справочнике '+x.unknown+(x.enabled?'':' · остановлено')+(x.site?'':' · нужен сайт'))
   box.ontoggle=()=>{
    if(!box.open||box.children.length>1)return
    node(box,'p',[when(x.stamp),x.note].filter(Boolean).join(' · '))
    if(x.candidate)link(box,x.candidate,'Кандидат · '+x.candidate)
    const grid=node(box,'div','')
    grid.className='factory-grid'
    function field(label,value){
     const n=node(node(grid,'label',label),'input','')
     if(typeof value==='boolean'){n.type='checkbox';n.checked=value}
     else n.value=value
     return n
    }
    const enabled=field('Пополнять автоматически',x.enabled)
    const aliases=field('Варианты через запятую',x.aliases.join(', '))
    const site=field('Официальный сайт',x.site||x.candidate)
    const verified=field('Официальный домен проверен',!!x.site)
    site.oninput=()=>{verified.checked=false}
    const feed=field('Каталог Product JSON-LD',x.feed)
    const manual=field('Инструкция, можно с {model}',x.manual)
    const categories=node(box,'details','')
    node(categories,'summary','Категории · без отметок разрешены все')
    const choices=Object.keys(data.fields).map(k=>{
     const n=node(node(categories,'label',k+' '),'input','')
     n.type='checkbox';n.checked=x.categories.includes(k)
     return [k,n]
    })
    action(box,'Сохранить производителя',()=>control('brand',{key:x.key,enabled:enabled.checked,
     aliases:aliases.value.split(',').map(a=>a.trim()).filter(Boolean),site:site.value.trim(),
     verified:verified.checked,feed:feed.value.trim(),manual:manual.value.trim(),
     categories:choices.filter(([,n])=>n.checked).map(([k])=>k)}))
   }
  }
 }
 function autoUI(){
  if(!data.auto||!auto)return
  const {jobs,history,settings}=data.auto
  const sel=tab===4?history:jobs.filter(x=>tab===2?x.state==='review':tab===3?x.state==='conflict':true)
  nav.replaceChildren()
  tabs.forEach((name,i)=>action(nav,name,()=>{
   tab=i
   query.value=''
   mode.value=i===1?'unknown':'all'
   render()
  }).setAttribute('aria-pressed',String(tab===i)))
  status.textContent=(settings.enabled?'Автопоиск включён':'Автопоиск остановлен')+' · В очереди '+jobs.filter(j=>['queued','working','retry'].includes(j.state)).length+' · В справочнике '+data.items.length
  action(status,'Обновить',refresh)
  mode.hidden=true
  list.hidden=tab!==0
  query.parentElement.hidden=tab===5
  query.parentElement.style.display=tab===5?'none':''
  auto.hidden=tab===0
  auto.replaceChildren()
  if(tab===0)return
  if(tab===5)return optionsUI(settings)
  if(tab===6)return brandsUI(data.auto.brands||[])
  const filtered=sel.filter(x=>compact([x.brand,x.model,x.category,states[x.state]].join(' ')).includes(compact(query.value)))
  if(!filtered.length)node(auto,'p','Нет записей. Список обновляется каждые 15 минут.')
  let cursor=0
  function page(){
   for(const x of filtered.slice(cursor,cursor+50)){
    const row=node(auto,'section','')
    node(row,'strong',[x.brand,x.model].join(' ').toUpperCase()+' · '+states[x.state])
    node(row,'small',[x.count?'Объявлений '+x.count:when(x.stamp),x.category,x.reason,x.due&&x.state!=='working'?'Следующая попытка '+when(x.due):''].filter(Boolean).join(' · '))
    for(const doc of x.docs){
     const line=node(row,'p','')
     link(line,doc.url,doc.kind+' · '+new URL(doc.url).hostname)
     node(line,'small',Object.entries(doc.facts).map(([k,v])=>k+' '+v).join(', ')+' · '+doc.detail)
    }
    if(tab===4)continue
    const id={brand:x.brand,model:x.model}
    action(row,'Проверить и добавить',()=>{
     const facts={}
     for(const doc of x.docs)Object.assign(facts,doc.facts)
     edit({...id,model:x.model.toUpperCase(),category:x.category,facts:x.state==='conflict'?{}:facts,url:x.state==='conflict'?'':x.docs[0]?.url})
    })
    if(x.category&&x.brand&&!x.reason.startsWith('Уточните')){
     action(row,'В очередь',()=>control('retry',id))
     action(row,'Пропустить',()=>control('dismiss',id))
    }
   }
   cursor+=50
   if(cursor<filtered.length){
    const more=action(auto,'Показать ещё',()=>{more.remove();page()})
   }
  }
  page()
 }

 const compact=v=>v.toLowerCase().replace(/\s/g,'')
 function render(){
  autoUI()
  if(data.auto&&tab!==0)return
  const unknown=mode.value==='unknown'
  const items=unknown?data.unknown:data.items
  const hits=items.filter(x=>compact([x.brand,x.model,x.category,...(x.aliases||[])].join(' ')).includes(compact(query.value)))
  list.replaceChildren()
  if(!hits.length)list.textContent='Нет совпадений'
  for(const x of hits){
   const b=document.createElement('button')
   b.type='button'
   b.textContent=[x.brand,x.model].join(' ')+' · '+(unknown?'объявлений '+x.count:x.category)
   b.onclick=()=>edit(x)
   list.append(b)
  }
 }
 function back(){
  error.textContent=''
  form.hidden=true
  browse.hidden=false
  render()
 }
 function edit(x){
  current=x
  browse.hidden=true
  form.hidden=false
  error.textContent=''
  const fields=$('#factory-fields')
  $('#factory-proof')?.remove()
  if(x.verifiedAt){
   const proof=document.createElement('p')
   proof.id='factory-proof'
   proof.textContent='Проверено '+when(x.verifiedAt)
   fields.before(proof)
   for(const [key,url] of Object.entries(x.fieldUrls||{}))link(proof,url,' · '+key)
  }
  fields.innerHTML='<label>Бренд<input required name="brand" maxlength="80"></label><label>Модель<input required name="model" maxlength="80"></label>'+
   '<label>Варианты через запятую<input name="aliases"></label><label>Шаблон<select required name="category"><option value="">Выберите категорию</option>'+
   Object.keys(data.fields).map(k=>'<option>'+esc(k)+'</option>').join('')+'</select></label>'+
   '<label style="grid-column:1/-1">Документ производителя<input type="url" name="url" required></label>'
  const el=form.elements
  for(const k of ['brand','model','category','url'])el[k].value=x[k]||''
  el.aliases.value=(x.aliases||[]).join(', ')
  function parameters(){
   fields.querySelectorAll('[data-spec]').forEach(n=>n.remove())
   for(const k of data.fields[el.category.value]||[]){
    const label=document.createElement('label')
    label.dataset.spec=k
    label.textContent=k
    const input=document.createElement('input')
    input.name=k
    input.maxLength=80
    input.value=x.facts?.[k]||''
    label.append(input)
    fields.append(label)
   }
  }
  el.category.onchange=parameters
  parameters()
  el.brand.focus()
 }
 $('#factory-close').onclick=()=>dialog.close()
 $('#factory-back').onclick=back
 $('#factory-add').onclick=()=>edit({})
 query.oninput=mode.onchange=render
 async function refresh(){
  data=await api('/api/factory-models')
  if(data.auto&&mode.value==='unknown'&&tab===0)tab=1
  back()
 }
 $('#factory-open').onclick=async()=>{
  form.hidden=browse.hidden=true
  error.textContent=''
  dialog.showModal()
  try{await refresh()}catch(e){error.textContent=e.message}
 }
 form.onsubmit=async e=>{
  e.preventDefault()
  const submit=form.querySelector('button[type=submit]')
  if(submit.disabled)return
  submit.disabled=true
  try{
   const {brand,model,category,url,aliases,...values}=Object.fromEntries(new FormData(form))
   const facts=Object.fromEntries(Object.entries(values).filter(([,v])=>v.trim()))
   current=await api('/api/factory-models',{id:current.id,brand,model,category,url,aliases:aliases.split(',').map(s=>s.trim()).filter(Boolean),facts})
   tab=0
   mode.value='all'
   query.value=current.model
   await refresh()
   await load(true)
  }catch(e){error.textContent=e.message}
  finally{submit.disabled=false}
 }
}
factoryUI()
function passportFields(data){
 const names={user:'👤 Пользователь',seller:'📝 Продавец',photo:'📷 Фото',catalog:'📚 Справочник',ai:'🧠 ИИ'}
 return Object.entries(data.facts).map(([k,v])=>{
  const label=names[data.sources[k]]
  const url=data.sources[k]==='catalog'&&data.fieldUrls?.[k]
  const origin=url?'<a rel="noopener noreferrer" target="_blank" href="'+esc(url)+'">'+label+' · '+new Date(data.verifiedAt*1000).toLocaleDateString("ru-RU")+'</a>':label
  return '<div>'+esc(k)+' · <b>'+esc(v)+'</b> <small>'+origin+'</small></div>'
 }).join('')+
  data.warnings.map(w=>'<p role="alert">⚠ '+esc(w)+'</p>').join('')+
  (data.url?'<p><a target="_blank" rel="noopener noreferrer" href="'+esc(data.url)+'">Документ производителя</a></p>':'')
}
function passport(r){
 const x=r.ai, template=r.passportTemplate
 const caption=template?'<p><b>'+esc(template.name)+'</b> · '+(template.fields.length-template.missing.length)+' из '+template.fields.length+' полей заполнено</p>':''
 const missing=template?.missing.length?'<p>Уточнить у продавца · '+esc(template.missing.join(', '))+'</p>':''
 const fields=r.catalogPassport?passportFields(r.catalogPassport):''
 if(!x)return caption+fields+missing+'<div class="actions">'+btn('mlFix','Исправить',r.id)+'</div><small id="ml-note"></small>'
 return `<details open><summary>Характеристики и оценка</summary>${caption}<p>${x.llm?'Локальная модель и признаки':'Разбор по правилам'} · ${x.semantic?'поиск по смыслу':'поиск по названию'} · ${x.adjusted?'рыночные поправки для отличий':'без ценовых поправок'}</p>
 ${fields||Object.entries(x.facts).map(([k,v])=>`<div>${esc(k)} · <b>${esc(v)}</b></div>`).join('')||'Уточните характеристики'}
 ${missing}
 ${r.attrs?'<small>Коды Kufar учитываются при сравнении. Числа из справочника не считаются физическими величинами.</small>':''}
 ${x.review?'<p>Вы отметили неточность цены. Проверьте конфигурацию и выберите аналоги вручную.</p>':''}
 <p>Учтено ${r.count} · исключено при сравнении ${x.excluded}. Ниже 60% — справочно. ${r.estimate?.preliminary?'Предварительная цена · совпадений по модели '+r.estimate.anchors+' из 3 необходимых.':''}</p>
 <div class="actions">${btn('mlFix','Исправить',r.id)}${['high','ok','low'].map((k,i)=>btn('mlPrice',['Завышена','Верная оценка','Занижена'][i],k,x.priceVote===k?'on':'')).join('')}</div>
 <small id="ml-note"></small></details>`
}
function compareLot(r,[uid,t,p,stamp,days,score,value,diff,reason]){
 return `<p>${esc(t)}${dealBadge(uid)} · ${money(p)} · ${date(stamp)} ${link(uid)}
 ${score==null?'':`<br>${score}% · ${score>=90?'точный':score>=75?'близкий':score>=60?'похожий':'справочно'} ${value!==p?'→ '+money(value):''}
 ${reason?' · '+esc(reason):''}
 ${diff.length?' · отличаются '+esc(diff.map(mlLabel).join(', ')):''}
 ${btn('mlYes','👍',uid,r.ai?.votes[uid]==='yes'?'on':'')}${btn('mlNo','👎',uid,r.ai?.votes[uid]==='no'?'on':'')}`}</p>`
}
function inspect(id,write=false){
 const r=rows.find(x=>x.id===id)
 if(!r)return toast('Объявление больше не в ленте',false)
 focusId=id;seen.add(id);localStorage.radarSeen=JSON.stringify([...seen])
 const d=r.d
 panel.innerHTML=`<div class="bar"><div style="min-width:0"><h2>${esc(r.title)}</h2>${dealBadge(id)}${window.lotURL(id)}</div>${offerButton(r)}${btn('datasetJSON','JSON для датасета',id)}${btn('close','Закрыть ×')}</div>
 <div class="split"><div><div class="hero">${img(r)}</div><div class="thumbs">${r.photos.map((_,i)=>btn('photo',img(r,i),i)).join('')}</div>
 <p>${esc(r.place)} · ${date(r.posted)}<br>Проверено · ${date(r.checked)}</p>
 <div class="actions">${favoriteButton(r,true)}${r.liked?btn('note','Комментарий',id):''}${btn('block','В ЧС',id)}</div>
 <p>Источники · ${esc(r.sources.map(s=>names[s]||s).join(', ')||'Избранное или сделка')}</p>
 ${classEditor(r)} ${explanation(r)} ${window.buyButton?.(id,scopeKey)||""}
 ${r.madeIn?'<small>Страна производства · '+esc(r.madeIn)+'</small><br>':''}
 ${!num(d.forecast)&&(r.market?.current||r.estimate).confidence==='низкая'?'<small>При низкой достоверности автоматический рейтинг ограничен 79 баллами.</small><br>':''}
 <small>Исключено по классу · ${r.classExcluded||0} · Повторы названия и цены · ${r.classRepeats||0}. ${r.productClass==='generic'?'NoName сравнивается отдельно. Вес аналогичной модели 85%, совпавшего артикула 100%, бюджетного китайского бренда 40%.':''}</small>
 <details><summary>Описание и характеристики</summary><p>${esc(r.text)}</p><pre>${esc(JSON.stringify(r.specs||{},null,2))}</pre></details>
 <h3>Локальный разбор</h3><p>${esc(r.urgent.join(' · ')||'Явных признаков срочности нет')}</p>
 <p class="red">${esc(r.risk.join(' · ')||'Риски по словарю не выявлены. Проверьте комплект и работоспособность.')}</p>
 ${r.similar?btn('other','Похожее фото · '+r.similar,r.similar):''}
 <details><summary>История продавца</summary>${r.seller?(Array.isArray(db.sellers[r.seller])?db.sellers[r.seller]:[]).map(([uid,title,price,time])=>`<p>${esc(title)}${dealBadge(uid)} · ${money(price)} · ${date(time)} ${link(uid)}</p>`).join('')+btn('seller','Исключить продавца',r.seller):'Нет идентификатора. Можно внести вручную.'}</details>
 ${marketChart(r)}
 <details><summary>История цены объявления</summary>${(r.trend||[]).map(([t,p])=>`<p>${date(t)} · ${money(p)}</p>`).join('')||'Пока нет данных'}</details>
 <details><summary>Как получена оценка</summary><p>Ожидаемая продажа − покупка − расходы. Лимит закупки учитывает цель прибыли ${money(opts.profit)}. Балл учитывает доступные факторы с весами из параметров. Ваша цена имеет приоритет над аналогами.</p><p>Уточните состояние, полную модель, комплект и возможность проверки. ${r.risk.length?'Отдельно спросите про '+esc(r.risk.join(', ')):''}</p></details>
 ${btn('ai','Разобрать локальной моделью',id)} ${db.localAI?.queue?btn('reparse','Обновить паспорт LoRA',id):''}<pre id="aiResult">${esc(String(d.analysis||'').split(/<\/think\s*>/i).pop().split(/<think\b/i)[0].trim())}</pre>
 <details><summary>Чеки и фото сделки</summary><div id="receipts">${(db.receipts[id]||[]).map(k=>`<img src="/api/receipts/${esc(k)}" alt="Фото сделки">`).join('')}</div>
 <input id="receipt" type="file" accept="image/*"></details>
 ${passport(r)}
 <details><summary>Аналоги · ${r.count||0}</summary>${r.peers.map(p=>compareLot(r,p)).join('')||'Добавьте вручную через «Сравнение».'}</details>
 ${r.manual.map(x=>`<p>${esc(x.title)}${dealBadge(x.id)} · ${money(x.price)}</p>`).join('')}${d.analogs?.length?btn('clearPeers','Сбросить аналоги',id):''}
 </div><div>
 ${stats([['Цена',money(r.price)],['Рынок',money(r.median)],['Балл',r.score??'—']])}
 ${retailInfo(r)}
 <p>Быстро · ${money(r.quick)} &nbsp; Без спешки · ${money(r.high)}<br>Срок ≈ ${fmt(r.estimate.days)} дн · Достоверность: ${esc(r.manual.length?'ручной выбор':r.retail?.confidence||r.market?.current?.confidence||r.estimate.confidence||'мало данных')}</p>
 <form id="trade"><h3>Калькулятор</h3><div class="fields2">
 ${fields([['Ожидаемая продажа','forecast'],['Уведомить при цене','target'],['Расстояние, км','km'],['Доставка','delivery'],['Ремонт','repair'],['Продвижение','promo'],['Прочее','extra'],['Состояние, 1–100','condition']],{...d,extra:d.extra??opts.cost})}</div>
 ${btn('delivery','Рассчитать поездку туда и обратно')}<div id="calc"></div>
 <h3>Сделка</h3><div class="fields2"><label>Этап<select name="stage">${options(stages,d.stage)}</select></label>
 ${fields([['Цена покупки','purchase'],['Дата покупки','bought','date'],['Цена продажи','sold'],['Дата продажи','closed','date'],['Категория','category','text'],['Бренд','brand','text'],['Модель','model','text'],['Продавец','seller','text'],['Широта','lat','text'],['Долгота','lon','text'],['Напомнить','remind','datetime-local']],{...d,seller:d.seller||r.seller})}</div>
 <label>Переговоры и заметки<textarea name="note">${esc(d.note)}</textarea></label>
 <button class="primary">Сохранить сделку и расчёт</button></form>
 <details id="write2" ${write?'open':''}><summary>Написать продавцу</summary>
 ${['Актуальность','Торг','Фото','Состояние','Забрать сегодня','Комплект'].map((t,i)=>btn('template',t,i)).join('')}
 <textarea id="draft" placeholder="Сообщение продавцу"></textarea>${btn('send','Отправить с подтверждением',id)}
 <p>${(d.log||[]).map(x=>esc(x)).join('<br>')}</p></details>
 </div></div>`
 if(!panel.open)panel.showModal()
 panel.scrollTop=0
 const f=$('#trade')
 $('#receipt').onchange=async e=>{
 const target=$('#receipts')
 const file=e.target.files[0];if(!file)return
 try{
 const res=await fetch('/api/receipts/'+id,{method:'POST',headers:{'X-Kufar':'2'},body:file})
 const result=await res.json();if(!res.ok)throw Error(result.detail)
 ;(db.receipts[id]??=[]).push(result.key)
 const im=new Image();im.src='/api/receipts/'+result.key;target.append(im)
 }catch(err){alert(err.message)}
 }
 f.oninput=()=>{
 const tmp=records[id];records[id]={...d,...Object.fromEntries(new FormData(f))}
 const a=assess(r)
 if(tmp===undefined)delete records[id];else records[id]=tmp
 $('#calc').innerHTML=stats([['Макс. закупка',money(a.cap)],['Прибыль',money(a.gain)],['ROI, %',fmt(a.roi)]])+`<small>${a.basis} · Расходы ${money(a.cost)}</small>`
 }
 f.oninput()
 if(write)$('#draft').focus()
}
const classes={pro:'Профессиональный',brand:'Брендовый',cn:'Китайский бренд',generic:'NoName',replica:'Реплика',unknown:'Не определено'}
const classKeys=Object.keys(classes)
let picked=new Set(classKeys)
try{
 const saved=JSON.parse(localStorage.radarClasses)
 if(Array.isArray(saved))picked=new Set(saved.filter(k=>classKeys.includes(k)))
}catch{}
const classMatch=r=>picked.has(r.productClass||'unknown')
function classTag(r){
 const k=r.productClass||'unknown'
 return '<span class="product-tag '+esc(k)+'" title="'+(r.manualClass?'Указано вручную':'Предварительная оценка по тексту и характеристикам')+'">'+esc(classes[k])+(r.manualClass?' · вручную':'')+'</span>'
}
function classMenu(){
 const selected=classKeys.filter(k=>picked.has(k)),other=classKeys.filter(k=>!picked.has(k))
 return '<summary>Класс товара · '+(selected.length===classKeys.length?'Все':selected.length)+'</summary><div class="class-menu">'+
 [...selected,...other].map(k=>'<label class="'+(selected.length&&k===other[0]?'divider':'')+'"><input type="checkbox" value="'+k+'" '+(picked.has(k)?'checked':'')+'>'+classes[k]+'</label>').join('')+
 '<button type="button">Выбрать все</button></div>'
}
function bindClasses(){
 const menu=$('.class-picker')
 const apply=key=>{
  localStorage.radarClasses=JSON.stringify([...picked])
  limit=40
  menu.innerHTML=classMenu()
  $('#contents .stats').outerHTML=counters(rows.filter(r=>visible(r)&&classMatch(r)))
  renderList()
  menu.querySelector(key?'input[value="'+key+'"]':'summary')?.focus()
 }
 menu.onchange=e=>{
  const k=e.target.value
  if(e.target.checked)picked.add(k);else picked.delete(k)
  apply(k)
 }
 menu.onclick=e=>{if(e.target.closest('button')){picked=new Set(classKeys);apply()}}
 menu.onkeydown=e=>{if(e.key==='Escape')menu.open=false}
}
document.addEventListener('click',e=>{
 const menu=$('.class-picker[open]')
 if(menu&&!menu.contains(e.target))menu.open=false
})
function classEditor(r){
 return '<label class="class-editor">'+classTag(r)+'<select aria-label="Класс товара" data-class-uid="'+esc(r.id)+'"><option value="">Авто · '+esc(classes[r.autoClass||'unknown'])+'</option>'+
 classKeys.map(k=>'<option value="'+k+'" '+(r.manualClass===k?'selected':'')+'>'+classes[k]+'</option>').join('')+'</select></label>'
}
window.paintProductClass=card=>{
 const uid=card.dataset.id,key=full?.classMap?.[uid]
 let box=card.querySelector('.card-class')
 if(!key){box?.remove();return}
 if(!box){
  box=document.createElement('div')
  box.className='card-class'
  card.querySelector('.price')?.after(box)
 }
 if(box.contains(document.activeElement))return
 const html=classEditor({id:uid,productClass:key,manualClass:full.manualClasses?.[uid],autoClass:full.manualClasses?.[uid]?full.automaticClasses?.[uid]:key})
 if(box.innerHTML!==html)box.innerHTML=html
}
document.addEventListener('change',async e=>{
 const select=e.target.closest('select[data-class-uid]')
 if(!select)return
 const uid=select.dataset.classUid
 select.disabled=true
 try{
  await api('/api/radar/'+uid+'/class',{key:select.value})
  resetVersion++
  const data=await api('/api/radar')
  full=data;projectRadar()
  if(root.hidden)recalc();else refreshView()
  if(panel.open&&focusId===uid){
   const values=[...panel.querySelectorAll('#trade [name],#draft')].map(el=>[el.name,el.value])
   const pos=panel.scrollTop
   inspect(uid)
   for(const [name,value] of values){
    const el=name?$('#trade').elements.namedItem(name):$('#draft')
    if(el)el.value=value
   }
   $('#trade').oninput()
   panel.scrollTop=pos
  }
  toast('Сохранено · класс товара')
 }catch(err){select.value=full.manualClasses?.[uid]||'';toast(err.message,false)}
 finally{select.disabled=false}
})
function refreshView(reuseCounts=false){
 const top=$('#contents')?.scrollTop||0
 recalc(reuseCounts);notify();draw()
 $('#contents').scrollTop=top
}
let radarWait
let lastRadarFinish=0
let radarTag='', reloadQueued=false
async function pullRadar(force){
 const headers={}
 if(force)headers['X-Radar-Fresh']='1'
 else if(full&&radarTag)headers['If-None-Match']=radarTag
 const response=await fetch('/api/radar',{headers,cache:'no-store'})
 if(response.status===304)return null
 if(!response.ok)throw Error('Не удалось получить данные Радара')
 return {data:await response.json(),tag:response.headers?.get?.('etag')||''}
}
async function load(force=false){
 if(pendingErase&&!force)return
 if(busy){if(force)reloadQueued=true;return}
 if(panel.open||optionsDialog.open)return
 if(!full&&!root.hidden&&!radarWait)radarWait=window.kBusy?.start(root,'Загружаем Радар',{cards:tab==='Радар'})
 busy=true
 const currentGeneration=resetVersion
 try{
 await saving
 const [snapshot,filters2]=await Promise.all([pullRadar(force),api('/api/filters')])
 names=Object.fromEntries(filters2.map(x=>[x.profile,x.name.replace(/^Аналитика\s*·\s*/i,'')]))
 if($('.class-picker[open]')&&!force||panel.open||optionsDialog.open||resetVersion!==currentGeneration)return
 if(!snapshot)return
 const {data,tag}=snapshot
 radarTag=tag
 window.speechAlerts?.inheritRadar?.(data.options?.voice)
 full=data;projectRadar();gear.disabled=false
 if(root.hidden||!force&&tab!=='Радар'||root.contains(document.activeElement)&&document.activeElement.matches('select,input')){recalc();notify()}
 else refreshView()
 }catch(e){radarWait?.fail('Не удалось загрузить Радар',()=>load(true));if(!db)root.innerHTML=empty(e.message)+btn('reload','Повторить')+btn('classic','Открыть фильтры');else toast(e.message,false)}
 finally{
  lastRadarFinish=Date.now();busy=false;radarWait?.finish();radarWait=null
  if(reloadQueued){reloadQueued=false;void load(true)}
 }
}
async function update(id,patch){
 const r=rows.find(x=>x.id===id)
 const d={...full.records[id],...records[id],sources:r.sources.length?r.sources:r.d.sources,title:r.title,ask:r.price,source:names[r.sources[0]]||r.d.source,...patch}
 await persist(id,d)
 full.records[id]=records[id]=d;refreshView()
}
async function configure(changes){
 const master=full.options
 const overrides={...master.byFilter}
 if(scopeKey){
  if(changes===null)delete overrides[scopeKey]
  else {
   const local={...overrides[scopeKey],...changes}
   for(const [key,value] of Object.entries(local)){
    if(JSON.stringify(value)===JSON.stringify(master[key]??defaults[key]))delete local[key]
   }
   overrides[scopeKey]=local
  }
 }
 const data=scopeKey?{...master,byFilter:overrides}:{...master,...changes}
 await persist('options',data)
 full.options=data
 projectRadar()
 if(root.hidden)recalc();else refreshView()
 if(optionsDialog.open)showOptions()
}
async function submit(e){
 e.preventDefault()
 const form=e.target
 const d=Object.fromEntries(new FormData(form))
 if(form.getAttribute('aria-busy')==='true')return
 const job=window.kBusy?.start(form,'Сохраняем изменения',{button:e.submitter})
 try{
 if(form.id==='trade'){
 const r=rows.find(x=>x.id===focusId)
 if(num(d.condition)>100||d.closed&&d.bought&&d.closed<d.bought)throw Error('Проверьте даты и состояние')
 if(stages.slice(4,8).includes(d.stage)&&(!num(d.purchase)||!d.bought))throw Error('Укажите цену и дату покупки')
 if(d.stage==='Продано'&&(!num(d.sold)||!d.closed))throw Error('Укажите цену и дату продажи')
 if(d.lat&&(!Number.isFinite(+d.lat)||Math.abs(+d.lat)>90)||d.lon&&(!Number.isFinite(+d.lon)||Math.abs(+d.lon)>180))throw Error('Проверьте координаты')
 d.extra=num(d.extra)
 d.initial=r.d.initial||num(d.forecast)||r.sale
 const changedIdentity=d.brand!==r.d.brand||d.model!==r.d.model||d.seller!==r.d.seller
 await update(focusId,d);panel.close()
 if(changedIdentity)await load(true)
 }else{
 if(!scopeKey||optionsDialog.dataset.profile!==scopeKey||scopeKey!==profile)throw Error('Выберите фильтр заново')
 const {scope,...values}=d
 const weights=opts.weight.map((_,i)=>num(values['w'+i]))
 if(weights.every(x=>!x))throw Error('Укажите хотя бы один положительный вес')
 const settings={localModel:d.localModel.trim(),repeat:!!d.repeat,sound:!!d.sound}
 for(const k of ['profit','cost','roi','threshold','discount','maxBuy','radius','kmCost','budget'])settings[k]=num(values[k])
 settings.retailDiscounts=discounts.map((v,i)=>Number(values['retail'+i]??v))
 if(settings.retailDiscounts.some((v,i,a)=>!Number.isFinite(v)||v<0||v>99||i&&v<a[i-1]))throw Error('Скидки должны возрастать от 0 до 99%')
 if(scope)settings.categories={...opts.categories,[scope]:weights}
 else settings.weight=weights

 await configure(settings)
 }
 toast('Сохранено',true)
 }catch(err){alert(err.message)}finally{job?.finish()}
}
const templates=['Подскажите, объявление ещё актуально?','Готов предложить {price} BYN после проверки. Подойдёт?','Можно получить фото маркировки и комплекта?','Есть ли неисправности или следы ремонта? Возможна проверка?','Готов забрать сегодня после проверки. Когда удобно?','Что входит в комплект?']
async function action(e){
 const b=e.target.closest('button[data-action]')
 if(!b)return
 const {action:a,id}=b.dataset
 const job=['ai','mlFix','mlYes','mlNo','mlPrice','use','clearPeers','like','block','send','inherit'].includes(a)?window.kBusy?.start(b,a==='ai'?'Анализируем объявление':'Сохраняем изменения',{button:b,region:b.closest('dialog')||root}):null
 const r=rows.find(x=>x.id===id)
 try{
 if(a==='reprice'&&r){
  if(repricing.has(id))return
  repricing.add(id);b.disabled=true
  try{
   const {status}=await api('/api/radar/'+encodeURIComponent(id)+'/reprice',{},'POST')
   const messages={busy:'Оценка уже выполняется',paused:'Распознавание приостановлено',error:'Ошибка переоценки. Предыдущий результат сохранён',excluded:'Оценка целого товара исключена'}
   if(messages[status])toast(messages[status],status==='busy')
   else toast('Переоценка завершена')
  }finally{
   await load(true)
   repricing.delete(id)
   for(const el of root.querySelectorAll('.reprice'))if(el.dataset.id===id){
    el.disabled=false
    el.title='Переоценить через ИИ вне очереди'
    el.setAttribute('aria-label',el.title)
   }
  }
  return
 }
 if(a==='externalPrice'&&r)return externalPrice(r,b)
 if(a==='retailEdit'&&r)return retailEdit(r)
 if(a==='offerReview'&&r)return reviewOffer(r)
 if(a==='datasetJSON'&&r)return window.editRadarJSON(r)
 if(a==='catalog')$('#open-rail').click()
 if(a==='allRadar')showAll()
 if(a==='inherit'&&optionsDialog.dataset.profile===scopeKey&&scopeKey)await configure(null)
 if(a==='tab')switchSection(id)
 if(a==='excludeLot'&&scopeKey&&scopeKey===profile){
  b.disabled=true
  await marketUI.exclude(scopeKey,id)
  await Promise.all([refresh(),load(true)])
  toast('Перенесено во вкладку «Исключены»',true)
 }
 if(a==='reload')await Promise.all([load(true),refresh()])
 if(a==='classic'||a==='saved')scrolls.set(tab,$('#contents')?.scrollTop||0)
 if(a==='classic')returnToFeed()
 if(a==='saved')$('#show-favorites').click()
 if(a==='group'||a==='counter'){
  if(a==='counter'&&id!==unpricedGroup)q=''
  group=id;limit=40;draw()
  if(e.detail===0)root.querySelector('[data-action="'+a+'"][data-id="'+id+'"]')?.focus({preventScroll:true})
 }
 if(a==='view'){localStorage.radarView=view=id;draw()}
 if(a==='more'){limit+=40;renderList()}
 if(a==='stage')$('#deals').innerHTML=table(rows.filter(x=>x.d.stage&&(!id||x.d.stage===id)),true)
 if(a==='compare'){if(selected.has(id))selected.delete(id);else selected.add(id);refreshView()}
 if(a==='use'){
 const ids=[...selected].filter(x=>x!==id&&rows.some(r=>r.id===x&&visible(r)))
 if(!ids.length)throw Error('Нужно ещё хотя бы одно объявление')
 await update(id,{analogs:ids});inspect(id)
 }
 if(a==='clearPeers'){await update(id,{analogs:[]});inspect(id)}
 if(['open','other','write'].includes(a))inspect(id,a==='write')
 if(a==='close')panel.close()
 if(a==='photo')$('.hero').innerHTML=img(rows.find(x=>x.id===focusId),num(id))
 if((a==='next'||a==='prev')&&r?.photos?.length>1){
  const visual=b.closest('.visual'), total=r.photos.length
  const index=((photoPositions.get(id)||0)+(a==='next'?1:-1)+total)%total
  photoPositions.set(id,index)
  visual.querySelector('.photo').innerHTML=img(r,index)
  visual.querySelector('.photo-count').textContent=(index+1)+' / '+total
  return
 }
 if(a==='delivery'){
 const f=$('#trade')
 f.elements.delivery.value=(2*num(f.elements.km.value)*num(opts.kmCost)).toFixed(2)
 f.oninput()
 }
 if(a==='template'){
 const x=rows.find(x=>x.id===focusId)
 $('#draft').value='Здравствуйте! '+templates[id].replace('{price}',x.cap>0?Math.floor(x.cap):'___')
 }
 if(a==='send'){
 const text=$('#draft').value.trim()
 if(!text||!confirm('Отправить продавцу на Kufar?\n'+text))return
 b.disabled=true
 const result=await api('/api/message',{ad_id:id,text},'POST')
 if(!result.ok)throw Error('Отправка не подтверждена')
 $('#draft').value=''
 await update(id,{sent:true,stage:r.d.stage||'Написал',log:[...(r.d.log||[]),date(now())+' · '+text]})
 inspect(id,true)
 }
 if(a==='note')editLotNote(id,r.title)
 if(['mlFix','mlYes','mlNo','mlPrice'].includes(a)){
 const lot=rows.find(x=>x.id===focusId)
 const kind=a==='mlFix'?'fix':a==='mlPrice'?'price':'pair'
 let value=a==='mlYes'?'yes':a==='mlNo'?'no':id
 if(kind==='fix'){
  const before=lot.catalogPassport?.facts||lot.ai?.facts||{}
  const raw=prompt('Исправьте характеристики в JSON. Пустая строка удаляет признак.',JSON.stringify(before))
  if(raw==null)return
  const next=JSON.parse(raw)
  const edits={...lot.catalogPassport?.manual}
  for(const k of new Set([...Object.keys(before),...Object.keys(next)])){
   if(next[k]!==before[k])edits[k]=next[k]??''
  }
  value=JSON.stringify(edits)
 }
 await mlCall({op:'vote',uid:focusId,other:kind==='pair'?id:'',kind,value})
 $('#ml-note').textContent='Сохранено. Пересчёт выполняется в фоне.'
 b.classList.add('on')
 return
 }
 if(a==='reparse'){
  b.disabled=true
  try{await mlCall({op:'reparse',uid:id});b.textContent='Паспорт в очереди'}
  catch(err){b.disabled=false;throw err}
  return
 }
 if(a==='ai'){
 if(!opts.localModel&&!db.localAI?.settings?.enabled)throw Error('Для этой функции нужна локальная модель Ollama. Укажите её имя в Параметрах.')
 const out=$('#aiResult');out.textContent='Анализ…';b.disabled=true
 try{
 const result=await api('/api/radar-ai/'+id,{},'POST')
 const analysis=[result.model?'Модель разбора · '+result.model:'','Обработано фото: '+result.photos,
   ...(result.warnings||[]),result.text].filter(Boolean).join('\n')
 out.textContent=analysis;await update(id,{analysis})
 }catch(err){out.textContent=err.message}
 finally{b.disabled=false}
 }
 if(a==='like'||a==='block'){
 if(r.liked&&a==='like'){panel.close();$('#show-favorites').click();return}
 let reason=''
 if(a==='block'){
 reason=prompt('Скрыть лот во всех фильтрах? Укажи причину или оставь пустым.\n'+reasons.join(' · '),'')
 if(reason===null)return
 }
 b.disabled=true
 await api('/api/favorites/'+id,{source:'Радар',negative:a==='block'})
 if(a==='block')await update(id,{reason})
 panel.close();await load(true)
 }
 if(a==='seller'||a==='term'){
 const key=a==='seller'?'blocked':'terms'
 const values=opts[key]
 if(!values.includes(id)&&!confirm('Исключить из Радара: '+id+'?'))return
 await configure({[key]:values.includes(id)?values.filter(s=>s!==id):[...values,id]})
 panel.close()
 }
 if(a==='search'){tab='Радар';group='Все';q=id;draw()}
 }catch(err){alert(err.message)}finally{job?.finish();b.disabled=false}
}
for(const host of [panel,root,optionsDialog]){host.addEventListener('click',action);host.addEventListener('submit',submit)}
panel.addEventListener('close',()=>{focusId='';if(!root.hidden&&db)refreshView()})
document.addEventListener('keydown',e=>{
 if(e.code==='Space'&&e.target.closest?.('button.alert-row'))return
 if(!panel.open&&!root.contains(e.target)||root.hidden||!db||e.altKey||e.ctrlKey||e.metaKey||e.target.matches('input,textarea,select')||document.querySelector('dialog[open]:not(#inspector)'))return
 const items=[...root.querySelectorAll('[data-row]')]
 const current=items.indexOf(document.activeElement.closest('[data-row]'))
 if(!panel.open&&['ArrowUp','ArrowDown'].includes(e.key)&&items.length){
 e.preventDefault();cursor=Math.max(0,Math.min(items.length-1,current+(e.key==='ArrowDown'?1:-1)));items[cursor].focus();return
 }
 const id=focusId||items[current]?.dataset.row
 if(!id)return
 const a={KeyF:'like',KeyX:'block',KeyM:'write',KeyA:'open',KeyC:'note',Space:'open'}[e.code]
 if(!a||e.repeat||e.code==='Space'&&e.target.matches('button'))return
 e.preventDefault()
 if(a==='note'&&rows.find(x=>x.id===id)?.liked)editLotNote(id,rows.find(x=>x.id===id).title)
 else if(a==='open'||a==='write')inspect(id,a==='write')
 else (panel.open?panel:root).querySelector(`[data-action="${a}"][data-id="${id}"]`)?.click()
})
function switchSection(next){
 const content=$('#contents')
 if(content)scrolls.set(tab,content.scrollTop)
 tab=next
 if(db){draw();$('#contents').scrollTop=scrolls.get(tab)||0}
}
function openSection(next){
 if(next==='Радар')return returnToFeed()
 displayFeed(true)
 switchSection(next)
 if(!db)load(true)
 if(matchMedia('(max-width:950px)').matches)$('#hide-rail').click()
}
const tradeOpen=$('#trade-open'),tradeLinks=$('#trade-links')
function placeTradeLinks(){
 const r=tradeOpen.getBoundingClientRect()
 const w=tradeLinks.offsetWidth,h=tradeLinks.offsetHeight
 const left=r.right+10+w<=innerWidth-8?r.right+10:r.left-w-10
 tradeLinks.style.left=Math.max(8,left)+'px'
 tradeLinks.style.top=Math.max(8,Math.min(r.top,innerHeight-h-8))+'px'
}
tradeLinks.addEventListener('beforetoggle',e=>{
 const opening=e.newState==='open'
 tradeOpen.setAttribute('aria-expanded',String(opening))
 if(opening){
  for(const item of tradeLinks.children)
   item.setAttribute('aria-current',String(!root.hidden&&item.dataset.trade===tab))
  requestAnimationFrame(placeTradeLinks)
 }
})
tradeLinks.addEventListener('toggle',e=>{
 if(e.newState==='open')placeTradeLinks()
})
window.addEventListener('resize',()=>{
 if(tradeOpen.getAttribute('aria-expanded')==='true')placeTradeLinks()
})
tradeLinks.onclick=e=>{
 const item=e.target.closest('[data-trade]')
 if(!item)return
 tradeLinks.hidePopover()
 tradeOpen.focus({preventScroll:true})
 openSection(item.dataset.trade)
}
$('#filter-menu').addEventListener('open-catalog',returnToFeed)
const settingsDialog=$('#archive-dialog'), warning=$('#erase-dialog'), confirmErase=$('#erase-confirm')
const ratingBox=document.createElement('details')
ratingBox.id='rating-settings'
ratingBox.innerHTML='<summary>Рейтинг и штрафы</summary><form></form>'
settingsDialog.querySelector('h2').after(ratingBox)
const ratingForm=ratingBox.querySelector('form')
settingsDialog.addEventListener('close',()=>ratingBox.open=false)
ratingBox.ontoggle=async()=>{
 if(!ratingBox.open)return window.kBusy?.stop(ratingBox)
 const task=window.kBusy?.start(ratingBox,'Загружаем рейтинг и штрафы')
 ratingForm.textContent='Загрузка…'
 try{
 const c=await api('/api/rating-policy')
 const input=(key,v,max=100,min=0)=>'<input aria-label="'+esc(key)+'" type="number" step="1" required min="'+min+'" max="'+max+'" name="'+esc(key)+'" value="'+v+'">'
 const tiers=(key,title,unit)=>'<fieldset><legend>'+title+'</legend>'+c[key+'Loss'].map((v,i)=>'<label>'+(i<c[key].length?'До '+input(key+i,c[key][i],100000,1)+' '+unit:'Выше последнего порога')+' · штраф '+input(key+'Loss'+i,v)+'</label>').join('')+'</fieldset>'
 const cats=new Map(Object.keys(c.categories).map(k=>[k,k]))
 for(const row of full?.cards||[]){
  if(!row.category)continue
  const label=row.sources?.map(id=>names[id]).find(Boolean)
  if(label||!cats.has(row.category))cats.set(row.category,label?label+' · '+row.category:row.category)
 }
 ratingForm.innerHTML=tiers('age','Возраст объявления','дн.')+
 '<label>Уменьшать штраф вдвое при снижении цены от '+input('cut',c.cut)+' %</label>'+
 '<fieldset><legend>Пороги возраста по категории Kufar</legend><select aria-label="Категория"><option value="">Выберите категорию</option>'+
 [...cats].map(([k,v])=>'<option value="'+esc(k)+'">'+esc(v)+'</option>').join('')+'</select><div class="overrides"></div></fieldset>'+
 tiers('seller','Активность продавца','лотов')+
 '<p>Если Kufar не показал число объявлений, учитываются только известные активные лоты. Статус продавца предположительный.</p>'+
 '<fieldset><legend>Максимальный балл</legend>'+ratingNames.map((label,i)=>'<label>'+label+' '+input('cap'+i,c.caps[i],ratingDefaults.caps[i])+'</label>').join('')+'</fieldset>'+
 '<p>Пороги должны возрастать, штрафы не могут уменьшаться. Без идентификации лот не попадает в «Выгодные».</p><button>Сохранить рейтинг</button><p role="status"></p>'
 const select=ratingForm.querySelector('select')
 const area=ratingForm.querySelector('.overrides')
 function add(k){
  if(!k||[...area.children].some(el=>el.dataset.code===k))return
  const div=document.createElement('div')
  div.dataset.code=k
  div.innerHTML='<p>'+esc(cats.get(k))+' · дни</p>'+(c.categories[k]||c.age).map((v,i)=>input('cat-'+k+'-'+i,v,100000,1)).join(' ')+' <button type="button">Сбросить</button>'
  div.querySelector('button').onclick=()=>div.remove()
  area.append(div)
 }
 Object.keys(c.categories).forEach(add)
 select.onchange=()=>{add(select.value);select.value=''}
 ratingForm.onsubmit=async e=>{
  e.preventDefault()
  if(ratingForm.getAttribute('aria-busy')==='true')return
  const writeJob=window.kBusy?.start(ratingForm,'Сохраняем правила рейтинга',{button:e.submitter})
  const msg=ratingForm.querySelector('[role=status]')
  const get=k=>ratingForm.elements.namedItem(k).valueAsNumber
  const body={cut:get('cut'),caps:c.caps.map((_,i)=>get('cap'+i)),categories:{}}
  for(const key of ['age','ageLoss','seller','sellerLoss'])body[key]=c[key].map((_,i)=>get(key+i))
  for(const div of area.children)body.categories[div.dataset.code]=[...div.querySelectorAll('input')].map(el=>el.valueAsNumber)
  try{
   const policy=await api('/api/rating-policy',body)
   resetVersion++
   if(full){full.ratingPolicy=policy;if(root.hidden)recalc();else refreshView()}
   msg.textContent='Сохранено. Баллы пересчитаны.'
  }catch(err){msg.textContent=err.message}finally{writeJob?.finish()}
 }
 }catch(err){ratingForm.textContent=err.message;task?.fail(err.message,ratingBox.ontoggle)}finally{task?.finish()}
}
const eraseNote=$('#erase-note'), undo=$('#erase-undo'), statusText=$('#erase-status')
let operation='', countdown, pendingErase=false, generation=0, resetVersion=0
const resetCall=(step,body)=>api('/api/analytics-reset/'+step,body,'POST')
$('#global-settings').addEventListener('click',e=>{if(pendingErase)e.stopImmediatePropagation()},true)
const globalWarning=$('#erase-warning').textContent
let eraseTarget=null, eraseLabel=''
$('#erase-open').onclick=()=>openReset(null)
window.clearFilterAnalytics=id=>{
 const filter=filters.find(f=>f.profile===id)
 if(filter&&marketUI.isMarket(id))openReset(filter)
}
async function openReset(filter){
 if(pendingErase||warning.open)return
 if(settingsDialog.open)settingsDialog.close()
 operation=''
 eraseTarget=filter?.profile??null
 eraseLabel=filter?'«'+filter.name.replace(/^Аналитика\s*·\s*/i,'')+'»':''
 $('#erase-title').textContent=filter?'Очистить аналитику '+eraseLabel+'?':'Очистить всю аналитику?'
 $('#erase-warning').textContent=filter?
  'Удалятся все объявления и история этого фильтра, включая исключённые и корзину. Настройки, другие фильтры, избранное и ЧС сохранятся. Работающий поиск продолжит сбор новых объявлений.':globalWarning
 confirmErase.textContent=filter?'Очистить аналитику':'Удалить все объявления'
 confirmErase.disabled=true
 $('#erase-cancel').disabled=false
 statusText.textContent='Подготовка…'
 warning.showModal()
 const serial=++generation
 try{
  const result=filter?await resetCall('prepare-filter',{profile:eraseTarget}):await resetCall('prepare',{})
  if(serial!==generation||!warning.open)return
  operation=result.operation
  const deadline=performance.now()+10000
  function tick(){
   const left=Math.max(0,Math.ceil((deadline-performance.now())/1000))
   statusText.textContent=left?'Подтверждение через '+left+' с':'После подтверждения на откат будет 3 секунды.'
   if(!left){clearInterval(countdown);confirmErase.disabled=false}
  }
  countdown=setInterval(tick,100);tick()
 }catch(err){if(serial===generation)statusText.textContent=err.message}
}
warning.oncancel=e=>{if(pendingErase)e.preventDefault()}
warning.onclose=()=>{generation++;clearInterval(countdown);operation=''}
$('#erase-cancel').onclick=()=>warning.close()
confirmErase.onclick=async()=>{
 if(!operation||confirmErase.disabled||pendingErase)return
 const key=operation, target=eraseTarget, label=eraseLabel
 pendingErase=confirmErase.disabled=$('#erase-cancel').disabled=true
 resetVersion++
 statusText.textContent='Очистка…'
 try{
  const {count}=await resetCall('stage',{operation:key,profile:target})
  warning.close()
  if(target)sidebarUI.markReset(target)
  else document.body.classList.add('erase-pending')
  eraseNote.hidden=false
  undo.focus()
  const commit=await new Promise(resolve=>{
   const deadline=performance.now()+3000
   function decide(value){clearInterval(timer);undo.onclick=null;resolve(value)}
   function show(){
    const left=Math.max(0,Math.ceil((deadline-performance.now())/1000))
    eraseNote.querySelector('span').textContent='Аналитика очищена '+label+' · объявлений: '+count+' · '+left+' с'
    if(!left)decide(true)
   }
   const timer=setInterval(show,50)
   undo.onclick=()=>decide(false)
   show()
  })
  undo.hidden=true
  eraseNote.querySelector('span').textContent=commit?'Сохранение…':'Восстановление…'
  const result=await resetCall('finish',{operation:key,commit})
  if(result.committed){
   resetVersion++
   full=db=null
   classicRows.clear()
   if(!target||target===scopeKey)selected.clear()
   if(target){
    if(typeof updateCounts==='function')updateCounts({[target]:0},true)
    else foundByProfile.set(target,0)
    if(profile===target){
     renderedKey=''
     document.getElementById('grid').replaceChildren()
    }
    renderTabs()
   }
   root.replaceChildren()
   while(busy)await new Promise(r=>setTimeout(r,25))
   await load(true)
   toast('Аналитика очищена'+(label?' '+label:'')+'. Удалено объявлений: '+count,true)
  }else toast('Очистка отменена. Объявления сохранены.',true)
 }catch(err){
  if(warning.open)warning.close()
  toast(err.message,false)
 }finally{
  eraseNote.hidden=true;undo.hidden=false
  if(target)sidebarUI.markReset(null)
  document.body.classList.remove('erase-pending')
  pendingErase=false
  refresh()
 }
}
if(typeof profile!=='undefined')returnToFeed()
load()
// Allow a slow refresh to finish before starting the next automatic update.
setInterval(()=>{if(!busy&&Date.now()-lastRadarFinish>=15000)load()},1000)
})();

// Resolve hints at interaction time because both feeds rebuild their controls.
;(() => {
const help = {
'Радар':'Все подходящие предложения из фильтров, аналитики и избранного. Повторы объединены по номеру лота.',
'Сравнение':'Отметьте несколько лотов кнопкой «+ Сравнить». Вы сможете сопоставить цены и выбрать аналоги для оценки.',
'Мои сделки':'Отмечайте этапы переговоров, покупки и продажи. Вносите расходы и чеки, чтобы видеть фактическую прибыль.',
'Отчёты':'Сравните заработок, сроки продажи и точность прогноза по категориям, брендам, регионам и фильтрам.',
'Уведомления':'Здесь сохраняются последние 100 событий, включая уценку, достижение вашей цены и напоминания.',
'Предпочтения':'Слова из избранного и ЧС помогают сортировать предложения. Исключения из этого раздела действуют только в Радаре.',
'Карта':'Показывает лоты с координатами, которые вы ввели. Расстояния между точками рассчитаны по прямой.',
'Параметры':'Настройте цель прибыли, бюджет, уведомления и вес каждого фактора при оценке лота.',
'Все':'Снять отбор по подборке. Текст в строке поиска продолжит действовать.',
'Новые':'Лоты, которые вы ещё не открывали в Радаре. Открытие карточки снимает эту отметку.',
'Выгодные':'Одновременно выполнены ваши условия по баллу, прибыли, ROI, цене покупки и указанному расстоянию.',

'Быстрые':'Медианный срок продажи аналогов до 7 дней и ликвидность с учётом возраста от 79 баллов. Для прогноза нужно минимум три подтверждённые продажи.',
'Ниже рынка':'Цена минимум на 20% ниже медианы аналогов. Например, до 240 BYN при медиане 300 BYN.',
'Под ремонт':'В тексте найдены признаки риска или неисправности. Уточните состояние и стоимость ремонта у продавца.',
'Залежались':'С публикации прошло не меньше 30 дней. Проверьте актуальность и возможность торга.',
'Рядом':'Указанное в карточке расстояние укладывается в радиус из параметров. Лоты без расстояния сюда не попадают.',
'Комплекты':'В тексте встречается «комплект», «набор» или «оптом». Проверьте, указана ли цена за всё.',
'Моя цена':'Продавец просит не больше суммы, которую вы указали в поле «Уведомить при цене».',
'Повторы':'У другого объявления похожая фотография. Сверьте продавца и описание перед покупкой.',
'Карточки':'Крупные фотографии и основные показатели для визуального просмотра.',
'Таблица':'Сопоставьте цены, прибыль и рейтинг по строкам. Название открывает подробности.',
'Компактно':'Показывает лоты узкими строками с фотографиями, чтобы на экране помещалось больше предложений.',
'В общей ленте':'Уникальные предложения до применения поиска и подборки. Купленные и скрытые исключены.',
'В истории цен':'Число лотов с сохранённой ценой. История остаётся после очистки ленты.',
'Снижение цены':'Последняя известная цена ниже предыдущей. Снижение с 200 до 150 BYN составляет 25%.',
'Вложено':'Сумма покупки и расходов по товарам на этапах «Куплено», «Подготовка» и «На продаже».',
'Остаток бюджета':'Бюджет из параметров за вычетом денег, вложенных в ещё не проданные товары.',
'Прибыль по сделкам':'Сумма фактических продаж за вычетом закупки и учтённых расходов по закрытым сделкам.',
'Цена':'Последняя известная цена объявления в BYN. Итоговая сумма сделки может отличаться.',
'Рынок':'Медиана цен предложений аналогов. Для 200, 300 и 700 BYN медиана равна 300 BYN.',
'Балл':'Оценка от 0 до 100 с учётом возраста, активности продавца и идентификации товара. Веса задаются в параметрах. Чем выше балл, тем лучше лот соответствует вашим условиям.',
'Макс. закупка':'Ожидаемая продажа минус расходы и цель прибыли. При продаже за 350, расходах 40 и цели 100 лимит составит 210 BYN.',
'Прибыль':'Ожидаемая продажа минус закупка и расходы. До покупки используется цена объявления.',
'ROI':'Прибыль, делённая на все затраты и умноженная на 100%. При затратах 100 BYN и прибыли 50 BYN ROI равен 50%.',
'Срок ≈':'Медиана времени от публикации до обнаружения продажи у аналогов, в днях.',
'Дней':'Время между указанными вами датами покупки и продажи.',
'Затраты':'Закупка плюс доставка, ремонт, продвижение и прочие расходы.',
'Цена ср.':'Средняя известная цена объявлений группы в BYN.',
'Прибыль ср.':'Средняя фактическая прибыль на проданный товар в группе.',
'BYN/день':'Среднее значение прибыли за день владения. Для продажи в день покупки берётся один день.',
'Наблюдаю':'Лоты, за которыми вы следите до начала переговоров.',
'Написал':'Предложения, по которым вы уже обратились к продавцу.',
'Торг':'Сделки, где вы ещё обсуждаете цену или условия.',
'Договорились':'Условия согласованы, покупка ещё не оформлена.',
'Куплено':'Покупка состоялась. Затраты входят во вложения, лот исчезает из рекомендаций.',
'Подготовка':'Купленные товары на ремонте, чистке или подготовке к продаже.',
'На продаже':'Выставленные вами товары. Вложения учитываются до продажи.',
'Продано':'Завершённые сделки. Прибыль рассчитывается по введённым вами суммам.',
'Упущено':'Архив предложений, которые вы решили пропустить или не успели купить.'
}
const actions = {
classic:'Откройте каталоги, управление поисками, аналитику, ЧС и настройки хранения. Кнопка «Радар» вернёт вас сюда.',
saved:'Перейти к избранным лотам, комментариям и частоте проверки каждого объявления.',
load:'Посмотреть график HTTP-ответов, очередь проверок и ограничения Kufar.',
reload:'Перечитать локальные данные Радара. Для проверки конкретного объявления на Kufar используйте «Обновить» в избранном или аналитике.',
open:'Открыть подробности лота, расчёт прибыли, аналоги и этап сделки.',
other:'Открыть связанный лот, чтобы сверить цену и описание.',
like:'Добавить лот в избранное для наблюдения и комментариев.',
block:'Скрыть лот во всех фильтрах, аналитике и Радаре. Причину можно указать перед подтверждением.',
prev:'Показать предыдущую фотографию лота.',
next:'Перейти к следующей сохранённой фотографии лота.',
photo:'Показать эту фотографию крупно.',
compare:'Добавить лот в сравнение. Повторное нажатие убирает его из списка сравнения.',
use:'Использовать цены остальных выбранных товаров для оценки этого лота. Сверьте модель, состояние и комплект.',
clearPeers:'Вернуться к автоматическому подбору аналогов для этого лота.',
write:'Открыть шаблоны и поле сообщения. Отправка потребует отдельного подтверждения.',
template:'Подставить шаблон в поле сообщения вместо текущего текста. Перед отправкой его можно изменить.',
send:'После подтверждения сообщение будет отправлено продавцу через аккаунт Kufar.',
delivery:'Заполнить доставку по цене километра из параметров. Например, 20 км в одну сторону по 0,30 BYN за км дадут 12 BYN за поездку.',
note:'Добавить к избранному лоту текст, фотографии или голосовую заметку.',
ai:'При включённом ИИ до трёх сохранённых фото анализирует Qwen3-VL 4B. Текстовый разбор выполняет Qwen3 4B или 1.7B. Данные остаются на ПК.',
term:'Добавить или убрать исключение по слову в названии. Действует только в Радаре.',
seller:'Скрыть или вернуть в Радар предложения с этим идентификатором продавца.',
search:'Найти предложения с этим словом в общей ленте Радара.',
more:'Показать следующие 40 предложений из текущей подборки.',
close:'Закрыть карточку. Чтобы оставить изменения, сначала сохраните сделку.'
}
const names = {
forecast:'За сколько рассчитываете продать товар. Введённая сумма заменяет прогноз по аналогам.',
target:'Когда цена лота опустится до этой суммы или ниже, появится уведомление.',
km:'Расстояние до продавца в одну сторону. Используется для подборки «Рядом» и расчёта поездки.',
delivery:'Полная стоимость доставки или поездки в обе стороны. Можно рассчитать кнопкой под полями.',
repair:'Стоимость запчастей и работ. Уменьшает прогноз прибыли и допустимую закупку.',
promo:'Расходы на рекламу и поднятие объявления при перепродаже.',
extra:'Прочие расходы на этот товар, например упаковка и комиссия.',
condition:'Оцените состояние от 1 до 100. Чем лучше сохранность и комплектация, тем выше оценка.',
stage:'Текущий этап сделки. С покупки лот уходит из Радара, а после продажи попадает в расчёт заработка.',
purchase:'Сколько вы действительно заплатили. Например, после торга укажите 180 вместо 200 BYN.',
bought:'Дата фактической покупки. С неё считается время до перепродажи.',
sold:'Сумма, которую вы получили от покупателя до вычета расходов.',
closed:'Дата завершения продажи. Вместе с датой покупки определяет срок оборота.',
category:'Группа для отчётов. Для особых весов рейтинга используйте то же название в параметрах.',
brand:'Производитель для сравнения доходности брендов в отчётах.',
model:'Укажите точную модель и модификацию для отчёта о продажах.',
seller:'Одинаковый идентификатор связывает объявления продавца и позволяет исключить их из Радара.',
lat:'Широта точки встречи в десятичных градусах, например 53.90. Для карты нужна также долгота.',
lon:'Долгота точки встречи в десятичных градусах, например 27.56.',
remind:'В указанное местное время приложение напомнит о лоте при обновлении Радара.',
note:'Запишите договорённости, согласованную цену или результаты проверки. Текст останется у вас.',
profit:'Минимальная желаемая прибыль с товара. Учитывается в подборке «Выгодные» и лимите закупки.',
cost:'Начальное значение поля «Прочее» в калькуляторе нового лота.',
roi:'Минимальная доходность для «Выгодных». Например, 25 означает 25 BYN прибыли на 100 BYN затрат.',
threshold:'Минимальный рейтинг для «Выгодных». Балл учитывается вместе с прибылью и ROI.',
discount:'Порог снижения цены для уведомления в процентах. Подборка «Снижение цены» показывает и меньшие снижения.',
maxBuy:'Верхняя граница цены объявления для «Выгодных». Ноль снимает этот предел.',
radius:'Радиус в километрах для «Рядом» и оценки расстояния. Укажите километраж в карточке.',
kmCost:'Стоимость километра пути в BYN. Для поездки туда и обратно расстояние удваивается.',
budget:'Сколько денег выделено на закупки. В «Моих сделках» видно, сколько осталось свободно.',
sound:'Подавать короткий сигнал при новом событии Радара.',
repeat:'Сообщать о похожих фотографиях у разных лотов. Совпадение изображения не гарантирует, что товар один и тот же.',
localModel:'Имя установленной модели Ollama на этом ПК. Анализ запускается вручную из карточки.',
scope:'Оставьте пустым для общих весов или введите категорию точно как в сделке.',
photos:'Выгружать в архив доступные фотографии лота.',
description:'Сохранять текст объявления в папке архива.',
history:'Выгружать историю цен для просмотра вне приложения.',
specs:'Сохранять доступные характеристики товара в файловом архиве.'
}
const ids = {
'filter-settings':'Параметры выбранного фильтра','show-favorites':actions.saved,'load-open':actions.load,
'open-rail':'Показать каталоги фильтров, аналитику, избранное и чёрный список.',
'hide-rail':'Скрыть боковую панель и освободить место для объявлений.',
'rail-resize':'Перетащите границу для изменения ширины панели. Двойной щелчок вернёт исходную ширину.',
'show-negative':'Негативные объявления. Лоты в ЧС скрыты из выдачи всех фильтров и уведомлений. Здесь их можно вернуть.',
'new-folder':'Создать каталог для группировки фильтров. Фильтры можно переносить мышью.',
'market-toggle':'Показать или скрыть поиски с историей цен и сроков продажи. Наблюдение продолжится.',
'market-new':'Создать поиск с автоматическим наблюдением за всеми найденными объявлениями.',
'speech-toggle':'Общая озвучка фильтров, аналитик и событий Радара. Изменение действует сразу.',
'global-settings':'Настроить озвучку, подсказки, папки хранения, архив и перенос фильтров.',
'fold':'Скрыть или раскрыть условия поиска. Работа фильтра продолжится.',
'f-name':'Название в каталоге, уведомлениях и общей ленте папки.',
'f-query':'Запрос, который отправится на Kufar. Оставьте пустым для поиска по остальным условиям.',
'f-section':'Одна категория в строке. Нажмите «+», чтобы добавить ещё одну.',
'f-subcategory':'Отметьте нужные подкатегории в этой строке.',
'f-region':'Выберите регионы поиска. Минск без отмеченных районов включает весь город.',
'f-area':'Ограничьте поиск городами или районами. Регион без отмеченных пунктов охватывается целиком.',
'f-min':'Минимальная цена объявления в BYN. Оставьте пустым, если нижнего предела нет.',
'f-max':'Максимальная цена в BYN. Оставьте пустым для поиска без верхнего предела.',
'f-interval':'Интервал поиска новых объявлений в секундах. 180 секунд — 3 минуты. Обход нескольких страниц может занять больше времени.',
'f-private':'Оставить только предложения частных продавцов.',
'f-non-private':'Показывать объявления компаний и других продавцов, относящихся к бизнесу.',
'f-free':'Искать только объявления с пометкой Kufar «Бесплатно». Договорная цена сюда не входит.',
'negative-examples':'Использовать примеры из ЧС для выбора слов, которые стоит исключить из поиска.',
'period-mode':'Выберите начало периода публикации. Можно искать с запуска, за последние часы или с указанной даты.',
'period-n':'На сколько единиц времени отступить назад при запуске поиска.',
'period-unit':'Единицы для начального периода. Например, 2 часа охватят публикации за два часа до запуска.',
'period-start':'Первая дата и время публикации по Минску, включая указанную минуту.',
'period-until':'«Текущий момент» продолжает поиск до остановки. Конкретная дата ограничивает период.',
'period-end':'Последняя минута периода по Минску. При окончании в 11:00 учитываются объявления до 11:00:59.',
'export-one':'Сохранить настройки выбранного фильтра в JSON без объявлений и истории.',
'market-apply':'Сверить сохранённые лоты с новыми условиями. Неподходящие отправятся в корзину на 7 дней.',
'market-discard':'Вернуть последние сохранённые условия аналитики без пересмотра списка.',
'market-clear':'Очистить найденные лоты текущего фильтра аналитики после подтверждения. Исключения сохранятся.',
'clear-ads-btn':'Очистить ленту этого фильтра. Избранное сохранится.',
'start-btn':'Запустить выбранный поиск по сохранённым условиям.',
'stop-btn':'Прекратить поиск новых объявлений. Уже найденные останутся доступны.',
'import-filter':'Загрузить JSON отдельного фильтра, папки или полного набора. Копии создаются выключенными.',
'export-all':'Сохранить все фильтры и структуру каталогов в одном JSON.',
'archive-all':'Выгрузить в выбранную папку и ранее накопленные объявления.',
'lot-photo':'Прикрепить фотографии к личному комментарию.',
'lot-record':'Начать или остановить запись голосовой заметки. Запись сохраняется локально в MP3.',
'lot-save':'Сохранить текст и вложения комментария на этом ПК.',
'query2':'Поиск по части названия, месту или номеру лота в выбранной подборке.',
'sort2':'Оценка — балл Радара. Доходность — прибыль в процентах от затрат. Личные интересы учитывают сходство с избранным и чёрным списком.',
'receipt':'Прикрепить фото чека к сделке. Файл сохраняется сразу, до 12 МБ и 24 мегапикселей.',
'draft':'Текст увидит продавец после отправки с подтверждением. Шаблон заменяет текущий текст.',
'load-live':'Итоги за последние 60 минут и скорость запросов карточек. При ответах 429 пауза увеличивается.',
'load-kinds':'Разбивка по типам запросов. Процент 429 по карточкам считается только от запросов подробностей лотов.',
'shown-count':'Число карточек, уже загруженных в интерфейс. При прокрутке оно увеличивается.',
'feed-totals':'Найдено — общее число лотов. Загружено — сколько карточек сейчас в ленте.',
'load-state':'Текущее состояние очереди и паузы после ограничений Kufar.'
}
const labels = {
'Изменить':'Открыть настройки фильтра или изменить название папки.',
'Копировать':'Создать отдельный фильтр с такими же условиями. Оригинал сохранится.',
'Копировать в аналитику':'Создать независимый поиск с наблюдением за ценами и статусами найденных лотов.',
'Экспортировать фильтр':ids['export-one'],
'Копировать вместе с фильтрами':'Создать новый каталог с независимыми копиями всех вложенных фильтров.',
'Экспорт набора':'Сохранить каталог и настройки всех его фильтров в JSON.',
'Удалить':'Удалить выбранный объект после подтверждения. При удалении папки фильтры перейдут в «Без папки».',
'Выбрать все':'Отметить все варианты, соответствующие текущему поиску по списку.',
'Очистить':'Снять все отметки в этом списке, включая скрытые поиском варианты.',
'Обзор…':'Выбрать папку на этом компьютере. Перенос начнётся после сохранения настроек.',
'Открыть':'Показать выбранную папку в проводнике Windows.',
'Сохранить параметры':'Применить бюджет, пороги и веса рейтинга в Радаре.',
'Сохранить сделку и расчёт':'Записать этап сделки, расходы, даты и прогноз на этом ПК.',
'Отправить сообщение':actions.send,'Написать продавцу':actions.write,
'Описание и характеристики':'Раскрыть сохранённый текст и параметры продавца.',
'История продавца':'Найденные товары с тем же идентификатором продавца.',
'Изменения цены в Радаре':'Цены, которые Радар зафиксировал во время наблюдения за товаром.',
'Чеки и фото сделки':ids.receipt,
'На контроле':'Уникальные объявления под наблюдением. Общий лот избранного и аналитики учитывается один раз.',
'В очереди':'Лоты, для которых уже наступил срок проверки или ожидается повторная попытка.',
'Между проверками':'Расчётное время между запросами разных карточек общей очереди.',
'Полный обход':'Оценка времени проверки всех отслеживаемых лотов. Ограничения Kufar и повторы могут увеличить срок.',
'Всего':'Все HTTP-ответы за выбранный период, включая перенаправления и ошибки.',
'Успешные':'Ответы с кодами 200–299 за выбранный период.',
'Ответы 429':'Сколько раз Kufar ограничил частоту запросов. Приложение автоматически увеличивает паузу.',
'Доля 429':'Часть всех ответов, отклонённых из-за частоты запросов. Например, 5 из 1000 — это 0,5%.',
'При добавлении':'Первая известная цена за время наблюдения.',
'Последняя цена':'Самая свежая известная цена предложения. Реальная сумма продажи может отличаться.',
'Минимум':'Самая низкая цена, зафиксированная во время наблюдения.',
'Максимум':'Самая высокая цена за время наблюдения.',
'За всё время':'Изменение от первой известной цены до последней.',
'Снижений / повышений':'Сколько раз цена уменьшалась и сколько раз увеличивалась.',
'Опубликовано':'Дата публикации объявления на Kufar по Минску.',
'Начало наблюдения':'Когда приложение начало следить за этим лотом.',
'Срок размещения ≈':'От публикации до обнаружения исчезновения или последней подтверждённой активности.',
'Последняя проверка':'Когда приложение в последний раз проверяло это объявление.',
'Продажа ≈':'Примерный интервал между последней активностью и обнаружением исчезновения. Сверьте статус продажи.',
'Регион':'Местоположение, указанное в объявлении.',
'Возможно продано':'Лот перестал быть доступен. Явного подтверждения продажи нет.',
'Снято':'Объявления, снятые с публикации без подтверждения продажи.',
'Истёк срок':'Лоты, для которых закончился срок размещения.',
'Средняя начальная':'Среднее значение первых зафиксированных цен.',
'Перед продажей':'Средняя последняя известная цена предложения у проданных лотов.',
'Средний срок':'Среднее время от публикации до обнаружения подтверждённой продажи.',
'Снижение':'Среднее снижение цены относительно начальной за время наблюдения.',
'Дата и время':'Время сохранения результата проверки по Минску.',
'Событие':'Что изменилось на момент проверки или почему проверка не удалась.',
'Этап':names.stage,'Лот':'Откройте название для просмотра подробностей и расчёта.',
'Группа':'Значение, по которому объединены лоты в этом разделе отчёта.',
'Лотов':'Число объявлений в группе, включая ещё не проданные.',
'Продажа':names.sold,'Риски':'Признаки неисправности или проблем в тексте объявления.',
'Закрыть':'Закрыть окно и вернуться к предыдущему экрану.'
}
const switchHelp='Показывать пояснения при наведении мыши или переходе клавишей Tab. Настройка сразу сохраняется на этом устройстве.'
const metricSelector='.stats>div,.figures>span,.lot-stats>div,#market-metrics>div,.readings>div'
const selector='[data-count-for],button,a,input,select,textarea,summary,th,label,[role="option"],[role="separator"],.score,.rating,.lot-chart,.chart,.price2,.flags,.rate-box output,[id^="load-"].readings>div,'+metricSelector+','+Object.keys(ids).map(k=>'#'+k).join(',')
const clean=x=>(x||'').trim().replace(/\s+/g,' ')
function message(el){
 if(el.matches('[data-count-for]'))return el.getAttribute('aria-label')
 const {action:a,id:key,period}=el.dataset
 const title=clean(el.getAttribute('title'))||clean(el.getAttribute('aria-label'))
 const t=clean(el.textContent)
 if(el.matches('[data-help-switch]'))return switchHelp
 if(el.closest('#market-tabs'))return title
 if(el.matches('.filter-link'))return el.querySelector('.ai-progress')?sidebarUI.filterHint(el):title
 if(el.closest('#tabs')&&a){
 const folder=!!el.closest('.folder-line')
 return ({feed:title+' · Открыть общую ленту папки без повторов и отметить новые лоты просмотренными.',
 fold:'Раскрыть или свернуть список, сохранив отметки о новых объявлениях.',
 start:folder?'Запустить все остановленные фильтры папки. Уже работающие продолжат поиск.':ids['start-btn'],
 stop:folder?'Остановить работающие поиски этой папки. Найденные объявления останутся в ленте.':ids['stop-btn'],
 more:folder?'Переименовать, скопировать, выгрузить или удалить папку.':'Изменить, скопировать, выгрузить или удалить фильтр.'})[a]
 }
 if(a==='stage')return help[key]||'Показать сделки на всех этапах.'
 if(['tab','view','group'].includes(a))return help[key]
 if(a==='counter'&&el.dataset.id==='Не удалось оценить')return 'Уже обработанные объявления без подтверждённой стоимости. Поиск и сортировка сохранятся.'
 if(a==='reprice')return el.getAttribute('aria-label')
 if(a==='counter')return 'Открыть список и очистить строку поиска. '+help[el.querySelector('small')?.textContent||el.dataset.id]
 if(el.closest('.price-history')&&el.matches('th'))return ({'Объявление':'Название и ссылка на Kufar. В истории остаются и снятые объявления.','Было':'Цена до последнего изменения. Прочерк означает, что предыдущая цена неизвестна.','Последняя цена':'Последняя сохранённая цена предложения в BYN.','Изменение':'Разница в BYN между последней и предыдущей ценами.','Цена записана':'Когда Радар впервые зафиксировал текущую цену после последнего изменения.'})[t]
 if(a==='like'&&el.classList.contains('on'))return 'Лот уже сохранён. Открыть избранное для управления наблюдением.'
 if(actions[a])return actions[a]
 if(period)return 'Показать график и итоговые показатели за выбранный период. Сводка за последний час останется прежней.'
 if(ids[el.id])return ids[el.id]
 if(el.matches('label')){const field=el.control||el.querySelector('input,textarea,select,button');return field?message(field):''}
 if(el.matches('[data-label]'))return (ids[el.parentElement.querySelector('select')?.id]||'Отметьте один или несколько вариантов.')+' Выбрано: '+title
 if(names[el.name])return names[el.name]
 if(/^w[0-5]$/.test(el.name))return 'Вес фактора «'+['Скидка','Прибыль','Скорость','Состояние','Риски','Расстояние'][el.name[1]]+'». Чем больше значение, тем сильнее влияние на балл. Ноль отключает фактор.'
 if(el.matches(metricSelector)){
 const k=clean(el.querySelector('small')?.textContent||el.firstChild?.textContent).replace(/, %$/,'')
 if(el.closest('#market-metrics')){
 if(k==='Продано')return 'Число и доля подтверждённых продаж. Предполагаемые продажи считаются отдельно.'
 if(k==='Всего')return 'Лоты текущего аналитического фильтра без исключённых и корзины.'
 }
 return help[k]||labels[k]
 }
 if(el.matches('.score,.rating'))return help['Балл']
 if(el.matches('.price2'))return 'Цена продавца, прежняя цена при изменении и разница в процентах относительно медианы аналогов.'
 if(el.matches('.flags'))return t?'Признаки риска, срочности и совпадения с вашими интересами. Проверьте их в описании.':''
 if(el.matches('.lot-chart'))return 'По горизонтали — время наблюдения, по вертикали — цена в BYN. Наведите на точку, чтобы увидеть дату и цену.'
 if(el.matches('.chart'))return 'По горизонтали — время, по вертикали — число ответов. Голубая линия показывает все ответы, зелёная — успешные, красная — ограничения 429.'
 if(el.matches('[data-negative]'))return el.getAttribute('aria-pressed')==='true'?'Убрать лот из ЧС и разрешить ему снова попадать в выдачу.':'Перенести лот в ЧС. Он исчезнет из всех фильтров, аналитики и уведомлений.'
 if(el.matches('[data-favorite]'))return el.getAttribute('aria-pressed')==='true'?'Снять отметку избранного. После подтверждения есть три секунды для отмены.':actions.like
 if(el.matches('.lot-button'))return 'Посмотреть график цены, историю проверок, статус и сохранённые фотографии этого объявления.'
 if(el.matches('.lot-refresh'))return 'Запросить внеочередную проверку этого лота с учётом ограничений Kufar.'
 if(el.matches('.lot-note'))return actions.note
 if(el.matches('.market-exclude'))return el.classList.contains('restore')?'Вернуть лот в выдачу и статистику этого фильтра.':'Убрать из статистики этого фильтра. История сохранится во вкладке «Исключены».'
 if(el.matches('.rate-box input'))return el.closest('#favorite-frequency')?'Общий интервал проверки избранного от 1 до 1440 минут. По умолчанию 3 минуты.':'Задайте собственный интервал в минутах. Пустое поле возвращает общий интервал.'
 if(el.matches('.rate-box output'))return 'Ожидание следующей проверки. При ограничении Kufar приложение отложит запрос.'
 if(el.matches('.rate-box button'))return 'Убрать личный интервал и использовать общую частоту избранного.'
 if(el.matches('.phrase-add'))return 'Добавить введённую фразу в список. Можно нажать Enter.'
 if(el.matches('.phrase-remove'))return 'Убрать только эту фразу из условий поиска.'
 if(el.matches('.search-phrase'))return 'Добавьте слова или фразы, которые должны встречаться в объявлении.'
 if(el.matches('.exclude-phrase'))return 'Исключать объявления, содержащие эту фразу.'
 if(el.matches('.filter-popup input'))return 'Ввод сужает список вариантов. Условия поиска изменятся после выбора пункта.'
 if(el.matches('[role="option"]'))return 'Отметить или снять этот вариант. Можно выбрать несколько пунктов.'
 if(el.matches('[id$="-path"]'))return 'Папка для «'+clean(el.closest('.location')?.querySelector('label')?.textContent)+'». После сохранения приложение перенесёт существующие данные.'
 if(el.matches('.rail-actions .primary'))return 'Создать отдельный поисковый фильтр в каталоге.'
 if(el.matches('#lot-note textarea'))return names.note
 if(el.matches('[id^="msg-"]'))return ids.draft
 if(el.matches('#lot-report select'))return 'Изменить видимый интервал графика. Более ранние наблюдения останутся в истории.'
 if(el.matches('a'))return el.closest('.lot-gallery')?'Открыть сохранённую фотографию.':'Открыть исходное объявление в браузере.'
 if(el.matches('#deals th')&&t==='Прибыль')return 'Сумма продажи минус все затраты по сделке.'
 if(t==='Сбросить фильтры')return 'Вернуть исходные условия поиска для этого фильтра. Проверьте их перед следующим запуском.'
 if(t==='Отмена')return 'Закрыть окно без подтверждения действия.'
 if(el.matches('#favorite-confirm [value=remove]'))return 'Через три секунды лот исчезнет из избранного. До конца отсчёта удаление можно отменить.'
 if(el.matches('#deals th')&&t==='Затраты')return 'Фактическая цена покупки и внесённые расходы. Учитываются доставка, ремонт, продвижение и прочие затраты.'
 if(el.matches('th')&&t==='Продано')return 'Количество завершённых сделок с указанными суммами покупки и продажи.'
 if(el.matches('summary')&&el.closest('#contents'))return 'Раскрыть статистику сделок в разрезе «'+t+'».'
 if(el.matches('summary'))return labels[t]||'Раскрыть или скрыть подробности этого раздела.'
 if(el.matches('#archive-form button[type=submit]'))return 'Сохранить параметры архива и перенести данные для изменённых путей.'
 if(el.matches('#archive-close,#load-close,#lot-cancel'))return labels['Закрыть']
 if(el.matches('.lot-links button'))return 'Открыть папку этого объявления на ПК с сохранёнными фотографиями и описанием.'
 return labels[t]||help[t.replace(/,? %$/,'')]||labels[title]||title
}
const storageKey='kufar2.help'
let enabled=localStorage.getItem(storageKey)!=='off'
let anchor=null, delay, oldTitle, oldDescription, visible=false
const tip=document.createElement('div')
tip.id='kufar-help'
tip.setAttribute('role','tooltip')
tip.setAttribute('popover','manual')
tip.hidden=true
const switches=()=>document.querySelectorAll('input[data-help-switch]')
function sync(){for(const input of switches())input.checked=enabled}
sync()
document.addEventListener('change',e=>{
 if(!e.target.matches('input[data-help-switch]'))return
 enabled=e.target.checked
 localStorage.setItem(storageKey,enabled?'on':'off')
 sync()
 hide()
})
document.getElementById('filter-menu').addEventListener('beforetoggle',hide)
let scanInterval
function hide(){
 clearInterval(scanInterval)
 clearTimeout(delay)
 if(visible){
  if(tip.hidePopover&&tip.matches(':popover-open'))tip.hidePopover()
  tip.hidden=true
  tip.remove()
  if(oldDescription==null)anchor.removeAttribute('aria-describedby')
  else anchor.setAttribute('aria-describedby',oldDescription)
  visible=false
 }
 if(anchor&&oldTitle!=null&&anchor.getAttribute('title')==='')anchor.setAttribute('title',oldTitle)
 anchor=null
}
function show(text){
 if(!anchor?.isConnected||!anchor.getClientRects().length)return hide()
 const rect=anchor.getBoundingClientRect()
 if(rect.bottom<0||rect.top>=innerHeight)return hide()
 const parent=anchor.closest('dialog[open],[popover]')||document.body
 parent.append(tip)
 const dynamic=anchor.matches('[data-count-for],.filter-link')
 tip.style.whiteSpace=dynamic?'pre-line':''
 tip.textContent=dynamic?message(anchor):text
 if(anchor.matches('.filter-link')&&anchor.querySelector('.ai-progress')){
  scanInterval=setInterval(()=>{
   if(!anchor?.isConnected)return hide()
   const next=message(anchor)
   if(tip.textContent!==next)tip.textContent=next
  },1000)
 }
 tip.hidden=false
 if(tip.showPopover)tip.showPopover()
 oldDescription=anchor.getAttribute('aria-describedby')
 anchor.setAttribute('aria-describedby',[oldDescription,tip.id].filter(Boolean).join(' '))
 visible=true
 const w=tip.offsetWidth,h=tip.offsetHeight
 const left=Math.max(8,Math.min(innerWidth-w-8,rect.left+(rect.width-w)/2))
 const bottom=rect.bottom+10,top=rect.top-h-10
 const y=bottom+h<=innerHeight-8?bottom:top>=8?top:Math.max(8,Math.min(innerHeight-h-8,rect.top))
 tip.style.left=left+'px'
 tip.style.top=y+'px'
}
function target(node){
 if(document.querySelector('[aria-controls="filter-menu"][aria-expanded="true"]'))return null
 if(node instanceof Element && node.closest('#quick-tools,#model-desk,[data-model-launch]'))return null
 const el=node instanceof Element?node.closest(selector):null
 return el?.matches('label')&&el.control?el.control:el
}
function start(node){
 const el=target(node)
 if(el===anchor)return
 hide()
 if(!el)return
 const text=enabled?message(el):''
 oldTitle=el.getAttribute('title')
 if(!text&&oldTitle==null)return
 anchor=el
 if(oldTitle!=null)el.setAttribute('title','')
 if(text)delay=setTimeout(()=>show(text),400)
}
document.addEventListener('pointerover',e=>{if(e.pointerType!=='touch')start(e.target)},true)
document.addEventListener('pointerout',e=>{if(anchor&&target(e.relatedTarget)!==anchor)hide()},true)
document.addEventListener('focusin',e=>{
 if(e.target.matches(':focus-visible'))start(e.target)
},true)
document.addEventListener('focusout',hide,true)
for(const name of ['resize','blur','pointerdown','input','change'])window.addEventListener(name,hide,true)
window.addEventListener('scroll',()=>{
 if(!anchor)return
 if(!visible&&anchor===document.activeElement&&anchor.matches(':focus-visible'))return
 hide()
},true)
window.addEventListener('keydown',e=>{
 if(visible&&e.key==='Escape'){e.preventDefault();e.stopPropagation()}
 hide()
},true)
new MutationObserver(changes=>{
 if(anchor&&(!anchor.isConnected||anchor.closest('[hidden],dialog:not([open])')))hide()
 if(changes.some(x=>x.target.id==='contents'||x.target.id==='radar'))sync()
}).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['hidden','open']})
})()
