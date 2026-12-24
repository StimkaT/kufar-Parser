const TEST_AD={ad_id:'1101097247',subject:'ТЕСТ: отправка сообщения на Kufar',description:'Тестовый лот для проверки отправки',price_byn:0,list_time:'',area_name:'Тестовое объявление',ad_link:'https://www.kufar.by/item/1101097247',image_url:null,pinned:true};
let profile='',renderedKey='',toastTimer,filters=[];
const templates={'Недвижимость':['Количество комнат','Площадь, м²','Этаж','Год постройки'],'Авто и запчасти':['Марка','Модель','Год выпуска','Пробег, км'],'Бытовая техника':['Бренд','Тип/модель','Объём/мощность'],'Компьютерная техника':['Производитель','Модель','ОЗУ/накопитель'],'Телефоны и планшеты':['Бренд','Модель','Объём памяти'],'Электроника':['Бренд','Модель','Характеристика'],'Ремонт и стройка':['Тип/материал','Бренд'],'Мебель':['Тип мебели','Материал'],'Все для дома':['Тип товара','Бренд'],'Сад и огород':['Тип товара','Бренд'],'Женский гардероб':['Размер','Бренд','Цвет'],'Мужской гардероб':['Размер','Бренд','Цвет'],'Всё для детей и мам':['Возраст/рост','Размер','Бренд'],'Красота и здоровье':['Назначение','Бренд'],'Хобби, спорт и туризм':['Вид/тип','Бренд','Размер'],'Услуги':['Вид услуги','Исполнитель'],'Работа':['Должность','График'],'Животные':['Порода/вид','Возраст'],'Готовый бизнес и оборудование':['Сфера/тип','Состояние'],'Свадьба и праздники / Прочее':['Тип товара','Цвет/размер']};
function toast(message,ok){const t=document.querySelector('#toast');t.textContent=message;t.className=ok?'show ok':'show bad';clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.className='',4500)}
function esc(x){const d=document.createElement('div');d.textContent=x??'';return d.innerHTML}
function attrEsc(x){return esc(x).replaceAll('"','&quot;')}
const foundByProfile = new Map();

const sidebarDeals = new Map();
window.sidebarCount = id => {
  const {hot,total}=sidebarDeals.get(id)??{hot:0,total:0};
  return hot+'/'+total;
};
window.sidebarHint = id => {
  const [hot,total]=window.sidebarCount(id).split('/');
  return 'Выгодных — '+hot+'\nДля покупки — '+total;
};
window.showSidebarDeals = counts => {
  sidebarDeals.clear();
  for(const [id,pair] of counts)sidebarDeals.set(id,pair);
  updateCounts({});
};
function updateCounts(counts,reset=false) {
  for (const [id,count] of Object.entries(counts)){
    foundByProfile.set(id,count);
    if(reset&&count===0)sidebarDeals.delete(id);
  }
  for(const el of document.querySelectorAll('#tabs [data-count-for]')){
    const id=el.dataset.countFor, value=window.sidebarCount(id);
    if(el.textContent!==value)el.textContent=value;
    const hint=window.sidebarHint(id);
    if(el.getAttribute('aria-label')!==hint)el.setAttribute('aria-label',hint);
  }
}

function showLoaded(count) {
  document.getElementById('shown-count').textContent = profile ? '(' + count + ')' : '';
}

function showTotals() {
  const count = document.body.classList.contains('inline-feed') ? Number(document.getElementById('radar').dataset.loaded||0) : loaded;
  showLoaded(count);
  const el = document.getElementById('feed-totals');
  if (el) el.textContent = 'Найдено: ' + total + ' | Загружено: ' + count;
}

