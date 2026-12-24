const favoriteRate = (() => {
  let data, offset = 0;
  function clock(seconds) {
    const n = Math.max(0, Math.ceil(seconds));
    return [Math.floor(n/3600), Math.floor(n/60)%60,n%60].map(v=>String(v).padStart(2,'0')).join(':');
  }
  function draw(box) {
    if (!data) return;
    const uid = box.dataset.rate;
    const row = uid ? data.items[uid] : data;
    if (!row) return;
    const input = box.querySelector('input');
    const out = box.querySelector('output');
    input.placeholder = String(data.minutes);
    if (!input.disabled && document.activeElement !== input) input.value = row.minutes ?? '';
    if (uid) box.querySelector('button').hidden = !row.minutes;
    const now = Date.now()/1000 + offset;
    const due = uid ? row.due : Object.values(data.items).reduce((t,x)=>Math.min(t,x.due),Infinity);
    out.classList.toggle('waiting', due<=now || data.pause>now);
    if (due===Infinity) out.textContent='';
    else if (data.pause>now) out.textContent='Пауза Kufar · '+clock(data.pause-now);
    else if (row.manual) out.textContent='Обновление…';
    else if (row.retry>now) out.textContent='Повтор после ошибки · '+clock(due-now);
    else if (due>now) out.textContent='Следующая проверка · '+clock(due-now);
    else if (data.available>now) out.textContent='Интервал запросов Kufar · '+clock(data.available-now);
    else out.textContent='В очереди на проверку';
  }
  function mount(box,uid='') {
    box.className='rate-box';
    box.dataset.rate=uid;
    box.innerHTML='<label>Частота обновления <input type="number" min="1" max="1440" step="1"> мин.</label>'+
      (uid?'<button type="button" hidden>По умолчанию</button>':'')+'<output aria-live="off"></output>';
    const input = box.querySelector('input');
    input.required = !uid;
    input.title = uid?'Оставьте пустым для общей частоты. От 1 до 1440 минут':'От 1 до 1440 минут';
    const reset = box.querySelector('button');
    async function save(value) {
      if (input.disabled) return;
      input.disabled=true;
      if (reset) reset.disabled=true;
      try {
        const res = await fetch('/api/favorite-rate?'+new URLSearchParams({uid,minutes:value}),{method:'PUT'});
        if (!res.ok) throw Error((await res.json()).detail);
        if (uid && data.items[uid]) data.items[uid].minutes=value||null;
        if (!uid) data.minutes=value;
        await refresh();
      } catch(err) {
        alert('Частота не сохранена. '+err.message);
      } finally {
        input.disabled=false;
        if (reset) reset.disabled=false;
        draw(box);
      }
    }
    input.onkeydown=e=>{
      if(e.key==='Enter'){e.preventDefault();input.blur();}
      if(e.key==='Escape'){input.value=(uid?data.items[uid]?.minutes:data.minutes)??'';input.blur();}
    };
    input.onchange=()=>{
      if (!input.reportValidity()) return;
      save(Number(input.value));
    };
    if(reset) reset.onclick=()=>save(0);
    draw(box);
  }
  mount(document.getElementById('favorite-frequency'));
  function tick() {
    if (data && !document.getElementById('favorite-frequency').hidden)
      document.querySelectorAll('.rate-box[data-rate]').forEach(draw);
  }
  setInterval(tick,1000);
  return {mount,sync(next){data=next;offset=data.now-Date.now()/1000;tick();}};
})();

