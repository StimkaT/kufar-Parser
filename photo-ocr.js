(()=>{
'use strict'
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const style=document.createElement('style')
style.textContent=`
#ocr-view,#ocr-settings{color:#dae6f5;background:#162337;border:1px solid #344964;border-radius:12px;padding:16px}
#ocr-view{width:min(1140px,94vw);max-height:90vh;overflow:auto;box-sizing:border-box}
#ocr-view::backdrop{background:#060e1aca}
#ocr-view button,#ocr-view input,#ocr-settings button,#ocr-settings input{background:#23374f;color:#e3efff;border:1px solid #425875;border-radius:7px;padding:7px}
#ocr-view button:hover,#ocr-view button[aria-current=true],#ocr-settings button:hover{border-color:#6adbbd;color:#81f1d0}
#ocr-view button,#ocr-settings summary,#ocr-settings button{cursor:pointer}
#ocr-view .bar,#ocr-settings .bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0}
#ocr-view .split{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:16px}
#ocr-view .sheet{position:relative;display:block;margin:auto;width:fit-content;max-width:100%}
#ocr-view img{display:block;width:auto;height:auto;max-height:62vh;max-width:100%;margin:auto}
#ocr-view mark{position:absolute;background:#ffd24033;outline:2px solid #ffcf46;pointer-events:none}
#ocr-view pre{max-height:230px;white-space:pre-wrap;overflow:auto;overflow-wrap:anywhere}
#ocr-view .warn{color:#ffcb78}
#ocr-view .pair{display:flex;gap:6px;align-items:center;margin:5px 0}
#ocr-view .pair input{min-width:0;flex:1}
#ocr-view .pair button:first-child{max-width:42%;overflow-wrap:anywhere}
#ocr-settings{margin:8px 0}
#ocr-settings input[type=number]{width:90px}
#ocr-settings input[type=checkbox]{width:auto}
#ocr-settings label{display:flex;align-items:center;gap:6px}
@media(max-width:770px){#ocr-view .split{grid-template-columns:1fr}#ocr-view img{max-height:37vh}}
`
document.head.append(style)
async function api(url='',body,method){
 const r=await fetch('/api/ocr'+url,body?{method:method||'PUT',headers:{'Content-Type':'application/json','X-Kufar':'2'},body:JSON.stringify(body)}:{})
 if(!r.ok)throw Error('Ошибка '+r.status+' · проверьте настройки и версию сервера')
 return r.json()
}
const settings=document.getElementById('ocr-settings')
async function load(){
 const el=settings.querySelector('div')
 const job=window.kBusy?.start(settings,'Загружаем параметры OCR')
 try{
 const d=await api(),c=d.settings
 el.innerHTML=`<p>Все доступные фото галереи сохраняются без уменьшения. Срок хранения не ограничен.</p>
 <p>Архив OCR · ${d.gb} ГБ · свободно ${d.free} ГБ<br>Распознано ${d.done} из ${d.count} · ожидают загрузки ${d.pending} · ${esc(d.status)}</p>
 ${[['auto','Автоматически распознавать новые и накопленные фото'],['qwen','Предлагать параметры через уже загруженную локальную Qwen']].map(([k,t])=>`<label><input data-opt="${k}" type="checkbox" ${c[k]?'checked':''}>${t}</label>`).join('')}
 <div class="bar">${[['depth','Фото на лот для OCR (0 — все)',0,500],['cpu','Пауза при загрузке CPU, %',10,100],['free','Резерв ОЗУ, МБ',1024,65536]].map(([k,t,min,max])=>`<label>${t}<input required type="number" min="${min}" max="${max}" data-opt="${k}" value="${c[k]}"></label>`).join('')}</div>
 <button type="button">Сохранить настройки OCR</button> <small></small>`
 el.querySelector('button').onclick=async()=>{
  for(const a of el.querySelectorAll('[data-opt]')){
   if(!a.reportValidity())return
   c[a.dataset.opt]=a.type==='checkbox'?a.checked:+a.value
  }
  const task=window.kBusy?.start(settings,'Сохраняем параметры OCR',{button:el.querySelector('button')})
  try{await api('',c);el.querySelector('small').textContent='Сохранено'}
  catch(e){el.querySelector('small').textContent=e.message}finally{task?.finish()}
 }
 }catch(e){el.textContent=e.message;job?.fail(e.message,load)}finally{job?.finish()}
}
settings?.addEventListener('toggle',()=>{if(settings.open)load();else window.kBusy?.stop(settings)})
const dialog=document.createElement('dialog')
dialog.id='ocr-view'
dialog.setAttribute('aria-label','Фото и распознавание характеристик')
document.body.append(dialog)
let data,uid,n,timer,version=0,caller,dirty=false
function flash(i){
 const b=data.pages[n]?.lines?.[i]?.box
 const tag=dialog.querySelector('mark')
 if(tag&&b)tag.style.cssText='left:'+100*b[0]+'%;top:'+100*b[1]+'%;width:'+100*b[2]+'%;height:'+100*b[3]+'%'
}
function draw(){
 const pages=data.pages,p=pages[n],lines=p?.lines||[],items=p?.traits||[]
 const values=Object.entries(data.accepted)
 dialog.innerHTML=`<div class="bar"><strong>Фото · №${esc(uid)}</strong>${window.dealBadge?.(uid)||""}<button type="button" data-run>Распознать фотографии</button><button type="button" data-refresh>Обновить</button><button style="margin-left:auto" type="button" data-close>Закрыть</button></div>
 <small role="status">${esc(data.status)} · Сохранено ${pages.filter(x=>x.hash).length} из ${pages.length}</small>
 <div class="bar">${pages.map((x,j)=>`<button data-index="${j}" aria-current="${n===j}">${j+1} ${x.retry?'↻':x.lines?'✓':'…'}</button>`).join('')}</div>
 <div class="split"><div>${p?.hash?`<a class="sheet" href="/api/ocr/photo/${p.hash}" target="_blank" rel="noopener"><img src="/api/ocr/photo/${p.hash}" alt="Фото ${n+1} в полном размере"><mark></mark></a>`:
 p?.retry?'Не удалось загрузить. Повтор запланирован.':p?'Ожидается загрузка':'Нет доступных фото. Ссылки появятся после получения данных объявления.'}
 <details><summary>Текст объявления и параметры</summary><pre>${esc(data.source)}</pre></details></div>
 <div><strong>${esc(p?.kind||'Распознавание')}</strong>
 <p>Проверь исходную строку на фото. Только подтверждённые значения участвуют в сравнении после пересчёта.</p>
 ${p?.kind?.startsWith('Магазин')?'<p class="warn">Возможно, это карточка магазина. Сверь модель с товаром продавца.</p>':''}
 ${items.map((t,i)=>`${t.conflict?'<div class="warn">Расхождение с описанием, другим фото или подтверждённым значением</div>':''}
 <div class="pair"><button data-line="${t.line}">${esc(t.key)} · ${Math.round(lines[t.line].score*100)}%</button><input aria-label="${esc(t.key)}" maxlength="100" value="${esc(t.value)}"><button data-accept="${i}">Подтвердить</button></div>`).join('')|| (p?.lines?'Параметры не найдены':'')}
 <details><summary>Распознанный текст · ${lines.length} строк</summary><div class="bar">${lines.map((l,i)=>`<button data-line="${i}">${esc(l.text)}</button>`).join('')}</div></details>
 ${values.length?'<h4>Подтверждено для Радара</h4>':''}
 ${values.map(([k,a],i)=>`<div class="bar"><button data-goto="${i}">${esc(k)} · ${esc(a.value)} · фото ${pages.findIndex(x=>x.hash===a.hash)+1}</button><button data-undo="${i}">Отменить</button></div>`).join('')}
 <small>Процент показывает уверенность чтения строки. Нажми на название параметра, чтобы увидеть его на фото.</small></div></div>`
 flash(items[0]?.line)
}
function error(e){dialog.querySelector('[role=status]').textContent=e.message}
async function refresh(run=false,manual=true){
 clearTimeout(timer)
 const v=++version
 const job=manual?window.kBusy?.start(dialog,'Загружаем фотографии и OCR'):null
 try{
 const d=await api('/'+uid,run?{}:null,'POST')
 if(v!==version||!dialog.open||dirty)return
 data=d
 draw()
 if(d.pages.some(p=>p.pending&&!p.retry))timer=setTimeout(()=>refresh(false,false),3500)
 }catch(e){if(version===v){error(e);job?.fail('Не удалось открыть фотографии',()=>refresh(false))}}finally{job?.finish()}
}
document.addEventListener('click',e=>{
 const b=e.target.closest('[data-ocr]')
 if(!b)return
 e.preventDefault();e.stopPropagation()
 uid=b.dataset.ocr;caller=b;n=0;dirty=false;data=null
 dialog.innerHTML='<button data-close>Закрыть</button><p role="status">Загрузка…</p>'
 dialog.showModal();refresh(true)
},true)
dialog.onclose=()=>{version++;clearTimeout(timer)}
dialog.oninput=()=>{dirty=true;clearTimeout(timer)}
dialog.onclick=async e=>{
 const b=e.target.closest('button')
 if(!b)return
 const x=b.dataset
 if('close' in x)return dialog.close()
 if(!data)return
 if('line' in x)return flash(+x.line)
 if(dirty&&!('accept' in x)&&!confirm('Сбросить несохранённые изменения OCR?'))return
 dirty=false
 if('run' in x||'refresh' in x)return refresh('run' in x)
 if('index' in x){n=+x.index;return draw()}
 const p=data.pages[n]
 if('goto' in x){
  const a=Object.values(data.accepted)[+x.goto]
  n=data.pages.findIndex(z=>z.hash===a.hash);draw();return flash(a.line)
 }
 let body
 if('accept' in x){
  const t=p.traits[+x.accept],value=b.previousElementSibling.value.trim()
  if(!value)return error(Error('Введите значение'))
  if((t.conflict||data.accepted[t.key]||p.kind.startsWith('Магазин'))&&!confirm('Проверено, что значение относится к этому товару?'))return
  body={...t,value,hash:p.hash}
 }else if('undo' in x){
  const [key,a]=Object.entries(data.accepted)[+x.undo]
  body={key,...a,value:''}
 }else return
 const v=++version
 const job=window.kBusy?.start(dialog,'Сохраняем характеристику',{button:b})
 try{
  const result=await api('/'+uid,body)
  if(v!==version)return
  data=result;draw()
  if(body.value)caller.dispatchEvent(new CustomEvent('ocrverified',{bubbles:true,detail:body}))
 }catch(err){error(err)}finally{job?.finish()}
}
})()