function renderTabs(){ sidebarUI.render(); }
const field = id => document.getElementById('f-' + id);
function selectedGroups(parent, child) {
  const groups = Object.fromEntries([...field(parent).selectedOptions].map(o=>[o.value, []]));
  for (const o of field(child).selectedOptions) groups[o.dataset.parent]?.push(o.value);
  return groups;
}
function restoreParents(id, groups) {
  const select = field(id);
  for (const name of Object.keys(groups)) {
    if (![...select.options].some(o=>o.value===name)) select.add(new Option(name,name));
  }
  for (const o of select.options) o.selected = Object.hasOwn(groups, o.value);
}
function makeChildren(parent, child, groups, items) {
  const select = field(child);
  select.replaceChildren();
  for (const root of field(parent).selectedOptions) {
    const group = document.createElement('optgroup');
    group.label = root.text;
    const saved = new Set((groups[root.value] || []).map(String));
    const choices = items(root.value);
    for (const value of saved) {
      if (!choices.some(x=>x.value===value)) choices.push({name:value, value});
    }
    for (const item of choices) {
      const o = new Option(item.name, item.value, false, saved.has(item.value));
      o.dataset.parent = root.value;
      o.dataset.cat = item.cat || '';
      o.dataset.params = JSON.stringify(item.params || {});
      group.append(o);
    }
    if (group.children.length) select.append(group);
  }
  select.disabled = !select.options.length;
}
function sectionChanged(groups=selectedGroups('section','subcategory')) {
  makeChildren('section','subcategory',groups, name =>
    (CATEGORY_TREE.find(c=>c.name===name)?.subcategories || []).map(x =>
      typeof x==='string' ? {name:x,value:x} : {...x,value:x.name}));
  subcategoryChanged();
}
function subcategoryChanged() {
  const multi = field('section').selectedOptions.length>1 || field('subcategory').selectedOptions.length>1;
  const option = multi ? null : field('subcategory').selectedOptions[0];
  field('category').disabled = multi;
  field('category').value = option?.dataset.cat || '';
  field('category-params').value = option?.dataset.params || '{}';
  renderCategoryOptions();
}
function initRegionOptions() {
  const roots = REGION_DATA.filter(x=>x.type==='area'||(x.type==='city' && x.labels?.ru==='Минск'));
  field('region').replaceChildren(...roots.map(x=>new Option(x.labels.ru,String(x.region))));
}
function regionChanged(groups=selectedGroups('region','area')) {
  purchaseHint()
  makeChildren('region','area',groups, region=>{
    const names = new Map();
    for (const item of REGION_DATA) {
      if (String(item.region)!==region || item.area==null || !item.labels?.ru) continue;
      const code=String(item.area);
      if (!names.has(code)) names.set(code,new Set());
      names.get(code).add(item.labels.ru);
    }
    return [...names].map(([value,set])=>({value,name:[...set].join(' / ')}));
  });
}
function purchaseOptions(){
  const options=new Map([['5:144','Фаниполь'],['uruchye','Уручье']])
  for(const item of REGION_DATA){
    if(item.area&&item.bbox&&['city','urban_settlement','working_village','district'].includes(item.type)){
      options.set(item.region+':'+item.area,item.labels.ru)
    }
  }
  return options
}
function purchaseCircles(){
  const circles={}
  for(const row of document.getElementById('purchase-list').children){
    const key=row.querySelector('select').value
    const radius=row.querySelector('input')
    if(!radius.checkValidity())throw Error('Укажите радиус больше 0 и до 1000 км')
    if(Object.hasOwn(circles,key))throw Error('Этот центр уже выбран')
    circles[key]=radius.valueAsNumber
  }
  return circles
}
function purchaseHint(){
  const all=!field('region').selectedOptions.length&&!document.getElementById('purchase-list').children.length
  const hint=document.getElementById('purchase-hint')
  hint.textContent=all?'Все регионы':'Регион и город добавляются к кругам'
  const button=field('region').previousElementSibling
  if(!field('region').selectedOptions.length&&button?.matches('button.filter-choice')){
    button.textContent=button.title=all?'Вся Беларусь':'Только круги'
  }
}
function addPurchaseZone(key,km){
  const row=document.createElement('div')
  row.style.cssText='display:flex;align-items:end;gap:6px;max-width:100%'
  const center=document.createElement('select')
  for(const [id,title] of purchaseOptions())center.add(new Option(title,id,false,id===key))
  const radius=document.createElement('input')
  Object.assign(radius,{type:'number',required:true,min:'0.01',max:'1000',step:'any',value:km})
  radius.style.width='90px'
  for(const [name,input] of [['Центр',center],['Радиус, км',radius]]){
    const label=document.createElement('label')
    label.append(name,input)
    row.append(label)
  }
  const remove=document.createElement('button')
  remove.type='button'
  remove.textContent='×'
  remove.title='Удалить зону'
  remove.onclick=()=>{row.remove();purchaseHint();changed(0)}
  row.append(remove)
  document.getElementById('purchase-list').append(row)
}
function editWords(host,label,values=[],negative=false){
  host.replaceChildren()
  const input=document.createElement('input'), add=document.createElement('button')
  input.placeholder='Фраза или слово'
  input.setAttribute('aria-label',label)
  add.type='button';add.className='rule-add';add.textContent='+'
  add.setAttribute('aria-label','Добавить · '+label)
  const row=document.createElement('div'), tags=document.createElement('div')
  row.className='phrase-row';tags.className='phrase-summary'
  row.append(input,add);host.append(label,row,tags)
  const words=[...values]
  host.values=()=>[...new Set([...words,input.value.trim()].filter(Boolean))]
  function draw(){
    tags.replaceChildren()
    words.forEach((value,i)=>{
      const tag=document.createElement('span'),del=document.createElement('button')
      tag.className='phrase-chip '+(negative?'exclude':'include')
      del.className='phrase-remove';del.type='button';del.textContent='×'
      del.setAttribute('aria-label','Удалить '+value)
      del.onclick=()=>{words.splice(i,1);draw();changed(0)}
      tag.onclick=e=>{
        if(e.target!==tag||input.value.trim())return
        input.value=words.splice(i,1)[0];draw();input.focus()
      }
      tag.append(value,del);tags.append(tag)
    })
  }
  add.onclick=()=>{
    if(!input.value.trim())return
    if(!words.includes(input.value.trim()))words.push(input.value.trim())
    input.value='';draw();changed(0);input.focus()
  }
  input.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();add.click()}}
  draw()
}
function numeric(el){
  if(el.validity.badInput||!el.checkValidity())throw Error('Проверьте поле «'+el.parentElement.textContent.trim()+'»')
  return el.value===''?null:el.valueAsNumber
}
function fieldCatalog(code,section,sub){
  const tree=typeof CATEGORY_TREE==='undefined'?[]:CATEGORY_TREE
  const items=tree.find(x=>x.name===section)?.subcategories||[]
  let parent=''
  if(!code&&sub&&items.some(entry=>entry.name===sub)){
    for(const entry of items){
      if(entry.cat)parent=entry.cat
      if(entry.name===sub)break
    }
  }
  const dict=window.KUFAR_FIELDS||{}
  const id=code||parent
  if(Object.hasOwn(dict,id))return dict[id]
  // Linked category names may have no explicit category code.
  const common={rtr:['Тип оплаты',{'1':'Цена','2':'Бесплатно'}]}
  if(!section||code)return common
  const bySection=window.KUFAR_CODES?.[section]||{}
  const params=items.find(entry=>entry.name===sub)?.params||{}
  for(const key of Object.keys(params)){
    for(const cat of Object.values(bySection)){
      const spec=dict[cat]?.[key]
      if(spec){common[key]=spec;break}
    }
  }
  return common
}
const splitKufar=v=>v.startsWith('v.or:')?v.slice(5).split(','):[v]
window.kufarParameterText=(f,key,value)=>{
  const definitions=fieldCatalog(f.category,f.section,f.subcategory)
  const info=Object.hasOwn(definitions,key)?definitions[key]:null
  const parts=splitKufar(String(value))
  return (info?.[0]||key)+' — '+parts.map(v=>info&&Object.hasOwn(info[1],v)?info[1][v]:v).join(', ')
}
let openSubcategories
function visibleCategories(f,groups){
  if(Object.keys(groups).length||!f.category)return groups
  // Older profiles store a code and a list of parameter values instead of names.
  for(const [section,codes] of Object.entries(window.KUFAR_CODES||{})){
    const label=Object.keys(codes).find(name=>codes[name]===String(f.category))
    if(!label)continue
    const entries=Object.entries(f.category_params||{})
    if(entries.length===1){
      const [key,raw]=entries[0], labels=window.KUFAR_FIELDS?.[f.category]?.[key]?.[1]
      const children=splitKufar(String(raw)).map(value=>labels?.[value])
      const menu=CATEGORY_TREE.find(item=>item.name===section)?.subcategories||[]
      if(children.every(name=>name&&menu.some(x=>(x.name||x)===name)))return {[section]:children}
    }
    return {[section]:[label]}
  }
  return groups
}
function categoryRows(f,groups){
  const box=document.getElementById('category-rows')
  box.replaceChildren()
  const rows=[]
  function syncChoices(){
    const chosen=new Set(rows.map(r=>r.section.value).filter(Boolean))
    for(const {section} of rows){
      for(const opt of section.options)opt.disabled=!!opt.value&&!opt.selected&&chosen.has(opt.value)
    }
    rows[0].action.disabled=rows.some(r=>!r.section.value)||chosen.size>=CATEGORY_TREE.length
  }
  function commit(){
    const selected={}
    for(const {section,sub} of rows){
      if(section.value)selected[section.value]=[...sub.selectedOptions].map(o=>o.value)
    }
    restoreParents('section',selected)
    sectionChanged(selected)
    syncChoices()
  }
  function add(name='',saved=[]){
    const row=document.createElement('div')
    row.className='category-row'
    row.innerHTML='<label>Категория<select aria-label="Категория"></select></label><button class="row-action" type="button"></button><label class="subcategory-field">Подкатегории<button class="filter-choice" type="button" aria-haspopup="listbox" aria-expanded="false"></button></label>'
    const section=row.querySelector('select'), trigger=row.querySelector('.filter-choice'),action=row.querySelector('.row-action')
    const sub=document.createElement('select')
    sub.multiple=true
    const first=!rows.length
    const entry={section,sub,action}
    rows.push(entry)
    section.add(new Option(first?'Все категории':'Выберите категорию',''))
    for(const title of new Set([...CATEGORY_TREE.map(c=>c.name),...Object.keys(groups)]))section.add(new Option(title,title))
    section.value=name
    function caption(){
      const names=[...sub.selectedOptions].map(o=>o.text)
      trigger.disabled=!sub.options.length
      trigger.textContent=names.length?names[0]+(names.length>1?' +'+(names.length-1):''):'Все подкатегории'
      trigger.title=!section.value?'Сначала выберите категорию':names.join(', ')||'Все подкатегории'
      trigger.setAttribute('aria-label','Подкатегории '+section.value+' — '+trigger.title)
    }
    function fill(values){
      const items=CATEGORY_TREE.find(c=>c.name===section.value)?.subcategories||[]
      const names=new Set([...items.map(x=>x.name||x),...values])
      sub.replaceChildren(...[...names].map(n=>new Option(n,n,false,values.includes(n))))
      caption()
    }
    fill(saved)
    action.textContent=first?'+':'−'
    action.title=first?'Добавить категорию':'Убрать категорию'
    action.setAttribute('aria-label',action.title)
    action.onclick=()=>{
      if(first){add().focus();return}
      rows.splice(rows.indexOf(entry),1)
      row.remove()
      if(section.value){commit();changed(0)}else syncChoices()
    }
    section.onchange=()=>{
      if(first&&!section.value&&rows.length>1){
        const other=rows[1],values=[...other.sub.selectedOptions].map(o=>o.value)
        section.value=other.section.value
        other.section.closest('.category-row').remove()
        rows.splice(1,1)
        fill(values);commit();return
      }
      fill([])
      commit()
    }
    trigger.onclick=()=>openSubcategories(sub,trigger,'Подкатегории · '+section.value)
    trigger.onkeydown=e=>{if(['ArrowDown','ArrowUp'].includes(e.key)){e.preventDefault();trigger.click()}}
    sub.onchange=()=>{caption();commit();changed(0)}
    box.append(row)
    syncChoices()
    return section
  }
  for(const [name,values] of Object.entries(visibleCategories(f,groups)))add(name,values)
  if(!rows.length)add()
}
function editedParameters(){
  return JSON.parse(field('category-params').value||'{}')
}
function ruleFields(f){
  const el=id=>document.getElementById(id)
  field('min').value=f.min_price_byn??''
  field('max').value=f.max_price_byn??''
  const limits=el('profile-limits'),box=limits.querySelector('.fields')
  box.replaceChildren()
  const l=f.limits
  limits.hidden=!l
  if(!l)return
  function control(label,key,check=false){
    const wrapper=document.createElement('label'),input=document.createElement('input')
    input.dataset.key=key
    input.type=check?'checkbox':'number'
    if(check){input.checked=l[key];wrapper.append(input,' '+label)}
    else{input.min='0';input.step='any';input.value=l[key]??'';wrapper.append(label,input)}
    box.append(wrapper)
  }
  const mowing=f.spec.startsWith('mow_')
  control(mowing?'Отбирать технику для покоса':f.spec==='2_2'?'Проверять мощность':'Проверять диаметр','enabled',true)
  if(mowing)control('Исключать запчасти','skip_parts',true)
  if(f.spec==='mow_work')control('Champion только с Briggs или Honda','require_engine',true)
  else{
    const unit=f.spec==='2_2'?'кВт':f.spec==='4_3'?'дюймы':'BYN'
    control('От, '+unit,'minimum');control('До, '+unit,'maximum')
    if(mowing){
      control('Самоходные до, BYN','driven')
      const host=document.createElement('div');host.id='service-words';box.append(host)
      editWords(host,'Признаки ремонта от верхней границы',l.triggers)
    }
  }
}
function editedRules(payload,current){
  const el=id=>document.getElementById(id)
  if(current?.limits){
    const l=payload.limits={...current.limits}
    for(const input of document.querySelectorAll('#profile-limits [data-key]')){
      l[input.dataset.key]=input.type==='checkbox'?input.checked:numeric(input)
    }
    if(el('service-words'))l.triggers=el('service-words').values()
  }
  const low=numeric(field('min')),high=numeric(field('max'))
  if(low!=null&&high!=null&&low>high)throw Error('Минимальная цена выше максимальной')
  return payload
}
function restoreChoices(f={}) {
  const cats = Object.keys(f.categories||{}).length ? f.categories :
    f.section ? {[f.section]:f.subcategory?[f.subcategory]:[]} : {};
  const regions = f.purchase?.regions ?? (Object.keys(f.locations||{}).length ? f.locations :
    f.region ? {[f.region]:f.area||[]} : {});
  restoreParents('section', cats);
  sectionChanged(cats);
  if (!field('category').disabled && (f.category||Object.keys(f.category_params||{}).length)) {
    if(f.category)field('category').value = f.category;
    field('category-params').value = JSON.stringify(f.category_params||{});
  }
  const purchase=f.purchase
  const panel=document.getElementById('purchase-zones')
  panel.hidden=!purchase
  categoryRows(f,cats)
  ruleFields(f)
  document.getElementById('purchase-list').replaceChildren()
  if(purchase){
    for(const [key,km] of Object.entries(purchase.circles))addPurchaseZone(key,km)
    document.getElementById('purchase-add').onclick=()=>{
      const key=[...purchaseOptions().keys()].find(k=>!Object.hasOwn(purchaseCircles(),k))
      if(key){addPurchaseZone(key,30);purchaseHint();changed(0)}
    }
  }
  restoreParents('region', regions);
  regionChanged(regions);
}
function choicePayload() {
  const locations = selectedGroups('region','area');
  const cats = selectedGroups('section','subcategory');
  const multi = field('category').disabled;
  const region = Object.keys(locations).length===1 ? field('region').value : '';
  const buy=!document.getElementById('purchase-zones').hidden
  return {...(buy?{purchase:{regions:locations,circles:purchaseCircles()}}:{locations,region,area:locations[region]||[]}),
    categories:multi?cats:{}, section:multi?'':field('section').value,
    subcategory:multi?'':field('subcategory').value};
}
const phraseGroups = {include: [], exclude: []};
document.getElementById('negative-examples').onclick = () => {
  const box = document.getElementById('negative-picker');
  const list = box.querySelector('div'), input = box.querySelector('input');
  const more = box.querySelector('#negative-more');
  const current = profile;
  const controller = new AbortController();
  box.onclose = () => controller.abort();
  let generation = '', offset = 0, known = -1;
  input.value = '';
  list.textContent = 'Загрузка…';
  more.hidden = true;
  box.showModal();
  more.onclick = async () => {
    more.disabled = true;
    try {
      const params = new URLSearchParams({generation,offset,known,limit:40});
      const response = await fetch('/api/status?'+params,{
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({groups:[],negative:true}), signal:controller.signal
      });
      if(!response.ok) throw Error();
      const data = await response.json();
      if(controller.signal.aborted) return;
      if(!data.offset) list.textContent = data.found ? '' : 'В ЧС пока нет объявлений';
      for(const ad of data.ads) {
        const button = document.createElement('button');
        button.type = 'button';
        button.style.cssText = 'background:#293f59;color:#edf4ff;text-align:left;overflow-wrap:anywhere';
        button.textContent = ad.subject || 'Лот '+ad.ad_id;
        button.insertAdjacentHTML('beforeend',window.dealBadge?.(ad.ad_id)||'');
        button.onclick = () => {input.value = ad.subject || '';input.select()};
        list.append(button);
      }
      generation = data.generation;
      known = data.found;
      offset = data.offset + data.ads.length;
      more.hidden = offset >= known;
      more.disabled = false;
    } catch {
      if(!controller.signal.aborted) list.textContent = 'Не удалось загрузить ЧС';
    }
  };
  box.querySelector('form').onsubmit = event => {
    event.preventDefault();
    const value = input.value.trim();
    if(profile !== current || !value) return;
    if(!phraseValues('.exclude-phrase').some(p=>p.toLowerCase()===value.toLowerCase())) {
      phraseGroups.exclude.push(value);
      renderPhraseChips();
      changed(0);
    }
    box.close();
  };
  more.onclick();
};