const lotAnalytics = (() => {
  const closed = status => ['sold','removed','expired','absent'].includes(status);
  let removed = {}, activeLiked = {};
  function mark(card, off) {
    if (!card) return;
    card.classList.toggle('lot-withdrawn',!!off);
    const host = card.querySelector(':scope > .visual, :scope > td') || card;
    const label = host.querySelector(':scope > .lot-off-label');
    if (!off) { label?.remove(); return; }
    if (label) return;
    const tag=document.createElement('span');
    tag.className='lot-off-label';
    tag.textContent='Снято с продажи';
    host.prepend(tag);
  }
  function decorate(card) {
    const ad=card.catalogAd, id=card.dataset.id;
    if (ad?.market) return mark(card,ad.market.withdrawn);
    const s=summaries[id];
    const off=removed[id];
    const latest=Math.max(off||0,activeLiked[id]||0);
    mark(card,s && (s.checked||0)>=latest ? closed(s.known || s.status) : !!off);
  }
  function sync(data) {
    removed=data.withdrawnAt || {};
    activeLiked=data.activeLikedAt || {};
    document.querySelectorAll('#grid .card[data-id]').forEach(decorate);
    document.querySelectorAll('#radar [data-row]').forEach(el=>mark(el,!!removed[el.dataset.row]));
  }
  const panel = document.createElement('dialog');
  panel.id = 'lot-report';
  document.body.append(panel);
  const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
  const date = t => t ? new Date(t*1000).toLocaleString('ru-RU',{timeZone:'Europe/Minsk'}) : '—';
  const num = n => Number(n.toFixed(2)).toLocaleString('ru-RU');
  const money = n => n == null ? '—' : num(n)+' BYN';
  const statuses = {expired:'Снято с продажи',saved:'Добавлено',active:'В продаже', sold:'Снято с продажи', removed:'Снято с продажи',
    missing:'Недоступно · нужна повторная проверка',absent:'Снято с продажи',error:'Ошибка проверки'};
  const state = s =>
    (statuses[s.status] || 'Ожидает проверки');
  function change(delta, price) {
    if (delta == null) return '';
    if (!delta) return 'Цена без изменений';
    return (delta>0?'↑ +':'↓ ')+money(delta)+(price?' ('+num(delta*100/price)+'%)':'');
  }
  let summaries = {}, selected = null, serial = 0, range = 0;
  let marketPanel=false, marketRevision='';
  function paint(button) {
    const s = summaries[button.dataset.lot] || {};
    const card=button.closest('.card');
    if(card) decorate(card);
    const delta = s.status === 'active' ? change(s.delta,s.previous) : '';
    button.querySelector('small').textContent = [state(s),delta,s.checked?'Проверено '+date(s.checked):''].filter(Boolean).join(' · ');
    button.dataset.trend = !delta || !s.delta ? '' : s.delta>0?'up':'down';
    const price = button.closest('.info').querySelector('.price');
    if (price && s.price != null && Number(button.dataset.lastPrice)!==s.price) {
      if (s.price !== Number(button.dataset.initial) || button.dataset.lastPrice) price.textContent = money(s.price);
      button.dataset.lastPrice=s.price;
    }
  }
  const checking = new Set();
  function paintRefresh(button) {
    const busy = checking.has(button.dataset.refreshLot);
    button.disabled = busy;
    button.setAttribute('aria-busy', String(busy));
    button.lastChild.textContent = busy ? ' Проверяем…' : ' Обновить';
  }
  function syncRefresh() {
    document.querySelectorAll('[data-refresh-lot]').forEach(paintRefresh);
  }
  async function checkNow(id) {
    if (checking.has(id)) return;
    checking.add(id);
    syncRefresh();
    try {
      const response = await fetch('/api/tracking/'+encodeURIComponent(id)+'/refresh',{method:'POST'});
      const data = await response.json();
      if (!response.ok) {
        toast(data.detail || 'Ошибка проверки',false);
        return;
      }
      await Promise.all([poll(true), refresh()]);
      toast(data.status==='missing' ? 'Объявление недоступно. Нужна повторная проверка' :
        'Лот обновлён · '+(statuses[data.status] || 'Проверено'),true);
    } catch {
      toast('Нет связи с приложением. Проверьте состояние сервера',false);
    } finally {
      checking.delete(id);
      syncRefresh();
    }
  }
  function attach(el, ad) {
    const button = document.createElement('button');
    button.type='button';
    button.className='lot-button';
    button.dataset.lot=ad.ad_id;
    button.dataset.initial=ad.price_byn;
    button.innerHTML='Аналитика <small></small>';
    button.onclick=()=>open(ad.ad_id,false,!!ad.market);
    el.querySelector('.info .price').after(button);
    const update = document.createElement('button');
    update.type = 'button';
    update.className = 'lot-refresh';
    update.dataset.refreshLot = String(ad.ad_id);
    update.title = 'Внеочередная проверка объявления на Куфаре';
    update.innerHTML = '<span aria-hidden="true">↻</span> Обновить';
    update.onclick = () => checkNow(update.dataset.refreshLot);
    paintRefresh(update);
    button.after(update);
    if (!ad.market && activeFolder===savedFeed) {
      const rate=document.createElement('div');
      favoriteRate.mount(rate,String(ad.ad_id));
      update.after(rate);
    }
    if(ad.market){
      button.dataset.market='1';
      button.querySelector('small').textContent=ad.market.checked?'Проверено '+date(ad.market.checked):'Ожидает проверки';
    }else paint(button);
  }

  function chart(events) {
    const to = events.at(-1)?.[0] || 0;
    const points = events.filter(e=>!range || e[0]>=to-range*86400);
    const priced = points.filter(e=>e[2]!=null);
    const host = panel.querySelector('.lot-chart');
    if (!priced.length) { host.textContent='За период нет наблюдений с ценой'; return; }
    const values=priced.map(e=>e[2]), min=Math.min(...values), max=Math.max(...values);
    const from = points[0][0];
    const x=t=>to===from?382:92+(t-from)*590/(to-from);
    const y=v=>max===min?85:140-(v-min)*110/(max-min);
    let shapes='', line='', last=null;
    const marks=[];
    for (const [t,status,value,,note] of points) {
      if (value==null && !['removed','sold','absent'].includes(status)) continue;
      const title = date(t)+' · '+statuses[status]+(value==null?'':' · '+money(value))+(note?' · '+note:'');
      const i=marks.push(title)-1;
      const color=value==null?'#ffc078':last!=null && value>last?'#ff8b99':'#63e2c1';
      const attrs='tabindex="0" data-i="'+i+'" aria-label="'+esc(title)+'"';
      if(value!=null){
        line+=(line?' H'+x(t)+' V':'M'+x(t)+' ')+y(value);
        shapes+='<circle '+attrs+' cx="'+x(t)+'" cy="'+y(value)+'" r="4" fill="'+color+'"/>';
        last=value;
      } else {
        shapes+='<path '+attrs+' d="M'+x(t)+' 15 V150" stroke="'+color+'" stroke-width="4" stroke-dasharray="5 3"/>';
      }
    }
    host.innerHTML='<svg viewBox="0 0 710 172" role="group" aria-label="График цен в BYN">'+
      [...new Set([max,min])].map(v=>'<text x="5" y="'+(y(v)+5)+'">'+num(v)+'</text><path d="M90 '+y(v)+' H690" stroke="#334359"/>').join('')+
      '<path d="'+line+'" fill="none" stroke="#55cbb4" stroke-width="2"/>'+shapes+'</svg><div></div>';
    const caption=host.lastElementChild;
    caption.textContent=marks.length===1?'Первое наблюдение · '+marks[0]:date(from)+' — '+date(to);
    host.onmouseover=host.onfocusin=e=>{if(e.target.dataset.i!=null)caption.textContent=marks[e.target.dataset.i];};
  }

  function draw({card:c,summary:s,details:d,photos,pending,events}) {
    if(c.saved_at && c.price_byn!=null) events=[[c.saved_at,'saved',c.price_byn,null,c.market?'Начало наблюдения':'Добавлено в избранное'],...events];
    const prices=events.map(e=>e[2]).filter(v=>v!=null);
    if(!c.saved_at && c.price_byn!=null) prices.unshift(c.price_byn);
    const first=prices[0], last=prices.at(-1);
    const published=d.published || c.list_time;
    let start=Number(published);
    if(start>1e11) start/=1000;
    if(!start) start=Date.parse(published)/1000;
    const days=start && (s.disappeared||s.active_at)>=start ? num(((s.disappeared||s.active_at)-start)/86400)+' дн.' : '—';
    const withdrawal=s.disappeared?date(s.disappeared):'—';
    const stats=[
      ['При добавлении',money(first)],['Последняя цена',money(last)],
      ['Минимум',prices.length?money(Math.min(...prices)):'—'],['Максимум',prices.length?money(Math.max(...prices)):'—'],
      ['За всё время',prices.length>1?change(last-first,first):'—'],
      ['Снижений / повышений',[prices.filter((v,i)=>v<prices[i-1]).length,prices.filter((v,i)=>v>prices[i-1]).length].join(' / ')],
      ['Опубликовано',date(start)],['Начало наблюдения',date(s.since||c.saved_at)],
      ['Срок размещения ≈',days],['Последняя проверка',date(s.checked)],
      ['Снято с продажи ≈',withdrawal],['Регион',c.area_name||'—']];
    const rows=events.map(([t,status,v,body,note])=>'<tr><td>'+date(t)+'</td><td>'+money(v)+'</td><td>'+esc(note||statuses[status])+
      (body?'<details><summary>Описание</summary>'+esc(body)+'</details>':'')+'</td></tr>');
    const initial=c.description?'<details><summary>Описание при добавлении</summary>'+esc(c.description)+'</details>':'';
    panel.innerHTML='<header><b>Аналитика · Минск</b><button aria-label="Закрыть" autofocus>✕</button></header>'+
      '<h2>'+esc(d.title||c.subject)+'</h2>'+(window.dealBadge?.(c.ad_id)||'')+'<strong>'+state(s)+'</strong> · адаптивная проверка'+
      (s.known==='absent'?'<p>Лот дважды недоступен. Причина снятия неизвестна.</p>':'')+
      '<div class="lot-stats">'+stats.map(([k,v])=>'<div>'+k+'<b>'+esc(v)+'</b></div>').join('')+'</div>'+
      '<h3>Цена, BYN <select aria-label="Период графика"><option value="0">Всё время</option><option value="1">Сутки</option><option value="7">Неделя</option><option value="30">30 дней</option></select></h3>'+
      '<div class="lot-chart"></div><h3>История проверок</h3><div class="lot-log"><table><thead><tr><th>Дата и время</th><th>Цена</th><th>Событие</th></tr></thead><tbody>'+
      rows.reverse().join('')+'</tbody></table></div><h3>Архив объявления</h3>'+
      '<div class="lot-gallery">'+photos.map((url,i)=>'<a href="'+esc(url)+'" target="_blank" rel="noopener"><img src="'+esc(url)+'" alt="Фото '+(i+1)+'"></a>').join('')+'</div>'+
      (pending?'<p>Фотографий в ожидании загрузки — '+pending+'</p>':'')+
      '<p>'+esc(d.description||c.description||'Описание не указано')+'</p>'+initial+
      (d.params?.length?'<details class="lot-specs"><summary>Характеристики · '+d.params.length+'</summary>'+
        d.params.map(([k,v])=>'<div><span>'+esc(k)+'</span>'+esc(v)+'</div>').join('')+'</details>':'')+
      '<p><a target="_blank" rel="noopener" href="https://www.kufar.by/item/'+encodeURIComponent(c.ad_id)+'">Открыть на Kufar ↗</a></p>';
    panel.querySelector('button').onclick=()=>panel.close();
    if(marketPanel)archiveUI.folderButton(panel.querySelector('a[href^="https://www.kufar.by/item/"]'),marketProfile,c.ad_id);
    const select=panel.querySelector('select');
    select.value=String(range);
    select.onchange=()=>{range=Number(select.value);chart(events);};
    chart(events);
  }
  let marketProfile;
  async function open(id,update=false,market=false){
    marketPanel=market;
    if(!update&&market)marketProfile=profile;
    const req=++serial;
    const job=update?null:window.kBusy?.start(panel,'Загружаем аналитику')
    selected=id;
    if(!update){
      range=0;
      panel.textContent='Загрузка…';
      panel.showModal();
    }
    try{
      const response=await fetch((market?'/api/market/':'/api/tracking/')+encodeURIComponent(id));
      if(!response.ok)throw Error();
      const data=await response.json();
      if(serial!==req || !panel.open)return;
      const pos=update?panel.scrollTop:0;
      if(market){
        const revision=[data.summary.checked,data.photos.length,data.pending].join(':');
        if(update && revision===marketRevision)return;
        marketRevision=revision;
      }
      draw(data);
      panel.scrollTop=pos;
    } catch {
      if(serial===req&&!update){
        panel.innerHTML='Не удалось загрузить аналитику <button>Закрыть</button>';
        panel.querySelector('button').onclick=()=>panel.close();
        job?.fail('Не удалось загрузить аналитику',()=>open(id,false,market))
      }
    }finally{job?.finish()}
  }
  async function poll(once=false){
    try{
      const response=await fetch('/api/tracking');
      if(!response.ok)return;
      const {items,events}=await response.json();
      if(panel.open && marketPanel)open(selected,true,true);
      if(panel.open && !marketPanel && items[selected]?.checked!==summaries[selected]?.checked) open(selected,true);
      summaries=items;
      document.querySelectorAll('.lot-button:not([data-market])').forEach(paint);
      document.querySelectorAll('#grid .card[data-id]').forEach(decorate);
      const messages=[];
      for(const [key,uid,name,msg] of events){
        const id='lot-event-'+uid+'-'+key+'-'+msg;
        if(Number(localStorage.getItem(id))===key) continue;
        messages.push(name+' · '+msg);
        localStorage.setItem(id,key);
      }
      if(messages.length)toast(messages.join(' • '),true);
    } catch {} finally {if(once!==true)setTimeout(poll,10000);}
  }
  window.addEventListener('load',poll);
  return {attach,mark,closed,decorate,sync};
})();

