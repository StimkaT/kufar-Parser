(()=>{
'use strict'
const roles={main:'Основная',backup:'Запасная',vision:'Анализ изображений'}
const tips={
 main:'Читает заголовок и описание, извлекает бренд, модель и характеристики для паспорта товара. Берёт новые объявления и задания из очереди.',
 backup:'Повторно разбирает текст после трёх неудачных попыток основной. В расширенном режиме помогает и при недоступности LoRA. Может готовить текстовые отчёты.',
 vision:'Читает маркировку, определяет бренд и модель по фото, когда текста недостаточно для оценки. Также работает в отчётах с фотографиями.'}
const modes={max:['Максимум','8 потоков, без дополнительной задержки'],balance:['Баланс','4 потока, резерв 512 МиБ, пауза 1 с'],eco:['Экономный','2 потока, резерв 1024 МиБ, пауза 5 с'],gpu:['Только GPU','Три модели ждут видеокарту. Подготовка данных остаётся на CPU.'],custom:['Свой','Ручные параметры']}
const actions={start:'Запустить',stop:'Пауза',restart:'Перезапустить',unload:'Выгрузить'}
const fmt=t=>new Date(t*1000).toLocaleTimeString('ru')
const mem=n=>n==null?'—':(n/2**30).toFixed(2)+' ГБ'
const el=(tag,txt,cls)=>{let e=document.createElement(tag);if(txt!=null)e.textContent=txt;if(cls)e.className=cls;return e}
const btn=(name,fn,title)=>{let b=el('button',name);b.type='button';b.onclick=fn;if(title)b.title=title;return b}
const root=el('section')
root.id='model-desk'

root.setAttribute('aria-label','Управление моделями ИИ')

const bar=el('div',null,'md-bar'), presets=el('div',null,'md-bar'), note=el('div',null,'md-note')
note.setAttribute('role','status')
let data,changing=false,seq=0,dirty=false
const advanced=el('details'),journal=el('details')
advanced.append(el('summary','Дополнительные настройки'))
journal.append(el('summary','Журнал и ошибки'))
const pause=btn('Пауза ИИ',()=>send('pause',!data.config.paused&&data.config.enabled),'Дождаться завершения текущего запроса. Парсер продолжит работу.')
bar.append(el('strong','Модели ИИ'),pause,btn('⚙',()=>{advanced.open=!advanced.open;if(advanced.open)advanced.scrollIntoView({block:'nearest'})},'Настройки'))
root.append(bar,presets,note)
const buttons={}
for(const [k,[name,tip]] of Object.entries(modes)){
 const b=buttons[k]=btn(name,()=>send('profile',k),tip)
 if(k==='custom')b.disabled=true
 presets.append(b)
}
function select(label,values,fn){
 const s=el('select');s.setAttribute('aria-label',label)
 for(const [k,v] of Object.entries(values))s.add(new Option(v,k))
 s.onchange=()=>fn(s.value)
 return s
}
const rows={}
const devs={auto:'Авто',gpu:'Только GPU',cpu:'Только CPU',off:'Отключена'}
for(const [r,name] of Object.entries(roles)){
 const row=el('div',null,'md-row'),title=el('div',null,'md-name'),tip=el('div',tips[r],'md-tip')
 tip.id='help-'+r;tip.hidden=true
 const info=btn('ⓘ',()=>{tip.hidden=!tip.hidden},tips[r])
 info.setAttribute('aria-label','Как работает '+name);info.setAttribute('aria-describedby',tip.id)
 title.append(el('b',name),info)
 const version=select(name+' · версия',{},v=>send('version',v,r))
 const device=select(name+' · устройство',devs,v=>send('device',v,r))
 const details=el('details'),state=el('summary'),metrics=el('div',null,'md-metrics'),ops=el('div',null,'md-bar')
 for(const [key,label] of Object.entries(actions))ops.append(btn(label,()=>send(key,null,r),key==='unload'?'Пауза и освобождение памяти до запуска':key==='restart'?'Выгрузить и заново загрузить при следующей задаче':'Применить на границе задач'))
 details.append(state,metrics,ops)
 rows[r]={version,device,state,metrics,details}
 row.append(title,version,device,details,tip)
 root.append(row)
}
const series=new Map(['run-166de9f6bbe1','run-ac2af1480cd3','run-c2c7766589ea','run-fa81acda059e'].map((n,i)=>[n,i]))
// Existing adapters retain their number when another adapter is archived.
try {
 const saved=JSON.parse(localStorage.getItem('kufar.modelNumbers.v1')||'[]')
 for(const id of saved)if(typeof id==='string'&&/^run-[a-z0-9]+$/.test(id)&&!series.has(id))series.set(id,series.size)
}catch{}
window.kModelRuns=runs=>{
 for(const x of [...runs].reverse())if(x.state==='Готово'&&!series.has(x.name))series.set(x.name,series.size)
 try{localStorage.setItem('kufar.modelNumbers.v1',JSON.stringify([...series.keys()]))}catch{}
}
const friendly=window.kModelLabel=n=>series.has(n)?'LoRA 1.'+series.get(n):
 /^run-/.test(n)?'LoRA · без номера':/^pilot\d+-lora$/.test(n)?'LoRA · пилот '+n.match(/\d+/)[0]:
 (n||'').replace(/^qwen3-vl:/,'Qwen Vision · ').replace(/^qwen3:/,'Qwen 3 · ').replace(/(\d)b(?=-|$)/,'$1B').replace('-instruct',' Instruct')
// ID, matched fields, expected fields, formatted answers, cases, seconds per case, MiB
const checks=Object.fromEntries([
 ["run-ac2af1480cd3", 13, 20, 6, 6, 9.98, 3290],
 ["run-166de9f6bbe1", 12, 20, 6, 6, 10.08, 3278],
 ["run-c2c7766589ea", 7, 20, 6, 6, 7.94, 3279],
 ["run-fa81acda059e", 9, 20, 6, 6, 9.31, 3282],
 ["qwen3:4b", 12, 76, 20, 20, 5.81, 2749],
 ["qwen3:1.7b", 13, 76, 20, 20, 2.97, 1573],
 ["qwen3-vl:4b-instruct", 1, 2, 2, 2, 45.8, 3427]
].map(row=>[row[0],row]))
const dates={'run-166de9f6bbe1':'22.12.2026','run-ac2af1480cd3':'22.12.2026','run-c2c7766589ea':'22.12.2026','run-fa81acda059e':'23.12.2026','qwen3:4b':'2026-12-21','qwen3:1.7b':'2026-12-21','qwen3-vl:4b-instruct':'2026-12-23'}
function checked(m){
 if(dates[m.id]&&dates[m.id]!==m.date)return null
 return checks[m.id]
}
function compare(role,list){
 const rows=list.map(m=>checked(m))
 if(!rows.length||rows.some(x=>!x||!x[2]||!x[4]||!x[5]||!x[6]))return {}
 if(rows.some(x=>x[2]!==rows[0][2]||x[4]!==rows[0][4]))return {}
 if(list.length===1)return {}
 const minTime=Math.min(...rows.map(x=>x[5])),minRam=Math.min(...rows.map(x=>x[6]))
 const points=rows.map(([id,hits,total,ok,count,seconds,mb])=>[id,45*hits/total+25*ok/count+20*minTime/seconds+10*minRam/mb])
 points.sort((a,b)=>b[1]-a[1])
 return {winner:points[0][1]>points[1][1]?points[0][0]:null,scores:Object.fromEntries(points)}
}
const tests=el('details'),results=el('div',null,'md-results')
tests.append(el('summary','Сравнение версий и результаты проверки'),el('p','Контрольный срез · 24.12.2026. CPU, для LoRA — единый тест INT8. В рабочем режиме GPU доступен только для отмеченных версий. Время указано без первой загрузки. На GPU порядок по скорости может отличаться. Небольшая выборка даёт предварительный результат.'),
 el('p','До 45 баллов за найденные эталонные признаки, 25 за ответы в правильном формате, 20 за скорость и 10 за экономию памяти. Пропущенные признаки снижают первый показатель. Правильный формат сам по себе не гарантирует точность. Скорость и память сравниваются с лучшими в своей группе. Для единственной версии указана проверка без сравнения.'),results)
function newest(list){
 return list.length>1&&list[0].date!==list[1].date?list[0]:null
}
function label(m,n,rank,newest){
 return (m.id===rank.winner?'★ ':'')+(m.id===n?'✓ ':'')+friendly(m.id)+(m===newest?' · новейшая':'')+(m.gpu===false?' · CPU':'')
}
function renderResults(d){
 const key=JSON.stringify([d.models,...Object.keys(roles).map(r=>d.config[r])])
 if(results.dataset.key===key)return
 results.dataset.key=key
 results.replaceChildren()
 for(const [role,title] of Object.entries(roles)){
  const list=d.models[role],rank=compare(role,list)
  for(const m of list){
   const item=el('div',null,'md-result'),x=checked(m)
   item.append(el('small',title+' · '+m.date),el('b',label(m,d.config[role],rank,newest(list)),rank.winner===m.id?'md-best':''))
   if(x){
    const [,hits,total,ok,count,seconds,mb]=x
    item.append(el('small',(role==='vision'?'Модель по фото':'Признаки')+' · '+hits+'/'+total+' ('+Math.round(100*hits/total)+'%) · ошибок формата '+(count-ok)+' из '+count),
     el('small',seconds.toFixed(2)+' с/лот · '+mb+' МиБ'+(role==='main'?' пик процесса':' модель')),
     el('small',list.length===1?'Единственная версия, без звезды · по одному фото на товар. Отдельная проверка с тремя фото Makita на CPU завершилась ошибкой HTTP 500.':rank.scores?rank.scores[m.id].toFixed(1)+' из 100':'Сравнение неполное'))
   }else item.append(el('small','Не проверена'))
   item.append(el('small',(m.gpu===false?'CPU':'CPU / GPU')+' · ID '+m.id))
   results.append(item)
  }
 }
}
const legend=el('p','★ Лидер сравнения   ·   ✓ Выбрана   ·   Новейшая по дате добавления. Для смены версии GPU на CPU сначала выберите Авто или Только CPU. Откройте статус для управления.')
const form=el('form'),fields={}
for(const [k,label,options] of [
 ['threads','Потоки CPU',[1,2,4,6,8]],['memory','Лимит обработчика, ГБ',[3,4,5,6,7,8,9,10,11,12]],
 ['reserve','Резерв VRAM, МиБ',[0,256,512,1024,1536,2048,3072,4096]],['idle','Выгрузка при простое, с',[0,15,30,60,90,120,180,300,600]],
 ['delay','Пауза между циклами, с',[0,1,2,3,5,10,15,30]],
 ['priority','Приоритет',{fair:'Поровну',...roles}],
 ['fallback','Подключать резерв',{available:'После 3 попыток или при недоступности',three:'После 3 попыток',never:'Без автоподмены'}]]){
 const wrap=el('label',label)
 let s=fields[k]=select(label,Array.isArray(options)?Object.fromEntries(options.map(x=>[x,x])):options,()=>{dirty=true})
 wrap.append(s);form.append(wrap)
}
const save=el('button','Применить')
form.append(save)
form.onsubmit=e=>{e.preventDefault();send('settings',Object.fromEntries(Object.entries(fields).map(([k,s])=>[k,['priority','fallback'].includes(k)?s.value:+s.value])))}
advanced.append(form,el('p','Лимит памяти для LoRA — от 10 ГБ. Резерв может выгружаться раньше, чтобы освободить GPU. Ручная настройка меняет профиль.'))
const log=el('div',null,'md-metrics');journal.append(log)
const foot=el('p')
root.append(legend,tests,advanced,journal,foot)
function paint(d){
 window.kBookRecord?.('models',d.config)
 data=d
 note.textContent=note.textContent==='Состояние ИИ недоступно'?'':note.textContent
 renderResults(d)
 const c=d.config,g=d.gpu,paused=c.paused||!c.enabled
 const text=['ИИ',paused?'Пауза':modes[d.mode][0],d.cpu==null?'CPU —':'CPU '+d.cpu+'%', g?'GPU '+g.gpu+'%':'GPU —',g?'VRAM '+((g.total-g.free)/1024).toFixed(1)+'/'+(g.total/1024).toFixed(1)+' ГБ':'VRAM —','Очередь '+d.queue].join(' · ')
 document.querySelectorAll('[data-model-launch]').forEach(b=>{b.removeAttribute('aria-expanded');b.setAttribute('aria-haspopup','dialog');b.textContent=text;b.setAttribute('aria-label','Управление моделями · '+text)})
 const legacy=document.querySelector('#ai-model')
 if(root.isConnected&&legacy&&!legacy.dataset.edited){
  const f=legacy.elements
  if(c.main&&![...f.adapter.options].some(o=>o.value===c.main))f.adapter.add(new Option(friendly(c.main),c.main))
  if([...f.adapter.options].some(o=>o.value===c.main))f.adapter.value=c.main
  f.memory.min=c.main?'10':'3'
  f.memory.value=c.memory
  f.enabled.checked=c.enabled
  f.gpu.checked=c.gpu
 }
 pause.textContent=paused?'Продолжить':'Пауза ИИ'
 for(const [k,b] of Object.entries(buttons)){
  b.setAttribute('aria-pressed',String(k===d.mode));b.hidden=k==='custom'&&d.mode!==k
 }
 const events=d.log.map(([t,op,r,v])=>[t,(roles[r]||'ИИ')+' · '+(actions[op]||{pause:v?'Пауза':'Продолжить',profile:modes[v]?.[0],settings:'Настройки',device:devs[v],version:friendly(typeof v==="string"?v:"")}[op]||op)])
 for(const [r,{version,device,state,metrics}] of Object.entries(rows)){
  const s=d.stats[r],list=d.models[r],n=c[r],chosen=list.find(x=>x.id===n)
  if(r==='main'&&s.resident)s.loaded+=' · '+friendly(s.resident)+(s.rss?' · ОЗУ '+mem(s.rss):'')
  const key=JSON.stringify([list,n])
  if(version.dataset.key!==key&&document.activeElement!==version){
   version.replaceChildren()
   if(!chosen)version.add(new Option(n?friendly(n)+' · недоступна':'Нет версии',n))
   const rank=compare(r,list)
   for(const m of list){
    const text=label(m,n,rank,newest(list))
    const o=new Option(text,m.id)
    const result=checked(m)
    o.title=text+' · '+m.date+' · '+m.id+(result?' · совпадений '+result[1]+'/'+result[2]+' · '+result[5]+' с/лот · ошибок формата '+(result[4]-result[3])+'/'+result[4]:' · не проверена')
    version.add(o)
   }
   version.dataset.key=key
  }
  if(document.activeElement!==version)version.value=n
  if(document.activeElement!==device)device.value=c[r+'Off']?'off':c[r+'Device']
  const gpuOnly=c[r+'Device']==='gpu'&&!c[r+'Off']
  for(const opt of version.options)opt.disabled=gpuOnly&&list.some(x=>x.id===opt.value&&x.gpu===false)
  for(const opt of device.options)opt.disabled=opt.value==='gpu'&&chosen?.gpu===false
  version.title=gpuOnly&&list.some(x=>x.gpu===false)?'Для версий CPU сначала выберите Авто или Только CPU':friendly(n)
  const recent=s.start&&Date.now()/1000-s.start<90
  const reason=s.busy?'Обработка · '+s.task:paused||c[r+'Pause']?'Пауза':c[r+'Off']?'Отключена':!chosen?'Версия недоступна':recent&&s.error&&!s.reason?s.error:r==='backup'&&c.fallback==='never'?'Автоподмена выключена':s.reason|| (s.queue?'В очереди · '+s.queue:'Ожидание заданий')
  state.textContent=s.busy?'● Работает':reason
  state.title=reason;state.className=s.busy?'md-live':''
  const detail=[reason,'Устройство в памяти · '+(s.loaded||'—')+'   /   Очередь · '+s.queue,
    r==='main'&&chosen?.gpu===false?'Для этой версии доступен только CPU.':'',
    'За час · '+(s.count||0)+' обработок   /   Среднее · '+(s.avg??'—')+' с',
    chosen?'Версия от '+chosen.date+(chosen.scores?' · корректный JSON '+chosen.scores[0]+'/'+chosen.control:''):'',
    s.start?'Последний запуск · '+fmt(s.start)+' · '+friendly(s.model)+' · '+s.task+' · '+(s.device||'устройство не измерено'):'',
    s.size?'Видеопамять '+mem(s.vram)+' · ОЗУ '+mem(s.size-s.vram):'',
    s.errors?.length?'Последняя ошибка или задержка · '+fmt(s.errors[0][0])+' '+s.errors[0][1]:'']
  metrics.textContent=detail.filter(Boolean).join('\n')
  for(const [t,e] of s.errors||[])events.push([t,roles[r]+' · '+e])
 }
 log.textContent=events.sort((a,b)=>b[0]-a[0]).map(([t,msg])=>fmt(t)+'   '+msg).join('\n')||'Событий пока нет'
 if(!dirty)for(const [k,s] of Object.entries(fields))if(document.activeElement!==s)s.value=c[k]
 foot.textContent='ОЗУ системы '+(d.ram??'—')+'% · Обработчик '+(d.worker??'—')+' ГБ · '+(d.online?'Ollama подключена':'Нет связи с Ollama')+' · '+new Date().toLocaleTimeString()
}
async function refresh(){
 if(changing)return
 const id=++seq
 try{
  const res=await fetch('/api/models',{cache:'no-store'})
  if(!res.ok)throw Error('Состояние ИИ недоступно')
  const d=await res.json()
  if(seq===id)paint(d)
 }catch(e){if(id===seq){note.textContent=e.message;document.querySelectorAll('[data-model-launch]').forEach(b=>b.textContent='ИИ · нет данных')}}
}
async function send(action,value,role){
 if(changing||!data)return
 if(['profile','settings','device','version','pause','start'].includes(action)&&document.querySelector('#ai-model')?.dataset.edited){note.textContent='Сохраните изменения формы Радара или обновите вкладку';return}
 if(action==='profile'&&dirty&&!confirm('Заменить несохранённые настройки профилем?'))return
 changing=true;seq++;note.textContent='Применяем…'
 try{
  const res=await fetch('/api/models',{method:'POST',headers:{'Content-Type':'application/json','X-Kufar':'2'},body:JSON.stringify({action,value,role})})
  const reply=await res.json()
  if(!res.ok)throw Error(reply.detail||'Не удалось сохранить')
  if(action==="profile"||action==="settings")dirty=false
  note.textContent='Сохранено · применяется между заданиями'
 }catch(e){note.textContent=e.message}
 finally{changing=false;document.activeElement?.blur();await refresh()}
}
window.kMountModels=panel=>{
 panel.prepend(root)
 refresh()
}
document.addEventListener('click',e=>{
 if(e.target.closest('[data-model-launch]'))window.kOpenModels?.()
})
window.kGPUConflict=id=>data?.config.mainDevice==='gpu'&&!data.config.mainOff&&!data.models.main.find(m=>m.id===id)?.gpu
async function poll(){
 if(!document.hidden)await refresh()
 setTimeout(poll,root.closest('dialog[open]')?3500:10000)
}
poll()
})()