function phraseValues(selector = '.search-phrase') {
  const kind = selector === '.exclude-phrase' ? 'exclude' : 'include';
  const draft = document.querySelector(selector).value.trim();
  return draft ? [...phraseGroups[kind], draft] : [...phraseGroups[kind]];
}

function renderPhrases(values = [], kind = 'include') {
  const exclude = kind === 'exclude';
  const list = document.getElementById(exclude ? 'f-exclude-phrases' : 'f-phrases');
  phraseGroups[kind] = values.map(value => value.trim()).filter(Boolean);
  list.innerHTML = `<div class="phrase-row ${exclude ? 'exclude-phrase-row' : ''}">
    <input class="${exclude ? 'exclude-phrase' : 'search-phrase'}" placeholder="фраза или слово" aria-label="${exclude ? 'Не искать' : 'Искать в тексте'}">
    <button type="button" class="phrase-add" aria-label="${exclude ? 'Добавить исключение' : 'Добавить фразу'}" disabled>＋</button>
  </div>`;
  const input = list.querySelector('input');
  const button = list.querySelector('button');
  input.oninput = () => { button.disabled = !input.value.trim(); };
  button.onclick = () => {
    const value = input.value.trim();
    if (!value) return;
    phraseGroups[kind].push(value);
    changed(0);
    input.value = '';
    button.disabled = true;
    renderPhraseChips();
    input.focus();
  };
  input.onkeydown = event => {
    if (event.key === 'Enter' && !event.isComposing) {
      event.preventDefault();
      button.click();
    }
  };
  renderPhraseChips();
}