const marketUI = (() => {
  const box = document.getElementById('market-report');
  const metrics = document.getElementById('market-metrics');
  const tabs = document.getElementById('market-tabs');
  const period = document.getElementById('sale-period');
  const duration = document.getElementById('sale-duration');
  function reloadMarket() {
    window.syncMarketScope?.(current,filters.find(f=>f.profile===current)?.name);
    renderedKey='';
    grid.scrollTop=0;
    grid.replaceChildren();
    refresh(false,true);
  }
  duration.onchange=reloadMarket;
  const isMarket = id => id?.startsWith('mkt_');
  const views = [
    [8,'Для покупки','По условиям Радара. В боковой панели слева от черты — выгодные объявления, справа — все для покупки.',s=>s.purchase],
    [0,'Все','Все объявления',s=>s.counts[0]],
    [9,'Сняты с продажи','Закрытые или дважды недоступные объявления. Причина снятия неизвестна.',s=>s.withdrawn_found??s.withdrawn],
    [6,'Исключены','Не участвуют в проверках этого фильтра',s=>s.counts[6]],
    [7,'Корзина · 7 дней','Можно восстановить в течение 7 суток',s=>s.trash]
  ];
  let current = null, tab = 8;
  const num = n => Number(n.toFixed(2)).toLocaleString('ru-RU');
  const money = n => n == null ? '—' : num(n)+' BYN';
  const date = t => new Date(t*1000).toLocaleString('ru-RU',{timeZone:'Europe/Minsk',dateStyle:'short',timeStyle:'short'});
  const span = t => t==null?'—': t<3600?Math.round(t/60)+' мин':t<86400?num(t/3600)+' ч':num(t/86400)+' дн.';
  function show(id) {
    document.body.classList.toggle('market-mode',!!isMarket(id));
    box.hidden = !isMarket(id);
    if(current!==id)archiveUI.update(0);
    if (current === id) return;
    current = id;
    tab = 8;
    duration.value='0';
    period.hidden=true;
    metrics.replaceChildren();
    tabs.replaceChildren();
    if (box.hidden) return;
    views.forEach(([i,name,hint])=>{
      const b = document.createElement('button');
      b.type='button';
      b.dataset.marketTab=String(i);
      b.title=hint;
      if(i===7){
        b.setAttribute('aria-label',name)
        b.innerHTML='<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/></svg>'
      }else b.textContent=name+' ';
      b.append(document.createElement('b'));
      b.setAttribute('aria-pressed',String(i===tab));
      b.onclick=()=>{
        if (tab===i) {window.returnToFilter?.(current);return;}
        tab=i;
        for(const el of tabs.children)el.setAttribute('aria-pressed',String(el===b));
        period.hidden=tab!==9;
        duration.value='0';
        reloadMarket();
      };
      tabs.append(b);
    });
  }
  function update(s) {
    if(!s)return;
    const total=s.counts[0], checked=s.verified??0;
    const values = [['Проверено',checked+' из '+total+(total?' · '+Math.round(100*checked/total)+'%':'')],
      ['Ожидают проверки',total-checked],['В продаже',s.live??0],['Сняты с продажи',s.withdrawn??0],
      ['Полный обход всех фильтров',s.cycle?'≈ '+span(s.cycle):'Оценка времени…'],
      ['Средняя начальная',money(s.first)]];
    const html=values.slice(0,1).map(([k,v])=>'<div>'+k+'<strong>'+v+'</strong></div>').join('');
    if(metrics.innerHTML!==html)metrics.innerHTML=html;
    views.forEach(([id,name,,count],i)=>{
      const b=tabs.children[i],n=count(s)??0
      b.querySelector('b').textContent=id===7?String(n):'('+n+')'
      if(id===7)b.setAttribute('aria-label',name+' · '+n)
    });
    archiveUI.update(s.counts[0]);
  }
  function decorate(el,ad) {
    const m=ad.market;
    const status=m.withdrawn?'Снято с продажи':m.live?'В продаже':'Ожидает проверки';
    const note=document.createElement('div');
    note.className='market-note';
    const delta=m.last!=null&&m.first?m.last-m.first:null;
    note.textContent=[m.expires?'В корзине до '+date(m.expires)+' (Минск)':status+(m.duration!=null?' · ≈ '+span(m.duration):''),
      m.status==='error'?'Ошибка проверки':m.status==='missing'?'Проверяем доступность':'',
      'Опубликовано '+date(m.start),m.end?'Снято ≈ '+date(m.end):'',
      'Начальная цена '+money(m.first),
      delta?(delta>0?'+':'')+money(delta)+' ('+num(delta*100/m.first)+'%)':''].filter(Boolean).join('\n');
    note.title='Время по Минску'
    el.querySelector('.price').after(note);
    lotAnalytics.attach(el,ad);
    archiveUI.action(el,ad);
  }
  function create(copy=false,sourceId=profile) {
    return withFilter(async()=>{
      const source=copy?filters.find(f=>f.profile===sourceId):null;
      if(copy&&(!source||sourceId==='test'))throw Error('Выберите рабочий фильтр');
      const name=prompt('Название фильтра аналитики',source?source.name+(isMarket(sourceId)?' (копия)':''):'Новый фильтр аналитики');
      if(!name?.trim())return;
      const payload={...source,profile:'mkt_'+Array.from(crypto.getRandomValues(new Uint8Array(10)),x=>x.toString(16).padStart(2,'0')).join(''),name:name.trim()};
      const r=await fetch('/api/filters',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      const item=await r.json();
      if(!r.ok)throw Error(typeof item.detail==='string'?item.detail:'Проверьте параметры фильтра');
      filters.push(item);
      localStorage.setItem('market-closed','0');
      expandForm(true);
      openProfile(item.profile);
      toast('Фильтр аналитики создан',true);
    });
  }
  return {exclude:(key,uid)=>archiveUI.exclude(key,uid),show,update,decorate,create,isMarket,get salePeriod(){return tab===9?Number(duration.value):0;},get tab(){return tab;}};
})();

const archiveUI = (() => {
  const byId = id=>document.getElementById(id);
  const dialog=byId('archive-dialog'), form=byId('archive-form');
  const error=byId('archive-error'), clear=byId('market-clear'), settings=byId('global-settings');
  const all=byId('archive-all');
  const submit=form.querySelector('button[type=submit]');
  const fields=['description','history','photos','specs'];
  let count=0, owner='', timer;
  async function api(url, method='GET', payload) {
    const r=await fetch(url,{method,headers:{'Content-Type':'application/json','X-Kufar-Archive':'1'},
      body:payload?JSON.stringify(payload):undefined,cache:'no-store'});
    if(r.status===404&&url.startsWith('/api/storage'))throw Error('Перезапустите сервер Kufar Monitor и обновите страницу, чтобы включить настройки путей.');
    const result=await r.json();
    if(!r.ok)throw Error(typeof result.detail==='string'?result.detail:'Ошибка запроса');
    return result;
  }
  function update(n){
    owner=profile;
    count=n;
    clear.disabled=!n;
  }
  clear.onclick=async()=>{
    if(!count||owner!==profile)return;
    const id=profile, expected=count;
    const name=filters.find(f=>f.profile===id)?.name;
    if(!confirm('Переместить в корзину на 7 дней объявления ('+expected+') в фильтре «'+name+'»? Затем их данные и файлы этого фильтра будут удалены. Исключённые и избранное сохранятся. Поиск продолжится с момента очистки, если он запущен.'))return;
    clear.disabled=true;
    try{
      await api('/api/market/'+encodeURIComponent(id)+'/clear?expected='+expected,'POST');
      toast('В корзине на 7 дней — '+expected,true);
    }catch(e){toast(e.message,false)}
    await refresh();
  };
  function folderButton(link,id,uid){
    const row=document.createElement('div'), open=document.createElement('button');
    row.className='lot-links';
    open.type='button';
    open.textContent='📂 Открыть в папке';
    open.onclick=async()=>{
      open.disabled=true;
      row.querySelector('small')?.remove();
      try{
        await api('/api/archive/open/'+encodeURIComponent(id)+'/'+encodeURIComponent(uid),'POST');
      }catch(e){
        const message=document.createElement('small');
        message.setAttribute('role','alert');
        message.textContent=e.message;
        row.append(message);
      }finally{open.disabled=false}
    };
    link.replaceWith(row);
    row.append(link,open);
  }
  function action(el,ad){
    const excluded=ad.market.excluded, id=profile;
    const link=el.querySelector('.info a[target="_blank"]');
    if(link){
      link.textContent='Открыть Куфар ↗';
      folderButton(link,id,ad.ad_id);
    }
    const specs=document.createElement('details');
    specs.className='lot-specs';
    const title=document.createElement('summary');
    const pairs=ad.market.params||[];
    title.textContent='Характеристики'+(pairs.length?' · '+pairs.length:'');
    specs.append(title);
    if(!pairs.length)specs.append(ad.market.checked?'Куфар не предоставил характеристики':'Ожидается проверка объявления');
    for(const [key,value] of pairs){
      const row=document.createElement('div'), label=document.createElement('span');
      label.textContent=key;
      row.append(label,document.createTextNode(value));
      specs.append(row);
    }
    el.querySelector('.market-note').after(specs);
    const button=document.createElement('button');
    button.type='button';
    button.className='market-exclude'+(excluded?' restore':'');
    button.textContent=excluded?'↩ Вернуть':'✕ Исключить';
    button.title=excluded?'Учитывать лот в этом фильтре':'Убрать из статистики и наблюдения этого фильтра';
    const trash = ad.market.expires != null;
    if(trash) {
      button.classList.add('restore');
      button.textContent = '↩ Восстановить';
      button.title = 'Вернуть в активную аналитику вместе с историей';
    }
    button.onclick=async()=>{
      button.disabled=true;
      try{
        if(trash) await api('/api/market/'+encodeURIComponent(id)+'/restore/'+encodeURIComponent(ad.ad_id),'PUT');
        else await setExcluded(id,ad.ad_id,!excluded);
        await refresh();
        toast(trash||excluded?'Объявление восстановлено':'Перенесено во вкладку «Исключены»',true);
      }catch(e){toast(e.message,false)}
      finally{button.disabled=false}
    };
    el.querySelector('.lot-button').after(button);
  }
  const bytes=n=>n==null?'—':n>=1073741824?(n/1073741824).toFixed(2)+' ГБ':(n/1048576).toFixed(2)+' МБ';
  const names={archive:'Архив аналитики',market:'База аналитики',favorites:'Избранное',
    comments:'Комментарии к лотам',filters:'Настройки фильтров и история поиска',traffic:'Статистика нагрузки',logs:'Журналы работы'};
  const rows={}, meter=byId('move-status');
  let saving=false, original={};
  for(const [key,name] of Object.entries(names)){
    const row=document.createElement('div');
    row.className='location';
    row.innerHTML=`<label for="${key}-path">${name}</label>
      <div class="archive-line"><input id="${key}-path" autocomplete="off" required>
      <button type="button" aria-label="Обзор — ${name}">Обзор…</button>
      <button type="button" aria-label="Открыть папку — ${name}">Открыть</button></div><small></small>`;
    byId('storage-paths').append(row);
    const input=row.querySelector('input'),[browse,show]=row.querySelectorAll('button');
    rows[key]={input,info:row.querySelector('small')};
    input.oninput=()=>{rows[key].info.textContent='Изменения вступят в силу после сохранения'};
    browse.onclick=async()=>{
      error.textContent='';
      browse.disabled=true;
      const task=window.kBusy?.start(browse,'Ожидаем выбор папки',{button:browse,region:dialog})
      try{
        const result=await api('/api/archive/browse','POST');
        if(result.path&&dialog.open){input.value=result.path;input.oninput()}
      }catch(e){error.textContent=e.message}
      finally{task?.finish();browse.disabled=saving}
    };
    show.onclick=async()=>{
      error.textContent='';
      try{await api('/api/storage/open','POST',{path:input.value.trim()})}
      catch(e){error.textContent=e.message}
    };
  }
  let settingsVersion=0,settingsJob
  async function load(initial,version=settingsVersion){
    try{
      const [data,paths]=await Promise.all([api('/api/archive'),initial?api('/api/storage'):null]);
      if(version!==settingsVersion||!dialog.open||saving)return;
      if(initial){
        original=paths;
        for(const [key,{input,info}] of Object.entries(rows)){
          input.value=paths[key].path;
          info.textContent='Занято '+bytes(paths[key].used)+' · Свободно '+bytes(paths[key].free);
        }
        for(const k of fields)form.elements.namedItem(k).checked=data.options[k];
        all.checked=false;
        submit.disabled=false;
      }
      byId('archive-space').textContent='В очереди на выгрузку: '+data.pending;
      if(data.error)error.textContent=data.error;
      if(data.pending)timer=setTimeout(()=>load(false),5000);
    }catch(e){if(initial)throw e;if(version===settingsVersion)error.textContent=e.message}
  }
  async function waitMove(version=settingsVersion){
    meter.hidden=false;
    const bar=meter.querySelector('progress'),label=meter.querySelector('p');
    while(true){
      const s=await api('/api/storage/progress');
      if(!saving&&version!==settingsVersion)return;
      if(!s.busy){
        if(s.error)throw Error(s.error);
        return s.warning;
      }
      const percent=s.total?Math.floor(100*s.done/s.total):0;
      if(s.total)bar.value=percent;
      else bar.removeAttribute('value');
      label.textContent=s.stage+(s.total?` · ${percent}% · ${bytes(s.done)} из ${bytes(s.total)} · Объявлений: ${s.cards}/${s.ads} · Фотографий: ${s.images}/${s.photos}`:'…');
      settingsJob?.stage(label.textContent)
      await new Promise(resolve=>setTimeout(resolve,300));
    }
  }
  settings.onclick=async()=>{
    error.textContent='';
    submit.disabled=true;
    byId('archive-space').textContent='Загрузка…';
    if(!dialog.open)dialog.showModal();
    dialog.scrollTop=0;
    const version=++settingsVersion
    const job=settingsJob=window.kBusy?.start(dialog,'Загружаем настройки',{mask:true,lock:form,cancel:()=>dialog.close()})
    try{
      if((await api('/api/storage/progress')).busy&&version===settingsVersion)await waitMove(version);
      if(dialog.open&&version===settingsVersion)await load(true,version);
    }catch(e){if(version===settingsVersion){error.textContent=e.message;job?.fail('Не удалось загрузить настройки',()=>settings.onclick())}}
    finally{job?.finish();if(version===settingsVersion)meter.hidden=true}
  };
  dialog.onclose=()=>{settingsVersion++;clearTimeout(timer)};
  dialog.oncancel=e=>{if(saving)e.preventDefault()};
  byId('archive-close').onclick=()=>dialog.close();
  form.onsubmit=async e=>{
    e.preventDefault();
    if(saving||submit.disabled)return;
    saving=true;
    clearTimeout(timer);
    error.textContent='';
    const paths=Object.fromEntries(Object.entries(rows).map(([k,v])=>[k,v.input.value.trim()]));
    const moved=Object.keys(paths).some(k=>paths[k]!==original[k].path);
    const data={path:paths.archive};
    for(const k of fields)data[k]=form.elements.namedItem(k).checked;
    for(const el of form.elements)el.disabled=true;
    const job=settingsJob=window.kBusy?.start(dialog,'Сохраняем настройки',{mask:true,button:submit})
    let committed=false,warning='';
    try{
      if(moved){
        await api('/api/storage','PUT',paths);
        warning=await waitMove();
        committed=true;
        const actual=await api('/api/storage');
        original=actual;
        for(const [k,row] of Object.entries(rows))row.input.value=actual[k].path;
        data.path=actual.archive.path;
      }
      await api('/api/archive?export='+all.checked,'PUT',data);
      if(warning){error.textContent=warning;return}
      dialog.close();
      toast(moved?'Данные перенесены, настройки сохранены':'Настройки сохранены',true);
    }catch(e){error.textContent=(committed?'Данные перенесены. Проверьте параметры выгрузки. ':'')+e.message}
    finally{
      job?.finish()
      saving=false;
      meter.hidden=true;
      for(const el of form.elements)el.disabled=false;
    }
  };
  function setExcluded(key,uid,excluded=true){
    return api('/api/market/'+encodeURIComponent(key)+'/excluded/'+encodeURIComponent(uid)+'?excluded='+excluded,'PUT');
  }
  return {update,action,folderButton,exclude:setExcluded};
})();