function renderPhraseChips() {
  const summary = document.getElementById('phrase-summary');
  summary.replaceChildren();
  for (const [kind, phrases] of Object.entries(phraseGroups)) {
    phrases.forEach((value, index) => {
      const chip = document.createElement('span');
      chip.className = 'phrase-chip ' + kind;
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'phrase-remove';
      remove.textContent = '×';
      remove.setAttribute('aria-label', (kind === 'exclude' ? 'Удалить исключение ' : 'Удалить фразу ') + value);
      remove.onclick = () => {
        phrases.splice(index, 1);
        changed(0);
        renderPhraseChips();
      };
      chip.onclick=e=>{
        const input=document.querySelector(kind==='exclude'?'.exclude-phrase':'.search-phrase')
        if(e.target!==chip||input.value.trim())return
        input.value=phrases.splice(index,1)[0];renderPhraseChips();input.focus()
      }
      chip.append(value, remove);
      summary.append(chip);
    });
  }
}
function sellerModeChanged(changed){const isPrivate=document.querySelector('#f-private'),isNonPrivate=document.querySelector('#f-non-private');if(changed==='private'&&isPrivate.checked)isNonPrivate.checked=false;if(changed==='non-private'&&isNonPrivate.checked)isPrivate.checked=false}
function syncPriceFields() {
  const free = document.getElementById('f-free').checked;
  document.getElementById('f-min').disabled = free;
  document.getElementById('f-max').disabled = free;
}
function renderCategoryOptions(saved=[]){const root=document.querySelector('#f-section').value,sub=document.querySelector('#f-subcategory').value,labels=sub&&!field('category').disabled?(templates[root]||[]):[];document.querySelector('#categoryOptions').innerHTML=labels.map((x,i)=>`<label>${x}<input class="category-word" data-label="${x}" value="${esc(saved[i]||'')}" placeholder="необязательно"></label>`).join('')}
function fillForm(f){publication.load(f?.period);document.querySelector('.search-phrases-field .phrase-heading span').textContent=f?.resale&&!['mow_work','mow_service'].includes(f.spec)?'Искать в заголовке':'Искать в тексте';showLoaded(0);poll++;running=null;showControls();showSave('');document.querySelector('#grid').replaceChildren();renderedKey='';document.querySelector('#grid').scrollTop=0;document.querySelector('#status').textContent='';document.querySelector('#f-name').value=f?.name||'';document.querySelector('#f-query').value=f?.query_text||'';renderPhrases(f?.text_words||[]);renderPhrases(f?.exclude_words||[],'exclude');restoreChoices(f);document.querySelector('#f-interval').value=f?.interval_seconds??180;document.querySelector('#f-private').checked=!!f?.only_private;document.querySelector('#f-non-private').checked=!!f?.only_non_private;document.getElementById('f-free').checked=!!f?.only_free;syncPriceFields();renderCategoryOptions(f?.category_words||[]);document.querySelector('#formTitle').textContent=f?f.name:'Новый фильтр'}
function openProfile(p){activeFolder=null;profile=p;renderedKey='';renderTabs();fillForm(filters.find(f=>f.profile===p));return refresh(false,true)}
async function loadFilters(initial){activeFolder=null;await sidebarUI.load();filters=await(await fetch('/api/filters')).json();field('section').replaceChildren(...CATEGORY_TREE.map(c=>new Option(c.name,c.name)));initRegionOptions();if(!filters.some(f=>f.profile===profile))profile=filters[0]?.profile||'';renderTabs();fillForm(filters.find(f=>f.profile===profile));initial?.finish();return refresh(false,true)}
async function addFilter(){let n=1,base='Новый фильтр';while(filters.some(f=>f.name===base+(n>1?' '+n:'')))n++;const payload={name:base+(n>1?' '+n:''),query_text:'',text_words:[],exclude_words:[],category:'',category_params:{},section:'',subcategory:'',region:'',area:[],min_price_byn:null,max_price_byn:null,interval_seconds:180,only_private:false,only_non_private:false};const r=await fetch('/api/filters',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}),data=await r.json();if(!r.ok)return toast(data.detail||'Не удалось создать фильтр',false);profile=data.profile;renderedKey='';await loadFilters();requestAnimationFrame(()=>document.querySelector('#f-name').focus());toast('Фильтр создан — настройте параметры',true)}
function filterPayload(){const interval=Number(document.querySelector('#f-interval').value);if(!Number.isInteger(interval)||interval<10||interval>86400)throw Error('Интервал должен быть целым числом от 10 до 86400 секунд');const current=filters.find(f=>f.profile===profile);const payload={period:publication.payload(),resale:!!current?.resale,spec:current?.spec||'',profile:profile||null,name:document.querySelector('#f-name').value.trim(),query_text:document.querySelector('#f-query').value.trim(),text_words:phraseValues(),exclude_words:phraseValues('.exclude-phrase'),category:document.querySelector('#f-category').value.trim(),category_params:editedParameters(),...choicePayload(),category_words:[...document.querySelectorAll('.category-word')].map(x=>x.value.trim()),min_price_byn:document.querySelector('#f-min').value===''?null:Number(document.querySelector('#f-min').value),max_price_byn:document.querySelector('#f-max').value===''?null:Number(document.querySelector('#f-max').value),interval_seconds:interval,only_free:document.getElementById('f-free').checked,only_private:document.querySelector('#f-private').checked,only_non_private:document.querySelector('#f-non-private').checked};if(!payload.name)throw Error('Укажите название фильтра');return editedRules(payload,current)}
async function deleteCurrent(id=profile){
  if(!id||id==='test')return;
  const name=filters.find(f=>f.profile===id)?.name;
  if(!confirm('Удалить фильтр «'+name+'»'+(marketUI.isMarket(id)?' и его историю? Общие лоты других фильтров и избранное сохранятся.':'?')))return;
  const r=await fetch('/api/filters/'+encodeURIComponent(id),{method:'DELETE'}),data=await r.json();
  if(!r.ok)throw Error(data.detail||'Не удалось удалить фильтр');
  filters=filters.filter(f=>f.profile!==id);
  if(id===profile&&!activeFolder)openProfile(filters[0]?.profile||'');
  else {renderedKey='';renderTabs();refresh()}
  toast('Фильтр удалён',true);
}
const sentPrefix = 'kufar:sent:';
const sentThisSession = new Set();

function wasSent(id) {
  if (sentThisSession.has(String(id))) return true;
  try { return localStorage.getItem(sentPrefix + id) === '1'; }
  catch { return false; }
}

function markSent(id) {
  sentThisSession.add(String(id));
  document.getElementById('msg-' + id)?.closest('.card')?.classList.add('sent');
  try { localStorage.setItem(sentPrefix + id, '1'); }
  catch { return false; }
  return true;
}

function card(a){
  const title = String(a.subject ?? '').trim();
  const price = a.ad_id === TEST_AD.ad_id ? 'Тестовый лот'
    : a.is_free ? 'Бесплатно'
    : Number(a.price_byn) > 0 ? Number(a.price_byn).toLocaleString('ru-RU') + ' BYN'
    : 'Цена не указана';
  return `<article class="card ${wasSent(a.ad_id) ? 'sent' : ''} ${a.pinned?'pinned':''}">${a.image_url?`<img src="${attrEsc(a.image_url)}" loading="lazy">`:''}<div class="info"><h3>${esc(/[^.\s…]/u.test(title) ? title : 'Без названия')}</h3><div class="price">${price}${a.usd!=null?' · '+Number(a.usd).toFixed(2)+' USD':''}</div>${a.markers?.length?'<div class="urgent-label">🔥 '+esc(a.markers.join(' · '))+'</div>':''}<p>${esc(a.area_name)} ${a.list_time?'· '+esc(a.published || a.list_time):''}</p><span class="sent-label">✓ Сообщение отправлено</span><a href="${attrEsc(a.ad_link)}" target="_blank" rel="noopener">Открыть объявление →</a><textarea class="message" id="msg-${a.ad_id}" placeholder="Сообщение продавцу"></textarea><button class="send" onclick="sendMessage('${a.ad_id}')">Отправить сообщение</button></div></article>`}
async function sendMessage(id){const box=document.querySelector('#msg-'+id),text=box.value.trim();if(!text)return toast('Введите текст сообщения',false);if(!confirm('Отправить это сообщение продавцу на Kufar?'))return;const button=document.querySelector(`button[onclick="sendMessage('${id}')"]`);button.disabled=true;button.textContent='Отправляем…';try{const r=await fetch('/api/message',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ad_id:id,text})}),data=await r.json();if(!r.ok || data.ok !== true)throw Error(data.detail||'Не удалось отправить сообщение');box.value='';if(markSent(id))toast('Сообщение отправлено на Kufar',true);else toast('Отправлено. Отметка сохранена только до перезагрузки страницы',false)}catch(e){toast(e.message||'Ошибка отправки',false)}finally{button.disabled=false;button.textContent='Отправить сообщение'}}
async function resetFilter(){if(!profile)return toast('Сначала выберите фильтр',false);if(!confirm('Очистить все условия поиска в этом фильтре?'))return;document.querySelector('#f-query').value='';publication.load();restoreChoices(filters.find(f=>f.profile===profile)?.purchase?{purchase:{regions:{7:[]},circles:{'5:144':30,uruchye:30}}}:{});renderPhrases([]);renderPhrases([],'exclude');document.querySelector('#f-min').value='';document.querySelector('#f-max').value='';document.querySelector('#f-private').checked=!document.getElementById('purchase-zones').hidden;document.querySelector('#f-non-private').checked=false;document.getElementById('f-free').checked=false;syncPriceFields();changed(0);await flush()}
async function clearAds(){if(!profile)return toast('Сначала выберите фильтр',false);if(profile==='test')return toast('Тестовая карточка доступна только для проверки сообщения',false);const current=profile;try{const r=await fetch('/api/clear-ads?profile='+encodeURIComponent(profile),{method:'POST'}),data=await r.json();if(!r.ok)throw Error(data.detail||'Не удалось очистить список');updateCounts({[current]:0},true);if(current!==profile)return;poll++;total=loaded=0;showTotals();renderedKey='';document.querySelector('#grid').innerHTML='<div class="empty">Список объявлений очищен</div>';toast('Список объявлений очищен',true)}catch(e){toast(e.message||'Ошибка очистки списка',false)}}
const grid = document.getElementById('grid');
const pageSize = 40;
let feedKey = '', total = 0, loaded = 0, loadingMore = false;

document.getElementById('catalog-review')?.addEventListener('change',()=>{
  renderedKey='';refresh(false,true)
})
function feedQuery(more) {
  const active = renderedKey && renderedKey === feedKey && feedKey.startsWith(profile + ':');
  return new URLSearchParams({
    profile, review:document.getElementById('catalog-review')?.value||'', known: active ? total : -1,
    generation: active ? feedKey.slice(profile.length + 1) : '-',
    offset: active ? loaded : 0, limit: more || !active ? pageSize : 0
  });
}

function updateFeed(s) {
  const key = profile + ':' + s.generation;
  if (s.offset === 0 && (renderedKey !== key || total !== s.found)) {
    const reuse = renderedKey === key || !!((activeFolder || s.market_stats || s.price_version) && renderedKey);
    const existing = new Map(Array.from(grid.children, el => [el.dataset.id, el]));
    const anchor = reuse && grid.scrollTop > 0
      ? Array.from(grid.children).find(el => el.getBoundingClientRect().bottom > grid.getBoundingClientRect().top)
      : null;
    const top = anchor?.getBoundingClientRect().top;
    let pos = grid.firstElementChild;
    for (const ad of s.ads) {
      let node = reuse && existing.get(String(ad.ad_id));
      if (!node) node = makeCard(ad);
      else {
        if (node.dataset.price !== String(ad.price_byn) ||
            (ad.market && node.dataset.observed !== String(ad.market.checked)+ad.market.expires+ad.market.excluded+ad.image_url)) {
          const fresh = makeCard(ad);
          fresh.querySelector('.message').replaceWith(node.querySelector('.message'));
          fresh.querySelector('.send').replaceWith(node.querySelector('.send'));
          node.replaceChildren(...fresh.childNodes);
          node.catalogAd=ad;
          node.classList.toggle('lot-withdrawn',fresh.classList.contains('lot-withdrawn'));
          node.dataset.price = String(ad.price_byn);
          if(ad.market)node.dataset.observed=fresh.dataset.observed;
        }
        if (activeFolder || ad.instrument) labelSources(node, ad);
      }
      if (node !== pos) grid.insertBefore(node, pos);
      pos = node.nextElementSibling;
    }
    while (pos) {
      const next = pos.nextElementSibling;
      pos.remove();
      pos = next;
    }
    if (!reuse) grid.scrollTop = 0;
    else if (anchor?.isConnected) grid.scrollTop += anchor.getBoundingClientRect().top - top;
    loaded = s.ads.length;
    total = s.found;
    renderedKey = feedKey = key;
    if (!total) grid.innerHTML = '<div class="empty">Объявлений пока нет</div>';
  } else if (s.offset === loaded && s.ads.length) {
    grid.append(...s.ads.map(makeCard));
    loaded += s.ads.length;
  }
  requestAnimationFrame(loadMore);
}

function labelSources(node, ad) {
  let label = node.querySelector('.sources');
  if (!label) {
    label = document.createElement('div');
    label.className = 'sources';
    node.querySelector('h3').after(label);
  }
  label.textContent = ad.saved_source || (ad.sources || [profile]).map(id =>
    sidebarUI.parent(id) + ' → ' + (filters.find(f=>f.profile===id)?.name || id)).join(' · ');
}

function makeCard(ad) {
  const template = document.createElement('template');
  template.innerHTML = card(ad);
  const el = template.content.firstElementChild;
  el.dataset.id = ad.ad_id;
  el.dataset.price = String(ad.price_byn);
  el.catalogAd=ad;
  if(typeof lotAnalytics!=='undefined') lotAnalytics.decorate(el);
  window.catalogReview?.(el);
  if (ad.saved_source || ad.sources || ad.instrument) labelSources(el, ad);
  favorites.attach(el, ad);
  if (ad.market) {
    el.dataset.observed=String(ad.market.checked)+ad.market.expires+ad.market.excluded+ad.image_url;
    marketUI.decorate(el,ad);
    window.paintMarketMetrics?.(el);
  }
  else if (activeFolder !== negativeFeed && ad.saved_source != null && typeof lotAnalytics !== 'undefined') lotAnalytics.attach(el, ad);
  window.paintProductClass?.(el);
  if(window.buyButton && activeFolder!==negativeFeed)el.querySelector('.price')?.insertAdjacentHTML('afterend',window.buyButton(ad.ad_id,profile));
  return el;
}

async function loadMore() {
  if (document.body.classList.contains("inline-feed") || loadingMore || (!profile && !activeFolder) || profile === 'test' || !renderedKey ||
      renderedKey !== feedKey || loaded >= total ||
      grid.scrollHeight - grid.scrollTop - grid.clientHeight > 500) return;
  loadingMore = true;
  try { await refresh(true); }
  finally { loadingMore = false; }
}
grid.addEventListener('scroll', loadMore, {passive:true});
new ResizeObserver(loadMore).observe(grid);
function initSpeechAlerts() {
  const button = document.getElementById('speech-toggle');
  const synth = window.speechSynthesis;
  const storageKey = 'kufar.speech.enabled';
  let after = Number(button?.dataset.after);
  if (!button || !Number.isSafeInteger(after) || !synth || !window.SpeechSynthesisUtterance) {
    if (button) {
      button.disabled = true;
      button.title = 'Озвучка недоступна. Проверьте браузер и перезапустите парсер.';
    }
    return {cursor: () => '', receive: () => {}};
  }

  let enabled = false;
  let active = null;
  const queue = [];
  let configured = false;
  try {
    const saved = localStorage.getItem(storageKey);
    configured = saved !== null;
    enabled = saved === '1';
  } catch {}
  function render() {
    button.setAttribute('aria-pressed', String(enabled));
    button.firstChild.textContent = enabled ? '🔊' : '🔇';
    button.title = enabled ? 'Выключить озвучку' : 'Включить озвучку';
  }
  function playNext() {
    if (!enabled || active || !queue.length) return;
    const message = new SpeechSynthesisUtterance(queue.shift());
    message.lang = 'ru-RU';
    const voices = synth.getVoices().filter(v => /^ru([-_]|$)/i.test(v.lang));
    const voice = voices.find(v => v.localService) || voices[0];
    if (voice) message.voice = voice;
    active = message;
    const finish = () => {
      if (active !== message) return;
      active = null;
      playNext();
    };
    message.onend = finish;
    message.onerror = () => {
      if (active !== message) return;
      queue.length = 0;
      toast('Озвучка недоступна. Проверьте русский голос и разрешение звука в браузере.', false);
      finish();
    };
    try { synth.speak(message); } catch { message.onerror(); }
  }
  button.onclick = () => {
    configured = true;
    enabled = !enabled;
    try { localStorage.setItem(storageKey, enabled ? '1' : '0'); } catch {}
    if (!enabled) {
      queue.length = 0;
      active = null;
      synth.cancel();
    } else {
      // Ignore batches that arrived while muted, even before the next poll.
      after = Math.max(after, Date.now() * 1000);
    }
    render();
  };
  render();
  return {
    inheritRadar(voice) {
      if (configured) return;
      configured = true;
      enabled = voice === true;
      try { localStorage.setItem(storageKey, enabled ? '1' : '0'); } catch {}
      render();
    },
    speak(message) {
      if (!enabled) return;
      queue.push(message);
      playNext();
    },
    cursor: () => '&speech_after=' + after,
    receive(events = []) {
      for (const event of events) {
        if (!Number.isSafeInteger(event.id) || event.id <= after) continue;
        after = event.id;
        if (enabled && event.profile !== 'test' && event.count > 0) {
          queue.push('Новых объявлений. ' + event.name + ' — ' + event.count + '.');
        }
      }
      playNext();
    }
  };
}
const speechAlerts = initSpeechAlerts();
window.speechAlerts = speechAlerts;

let feedRequest
async function refresh(more = false, user = false){
  feedRequest?.abort()
  const controller=new AbortController()
  feedRequest=controller
  const inline=document.body.classList.contains('inline-feed')
  const job=(user||more)&&!inline&&!grid.querySelector('.card')&&window.kBusy?.start(grid,more?'Загружаем ещё объявления':'Загружаем объявления',{cards:true})
  const request = ++poll;
  try {
    if(!profile && !activeFolder){document.querySelector('#status').textContent='Создайте фильтр, чтобы начать поиск';document.querySelector('#grid').innerHTML='';return}
    const test = profile === 'test';
    if (test) {
      document.querySelector('#status').textContent = 'Тестовый фильтр · проверка отправки сообщений';
      if (renderedKey !== 'test') {
        grid.replaceChildren(makeCard(TEST_AD));
        showLoaded(1);
        renderedKey = 'test';
      }
    }
    const r = await fetch('/api/status?' + (test ? 'profile=test&limit=0' : feedQuery(more)) + speechAlerts.cursor(), {...sidebarUI.feedOptions(),signal:controller.signal});
    if(request!==poll)return;
    const s = await r.json();
    if (request !== poll) return;
    if(!job&&r.ok)window.kBusy?.stop(grid)
    if (!r.ok) throw Error('Ошибка получения статуса');
    updateCounts(s.counts ?? {[profile]:s.found});
    sidebarUI.status(s.active || [], s.folder_counts, s.timers, s.scan_stats);
    sidebarUI.paintBadges(s.unread);
    favorites.sync(s.favorite_versions || {}, s.negative_ids || []);
    if (s.favorite_rate && activeFolder === savedFeed) favoriteRate.sync(s.favorite_rate);
    speechAlerts.receive(s.speech);
    if (test) {
      if (favorites.blocked(TEST_AD.ad_id)) {
        grid.replaceChildren();
        renderedKey = '';
        showLoaded(0);
      }
      return;
    }
    running = !!s.running;
    showControls();
    marketUI.update(s.market_stats);
    if(document.body.classList.contains('inline-feed') && s.market_stats){
      // The inline list owns the DOM. Keep polling statistics without a second set of cards.
      if(grid.childElementCount)grid.replaceChildren();
      total=s.found;loaded=0;renderedKey=feedKey=profile+':'+s.generation;
    }else updateFeed(s);
    sidebarUI.viewed(s.unread,request);
    const status = document.getElementById('status');
    const totals = document.createElement('strong');
    totals.id = 'feed-totals';
    totals.style.color = '#6ee7b7';
    if (activeFolder === savedFeed || activeFolder === negativeFeed) {
      const bad = activeFolder === negativeFeed;
      status.replaceChildren(bad ? 'ЧС · Куда не смотреть · ' : 'Избранное · ', totals);
      if (!s.found) grid.querySelector('.empty').textContent = bad ? 'Здесь появятся негативные объявления 👎' : 'Здесь появятся объявления, отмеченные 👍';
    } else if (activeFolder) {
      status.replaceChildren(totals, ' · Фильтров в работе — ' +
        activeFolder.ids.filter(id => s.active.includes(id)).length + ' из ' + activeFolder.ids.length);
    } else status.replaceChildren(totals, ' · ' + (running ? 'Работает' : 'Остановлен') +
      (s.progress ? ' · Страниц: ' + s.progress.pages + ' · Проверено: ' + s.progress.rows : '') +
      ' · проверка: ' + s.last_check + (s.error ? ' · ошибка: ' + s.error : ''));
    showTotals();
  } catch(e) {
    if(request===poll){
      document.querySelector('#status').textContent='Не удалось получить статус поиска';
      if(job)job.fail('Не удалось получить объявления',()=>refresh(more,true))
    }
  } finally {
    if(job)job.finish()
    if(feedRequest===controller)feedRequest=null
  }
}
const form = document.getElementById('filters');
const fold = document.getElementById('fold');
const saveState = document.getElementById('save-state');
let revision = 0, saved = 0, timer, saving, stopping, busy = false;
let running = null, poll = 0;

const filterFields = document.getElementById('filter-fields');
const foldKey = 'kufar.filtersFolded';
function expandForm(open) {
  filterFields.hidden = !open;
  form.classList.toggle('is-folded', !open);
  fold.setAttribute('aria-expanded', String(open));
  fold.title = open ? 'Свернуть фильтр' : 'Развернуть фильтр';
}
fold.onclick = () => {
  expandForm(filterFields.hidden);
  try { localStorage.setItem(foldKey, filterFields.hidden ? '1' : '0'); } catch {}
};
try { expandForm(localStorage.getItem(foldKey) !== '1'); } catch { expandForm(true); }

function showSave(message, error = false) {
  for (const id of ['market-apply','market-discard'])
    document.getElementById(id).hidden = !marketUI.isMarket(profile) || revision === saved;
  saveState.textContent = message;
  saveState.classList.toggle('bad', error);
  if (error) expandForm(true);
}

function showControls() {
  sidebarUI.syncActions();
  const start = document.getElementById('start-btn');
  const stop = document.getElementById('stop-btn');
  const unavailable = !profile || profile === 'test' || busy || running === null;
  document.getElementById('export-one').disabled = unavailable;
  start.disabled = unavailable || running || !!stopping;
  stop.disabled = unavailable || !running || !!stopping;
  start.classList.toggle('is-running', !!running);
  start.innerHTML = '<span class="button-spinner" aria-hidden="true"></span>' + (running ? 'Работает' : 'Запустить');
}

async function command(action) {
  const r = await fetch('/api/' + action + '?profile=' + encodeURIComponent(profile), {method:'POST'});
  const data = await r.json();
  if (!r.ok) throw Error(data.detail || 'Ошибка управления поиском');
  poll++;
  running = data.running;
  showControls();
}

document.getElementById('market-apply').onclick = () => withFilter(async()=>{ await flush() },false);
document.getElementById('market-discard').onclick = () => withFilter(async()=>{
  revision = saved;
  openProfile(profile);
},false);

function changed(delay = 350) {
  if (!profile || profile === 'test') return;
  revision++;
  showSave(marketUI.isMarket(profile) ? 'Примените изменения для проверки сохранённых лотов' : 'Сохранение…');
  if (running !== false && !stopping) {
    stopping = command('stop').then(refresh).catch(e => toast(e.message, false))
      .finally(() => { stopping = null; showControls(); });
    showControls();
  }
  clearTimeout(timer);
  if (!marketUI.isMarket(profile)) timer = setTimeout(flush, delay);
}
const publication = (() => {
  const get = id => document.getElementById('period-' + id);
  const mode = get('mode'), until = get('until'), amount = get('n'), unit = get('unit');
  const start = get('start'), end = get('end'), error = get('error');
  const localMinute = date => new Date(date + ':00+03:00').getTime();
  const stamp = time => new Date(time + 10800000).toISOString().slice(0,16);
  function payload() {
    const now = Date.now();
    const p = {mode: mode.value};
    let from = now;
    if (p.mode === 'date') {
      p.start = start.value;
      from = localMinute(p.start);
      if (!Number.isFinite(from)) throw Error('Укажите начало периода');
      if (from > now) throw Error('Начало периода ещё не наступило');
    } else if (p.mode !== 'launch') {
      if (p.mode === 'custom' && !amount.validity.valid) throw Error('Укажите целое число больше нуля');
      p.minutes = p.mode === 'custom' ? Number(amount.value)*Number(unit.value) : Number(p.mode);
      if (!Number.isSafeInteger(p.minutes) || p.minutes < 1) throw Error('Укажите целое число больше нуля');
      p.mode = 'relative';
      from -= p.minutes * 60000;
    }
    if (until.value === 'date') {
      p.end = end.value;
      const to = localMinute(p.end);
      if (!Number.isFinite(to)) throw Error('Укажите окончание периода');
      if (to + 60000 <= from) throw Error('Конец периода раньше начала');
    }
    return p;
  }
  function sync() {
    amount.parentElement.hidden = unit.parentElement.hidden = mode.value !== 'custom';
    start.parentElement.hidden = mode.value !== 'date';
    end.parentElement.hidden = until.value !== 'date';
    try { payload(); error.textContent = ''; }
    catch (e) { error.textContent = e.message; }
  }
  function load(p = {}) {
    const mins = p.minutes ?? 120;
    const preset = Array.from(mode.options).some(o => o.value === String(mins));
    mode.value = ['launch','date'].includes(p.mode) ? p.mode : preset ? String(mins) : 'custom';
    unit.value = mins % 1440 === 0 ? '1440' : mins % 60 === 0 ? '60' : '1';
    amount.value = mins / Number(unit.value);
    until.value = p.end ? 'date' : 'now';
    start.value = p.start || stamp(Date.now() - 7200000);
    end.value = p.end || stamp(Date.now());
    sync();
  }
  for (const event of ['input','change']) document.getElementById('publication').addEventListener(event,sync);
  return {load,payload};
})();
form.addEventListener('input', e => {
  if (!e.target.matches('select, input[type=checkbox]')) changed();
});
form.addEventListener('change', e => {
  if (e.target.matches('select, input[type=checkbox]')) changed(0);
  else if (revision !== saved && !marketUI.isMarket(profile)) flush();
});
window.addEventListener('beforeunload', e => {
  if (revision !== saved) { e.preventDefault(); e.returnValue = ''; }
});

function flush() {
  clearTimeout(timer);
  if (!saving) saving = persist().finally(() => { saving = null; });
  return saving;
}

async function persist() {
  try {
    if (stopping) await stopping;
    while (revision !== saved) {
      const current = revision;
      const payload = filterPayload();
      const r = await fetch('/api/filters', {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)
      });
      const data = await r.json();
      if (!r.ok) throw Error(typeof data.detail === 'string' ? data.detail : 'Проверьте параметры фильтра');
      saved = current;
      const report = data.refilter;
      delete data.refilter;
      Object.assign(filters.find(f => f.profile === profile), data);
      running = false;
      showControls();
      refresh();
      if (revision === saved) {
        document.querySelector('#formTitle').textContent = data.name;
        renderTabs();
        if (report) {
          const message = 'Проверено '+report.total+' · сохранено '+report.kept+
            ' · в корзину на 7 дней '+report.removed+(report.pending?' · ждут уточнения '+report.pending:'');
          showSave(message);
          toast(message,true);
        } else showSave('Сохранено');
      }
    }
    return true;
  } catch (e) {
    showSave('Не сохранено. ' + e.message, true);
    return false;
  }
}

async function withFilter(task, requireSave = true) {
  if (busy) return;
  busy = true;
  const job=revision!==saved&&requireSave?window.kBusy?.start(form,'Сохраняем фильтр'):null
  form.inert = true;
  showControls();
  try {
    if (requireSave && revision !== saved && marketUI.isMarket(profile) &&
        !confirm('Применить изменения аналитики? Неподходящие объявления попадут в корзину на 7 дней.')) return;
    if (requireSave && !await flush()) return;
    job?.finish()
    await task();
  } catch (e) {
    toast(e.message, false);
  } finally {
    job?.finish()
    busy = false;
    form.inert = false;
    showControls();
  }
}

function select(p) {
  if (p !== profile) return withFilter(() => openProfile(p));
}
function createFilter() {
  expandForm(true);
  return withFilter(addFilter);
}
function removeFilter() { return withFilter(deleteCurrent); }
function act(action) {
  return withFilter(async () => {
    await command(action);
    await refresh();
  }, action === 'start');
}
function initFilterChoices() {
  const collator = new Intl.Collator('ru', {sensitivity:'base', numeric:true});
  const normalize = s => s.trim().toLowerCase().replaceAll('ё','е');
  const controls = new Map();
  let closePopup = null;
  function sync() {
    const empty = {'f-region':document.getElementById('purchase-list').children.length?'Только круги':'Вся Беларусь','f-area':'Все города и районы',
      'f-section':'Все категории','f-subcategory':'Все подкатегории'};
    for (const [select, button] of controls) {
      const selected = [...select.selectedOptions].map(o=>o.text);
      button.textContent = selected.length ? selected[0] + (selected.length>1?' +'+(selected.length-1):'') : empty[select.id];
      const needsSection = select.id==='f-subcategory' && !document.getElementById('f-section').selectedOptions.length;
      button.title = needsSection ? 'Сначала выберите категорию' : selected.join(', ') || button.textContent;
      button.setAttribute('aria-label', button.dataset.label + ' — ' + button.title);
      button.disabled = needsSection || select.disabled;
    }
  }

  function open(select, button, label) {
    closePopup?.();
    const popup = document.createElement('div');
    popup.className = 'filter-popup';
    popup.innerHTML = '<input type="search" role="combobox" aria-expanded="true" aria-controls="filter-list" aria-autocomplete="list" placeholder="Поиск…" autocomplete="off"><div id="filter-list" role="listbox"></div>';
    const input = popup.firstChild, list = popup.lastChild;
    input.setAttribute('aria-label', 'Поиск — ' + label);
    list.setAttribute('aria-label', label);
    list.setAttribute('aria-multiselectable','true');
    const actions = document.createElement('div');
    actions.className = 'filter-bulk';
    actions.innerHTML = '<button type="button">Выбрать все</button><button type="button">Очистить</button>';
    list.before(actions);
    actions.firstChild.onclick = () => apply(matches,true);
    actions.lastChild.onclick = () => apply(options,false);
    popup.addEventListener('keydown', e=>{if(e.key==='Escape') close(true)});
    document.body.append(popup);
    button.setAttribute('aria-expanded','true');
    const events = new AbortController();
    const opts = {signal:events.signal};
    function close(focus = false) {
      events.abort();
      popup.remove();
      closePopup = null;
      button.setAttribute('aria-expanded','false');
      if (focus) button.focus();
    }
    closePopup = close;
    function position() {
      const r = button.getBoundingClientRect();
      const width = Math.min(innerWidth - 16, Math.max(280, r.width));
      const above = innerHeight - r.bottom < 320 && r.top > innerHeight - r.bottom;
      Object.assign(popup.style, {
        width: width + 'px',
        left: Math.max(8, Math.min(r.left, innerWidth - width - 8)) + 'px',
        top: above ? 'auto' : r.bottom + 5 + 'px',
        bottom: above ? innerHeight - r.top + 5 + 'px' : 'auto',
        maxHeight: Math.min(360, (above ? r.top : innerHeight - r.bottom) - 13) + 'px'
      });
    }
    position();
    window.addEventListener('resize', position, opts);
    document.addEventListener('scroll', e => {
      if (popup.contains(e.target)) return;
      const r = button.getBoundingClientRect(), panel = form.getBoundingClientRect();
      if (r.bottom < panel.top || r.top > panel.bottom) close();
      else position();
    }, {...opts, capture:true});
    function outside(e) {
      if (!popup.contains(e.target) && e.target !== button) close();
    }
    document.addEventListener('pointerdown', outside, opts);
    document.addEventListener('focusin', outside, opts);

    const options = [...select.options].sort((a,b) =>
      collator.compare(a.parentElement.label || '', b.parentElement.label || '') || collator.compare(a.text,b.text));
    let matches, active;
    function highlight(i) {
      list.querySelector('.active')?.classList.remove('active');
      active = i;
      const item = list.querySelectorAll('[role=option]')[i];
      item.classList.add('active');
      input.setAttribute('aria-activedescendant',item.id);
      item.scrollIntoView({block:'nearest'});
    }
    function apply(items, value) {
      if (!items.some(o=>o.selected!==value)) return;
      for (const o of items) o.selected = value;
      select.dispatchEvent(new Event('change', {bubbles:true}));
      render(matches[active]);
      input.focus({preventScroll:true});
    }
    function choose(option) { apply([option],!option.selected); }
    function render(focused) {
      const query = normalize(input.value);
      const selected = [], remaining = [];
      for (const option of options) {
        if (query && !normalize((option.parentElement.label||'')+' '+option.text).includes(query)) continue;
        (option.selected ? selected : remaining).push(option);
      }
      matches = selected.concat(remaining);
      actions.firstChild.disabled = !matches.length;
      list.replaceChildren();
      input.removeAttribute('aria-activedescendant');
      active = -1;
      if (!matches.length) {
        list.innerHTML = '<div class="filter-empty" role="status">Ничего не найдено</div>';
        return;
      }
      matches.forEach((option,i) => {
        const boundary = i > 0 && i === selected.length;
        if (boundary) {
          const divider = document.createElement('hr');
          divider.setAttribute('aria-hidden','true');
          list.append(divider);
        }
        const group = option.parentElement;
        if (group.label && (boundary || group !== matches[i-1]?.parentElement)) {
          const heading = document.createElement('div');
          heading.className = 'filter-group';
          heading.textContent = group.label;
          list.append(heading);
        }
        const row = document.createElement('div');
        row.id = 'filter-option-' + i;
        row.setAttribute('role','option');
        row.setAttribute('aria-selected',String(option.selected));
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.tabIndex = -1;
        box.setAttribute('aria-hidden','true');
        box.checked = option.selected;
        row.append(box,document.createTextNode(option.text));
        row.onclick = () => { highlight(i); choose(option); };
        list.append(row);
      });
      const index = focused ? matches.indexOf(focused) : -1;
      if (index <= 0) list.scrollTop = 0;
      highlight(Math.max(0,index));
    }
    input.oninput = () => render();
    input.onkeydown = e => {
      if (e.isComposing) return;
      if (e.key === 'Tab' && e.shiftKey) return close(true);
      if (!['Escape','Enter','ArrowDown','ArrowUp'].includes(e.key)) return;
      e.preventDefault();
      if (e.key === 'Escape') return close(true);
      if (!matches.length) return;
      if (e.key === 'Enter') return choose(matches[active]);
      highlight(Math.max(0, Math.min(matches.length-1, active + (e.key === 'ArrowDown' ? 1 : -1))));
    };
    render();
    input.focus({preventScroll:true});
  }

  const observer = new MutationObserver(sync);
  openSubcategories=open
  for (const id of ['f-region','f-area']) {
    const select = document.getElementById(id);
    select.multiple = true;
    const label = select.parentElement.firstChild.textContent.trim();
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'filter-choice';
    button.dataset.label = label;
    button.setAttribute('aria-haspopup','listbox');
    button.setAttribute('aria-expanded','false');
    button.onclick = () => {
      if (button.getAttribute('aria-expanded') === 'true') closePopup(true);
      else open(select, button, label);
    };
    button.onkeydown = e => {
      if (['ArrowDown','ArrowUp'].includes(e.key)) {
        e.preventDefault();
        open(select, button, label);
      }
    };
    select.before(button);
    select.hidden = true;
    controls.set(select,button);
    observer.observe(select, {childList:true, attributeFilter:['disabled']});
    select.addEventListener('change',sync);
  }
  sync();
}
initFilterChoices();
document.addEventListener('visibilitychange',()=>{if(!document.hidden && filters.length)refresh()});
if(window.chrome?.webview)window.addEventListener('focus',()=>{if(filters.length)refresh()});
async function startFeed(){
 const job=window.kBusy?.start(document.body,'Загружаем фильтры')
 try{await loadFilters(job)}catch(e){job?.fail('Не удалось загрузить фильтры',startFeed);toast(e.message,false)}
 finally{job?.finish()}
}
startFeed();setInterval(()=>{if(!feedRequest)refresh()},3000);
