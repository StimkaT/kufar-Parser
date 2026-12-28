let activeFolder = null;
const savedFeed = {name:'Избранное', ids:[]};
const negativeFeed = {name:'ЧС', ids:[]};
const sidebarUI = (() => {
  const nav = document.getElementById('tabs');
  const root = document.body;

  function setupRailWidth() {
    const handle = document.getElementById('rail-resize');
    const key = 'kufar.railWidth';
    const initial = 276, min = 220;
    const max = () => Math.max(min, Math.floor(window.innerWidth / 2));
    const clamp = n => Math.min(max(), Math.max(min, Math.round(n)));
    let preferred = initial, drag = null;
    try {
      const saved = Number(localStorage.getItem(key));
      if (Number.isFinite(saved) && saved >= min) preferred = saved;
    } catch {}
    function paint(value = preferred) {
      const width = clamp(value);
      root.style.setProperty('--rail-width', width+'px');
      handle.setAttribute('aria-valuemax', max());
      handle.setAttribute('aria-valuenow', width);
      handle.setAttribute('aria-valuetext', width+' пикселей');
    }
    function save(value) {
      preferred = clamp(value);
      paint();
      try { localStorage.setItem(key, String(preferred)); } catch {}
    }
    function cancel() {
      drag = null;
      root.classList.remove('rail-sizing');
      paint();
    }
    handle.onpointerdown = e => {
      if (!e.isPrimary || e.button !== 0 || drag) return;
      handle.setPointerCapture(e.pointerId);
      drag = {id:e.pointerId, start:e.clientX, width:clamp(preferred)};
      root.classList.add('rail-sizing');
    };
    handle.onpointermove = e => {
      if (drag?.id === e.pointerId) paint(drag.width + e.clientX - drag.start);
    };
    handle.onpointerup = e => {
      if (drag?.id !== e.pointerId) return;
      if (drag.start !== e.clientX) save(drag.width + e.clientX - drag.start);
      cancel();
    };
    handle.onlostpointercapture = handle.onpointercancel = cancel;
    handle.ondblclick = () => save(initial);
    handle.onkeydown = e => {
      if (e.key === 'Escape') return cancel();
      const step = e.shiftKey ? 40 : 10;
      const current = clamp(preferred);
      const widths = {ArrowLeft:current-step, ArrowRight:current+step, Home:min, End:max(), Enter:initial};
      if (!Object.hasOwn(widths,e.key)) return;
      e.preventDefault();
      save(widths[e.key]);
    };
    window.addEventListener('resize',cancel);
    paint();
  }
  setupRailWidth();
  let layout = null, live = new Set(), drag = null, pending = false;
  let statusKnown = false;
  const groups = () => layout.folders;
  window.radarFolder = index => layout?.folders[index];
  const byId = id => filters.find(f => f.profile === id);

  async function load() {
    if (layout) return;
    try {
      const r = await fetch('/api/sidebar', {cache:'no-store'});
      if (!r.ok) throw Error();
      layout = await r.json();
    } catch {
      layout = {folders:[], collapsed:false, revision:''};
      toast('Не удалось загрузить папки. Обновите страницу.', false);
    }
  }

  function normalize() {
    let loose = groups().find(g => !g.name);
    if (!loose) {
      loose = {name:'', ids:[], folded:false};
      groups().push(loose);
    }
    const ids = new Set(filters.filter(f=>!marketUI.isMarket(f.profile)).map(f => f.profile).filter(id => id !== 'test'));
    for (const g of groups()) g.ids = g.ids.filter(id => ids.delete(id));
    loose.ids.push(...ids);
  }

  async function change(edit) {
    if (pending || !layout) return;
    const previous = JSON.stringify(layout);
    const selected = groups().indexOf(activeFolder);
    edit();
    if (previous === JSON.stringify(layout)) return;
    pending = true;
    render();
    refresh();
    try {
      const r = await fetch('/api/sidebar', {method:'PUT', headers:{'Content-Type':'application/json'},
        body:JSON.stringify(layout), keepalive:true});
      const result = await r.json();
      if (!r.ok) throw Error(result.detail || 'Ошибка сохранения папок');
      layout.revision = result.revision;
    } catch (e) {
      layout = JSON.parse(previous);
      activeFolder = [savedFeed,negativeFeed].includes(activeFolder) ? activeFolder : groups()[selected] || null;
      render();
      refresh(false,true);
      toast(e.message || 'Не удалось сохранить папки', false);
    } finally { pending = false; }
  }

  function row(f) {
    if(marketUI.isMarket(f.profile))f={...f,name:f.name.replace(/^Аналитика\s*·\s*/i,'')};
    const test = f.profile === 'test';
    const id = attrEsc(f.profile);
    const active = profile === f.profile;
    const link = `<button class="filter-link ${active?'active':''}" data-id="${id}"
      draggable="${!test && !marketUI.isMarket(f.profile)}" title="${attrEsc(f.name)}" aria-current="${active}">
      ${test?'◇':'<i class="light"></i>'}<span class="name"><span class="filter-title">${esc(f.name)}</span>${test?'':'<small class="ai-progress"><span>Обработано ИИ —</span><i aria-hidden="true"></i><span>Успешно оценено —</span><i aria-hidden="true"></i><span>Осталось —</span></small>'}</span>
      ${test?'':`<span data-count-for="${id}" aria-label="${attrEsc(window.sidebarHint?.(f.profile)??'')}">${window.sidebarCount?.(f.profile)??'0/0'}</span>`}</button>`;
    if (test) return link;
    const label = attrEsc(f.name);
    return `<div class="filter-row" data-profile="${id}">${link}
      ${action('start','Запустить — '+label,'▶',true)}
      ${action('stop','Остановить — '+label,'■',true)}
      ${action('more','Действия фильтра — '+label,'⋯')}
    </div>`;
  }

  function action(key, label, icon, disabled=false) {
    return `<button data-action="${key}" title="${label}" aria-label="${label}" ${disabled?'disabled':''}>${icon}</button>`;
  }

  function folder(g,i) {
    const title = g.name || 'Без папки';
    return `<section class="folder" data-index="${i}">
      <div class="folder-line" draggable="${!!g.name}">
        <button data-action="fold" aria-expanded="${!g.folded}" aria-label="${g.folded?'Раскрыть':'Свернуть'} ${g.name?'папку':'список'}">${g.folded?'▸':'▾'}</button>
        <button class="folder-title" ${g.name?'data-action="feed"':'data-action="fold" aria-expanded="'+!g.folded+'"'} aria-current="${activeFolder===g}" title="${attrEsc(title)}">
          ${g.name?'<i class="folder-icon"></i>':''}<span class="name">${esc(title)}</span><span class="folder-count">(${g.count ?? 0})</span>
        </button>
        ${action('start','Запустить все','▶',true)}
        ${action('stop','Остановить все','■',true)}
        ${g.name?action('more','Действия папки — '+attrEsc(g.name),'⋯'):''}
      </div>
      <div ${g.folded?'hidden':''}>${g.ids.map(id=>row(byId(id))).join('') || '<small>Перетащите фильтр сюда</small>'}</div>
    </section>`;
  }

  function targets(button) {
    const row = button.closest('.filter-row');
    const ids = row ? [row.dataset.profile] : groups()[button.closest('.folder').dataset.index].ids;
    const stoppingAction = button.dataset.action === 'stop';
    return ids.filter(id => live.has(id) === stoppingAction);
  }

  function syncActions() {
    for (const button of nav.querySelectorAll('[data-action="start"],[data-action="stop"]')) {
      button.disabled = !statusKnown || busy || !!stopping || !targets(button).length;
    }
  }

  let lastBadges;
  function paintBadges(data, animate=true) {
    if (!data) return;
    lastBadges=data;
    function put(button, value=0) {
      let badge=button.querySelector('.unread');
      const old=Number(badge?.textContent || 0);
      if(!value){badge?.remove();return}
      if(!badge){
        badge=document.createElement('span');
        badge.className='unread';
        const name=button.querySelector('.name');
        if(name)name.after(badge);
        else button.append(badge);
      }
      badge.textContent=String(value);
      badge.title='Непросмотренных объявлений: '+value;
      badge.setAttribute('aria-label',badge.title);
      if(animate && value>old && !matchMedia('(prefers-reduced-motion: reduce)').matches)
        badge.animate([{scale:'0.75'},{scale:'1.15'},{scale:'1'}],{duration:280});
    }
    for(const button of nav.querySelectorAll('.filter-link'))put(button,data.filters[button.dataset.id]);
    nav.querySelectorAll('.folder .folder-title').forEach((button,i)=>put(button,data.folders[i]));
    put(document.getElementById('market-toggle'),data.market);
  }

  let posting=false;
  async function viewed(data, request) {
    if (document.body.classList.contains('inline-feed') && !document.querySelector('#radar #items [data-row]')) return;
    if(!data?.ack.length || posting || document.hidden)return;
    const visible=()=>!document.hidden && request===poll &&
      (!window.chrome?.webview || document.hasFocus()) &&
      !document.querySelector('dialog[open]') &&
      !(matchMedia('(max-width:950px)').matches && !root.classList.contains('rail-off'));
    if(!visible())return;
    await new Promise(resolve=>requestAnimationFrame(resolve));
    if(!visible() || posting)return;
    posting=true;
    try {
      const r=await fetch('/api/viewed',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({ids:data.ack})});
      if(r.ok && request===poll)refresh();
    } catch { /* Retry on the next visible status response. */ }
    finally { posting=false; }
  }

  let clocks = {}, scans = {}, syncedAt = 0, valuations;
  function setAiProgress(data) {
    if (data === valuations) return;
    valuations = data;
    paintProgress();
  }

  function paintProgress() {
    for (const bar of nav.querySelectorAll('.ai-progress')) {
      const id = bar.closest('.filter-link').dataset.id;
      const stats = valuations?.[id] || {};
      const {done=0, total=0, processed=done, left=total-processed} = stats;
      const percent = n => total ? Math.floor(100*n/total) : 0;
      const labels = bar.querySelectorAll('span');
      const set = (i, label) => {
        if (labels[i].textContent !== label) labels[i].textContent = label;
      };
      set(0, valuations ? `Обработано ИИ ${processed}/${total} · ${percent(processed)}%` : 'Обработано ИИ —');
      set(1, valuations ? `Успешно оценено ${done}/${total} · ${percent(done)}%` : 'Успешно оценено —');
      set(2, valuations ? `Осталось обработать — ${left}` : 'Осталось —');
      bar.style.setProperty('--processed', (total ? 100*processed/total : 0) + '%');
      bar.style.setProperty('--evaluated', (total ? 100*done/total : 0) + '%');
    }
  }

  function duration(seconds) {
    const t = Math.max(0, Math.floor(seconds));
    return [Math.floor(t/3600), Math.floor(t/60)%60, t%60]
      .map(n => String(n).padStart(2,'0')).join(':');
  }

  function filterHint(link) {
    const id = link.dataset.id;
    const timer = clocks[id];
    const elapsed = (performance.now() - syncedAt) / 1000;
    const checking = timer?.phase === 'checking';
    const stats = checking && Number.isFinite(timer.elapsed) ? timer : scans[id];
    const lines = [link.querySelector('.filter-title').textContent];
    if (stats) {
      lines.push(checking ? 'Идёт проверка' : 'Последняя проверка',
        'Страниц — ' + stats.pages, 'Проверено объявлений — ' + stats.rows.toLocaleString('ru-RU'));
      if (Number.isFinite(stats.elapsed))
        lines.push('Длительность — ' + duration(stats.elapsed + (stats === timer ? elapsed : 0)));
    } else lines.push(checking ? 'Начинается проверка' : 'Данных о проверке пока нет');
    const valuation = valuations && (valuations[id] || {total:0,done:0});
    if (valuation) {
      const recent = valuation.recent || 0;
      lines.push('Для покупки — ' + (valuation.total - recent),
        'Сняты менее 72 ч назад — ' + recent, 'Всего — ' + valuation.total,
        'Обработано — ' + (valuation.processed ?? valuation.done),
        'Успешно оценено ИИ — ' + valuation.done,
        'Ручная оценка — ' + (valuation.manual || 0),
        'Невозможно оценить — ' + (valuation.unpriced || 0),
        'Осталось обработать — ' + (valuation.left ?? valuation.total-valuation.done),
        'Фоновое обновление цен — ' + (valuation.refreshing || 0),
        'Ошибки — ' + (valuation.errors || 0));
    }
    if (statusKnown && !live.has(id)) lines.push('Поиск остановлен');
    else if (checking) {
      const remaining = scans[id]?.interval - timer.elapsed - elapsed;
      lines.push(remaining > 0 ? 'До обновления ≈ ' + duration(Math.ceil(remaining))
        : 'Следующий запуск — после завершения проверки');
    }
    else if (timer) {
      const left = Math.ceil(timer.seconds - elapsed);
      lines.push(left <= 0 ? 'Обновление…' :
        (timer.phase === 'limited' ? 'Пауза Kufar, повтор через ' : 'До обновления — ') + duration(left));
    }
    return lines.join('\n');
  }

  function status(ids, counts, timers, stats) {
    if (ids !== live) {
      clocks = timers || {};
      scans = stats || {};
      syncedAt = performance.now();
    }
    if (counts) nav.querySelectorAll('.folder-count').forEach((el,i) => {
      groups()[i].count = counts[i];
      el.textContent = '(' + counts[i] + ')';
    });
    if (ids !== live) statusKnown = true;
    live = new Set(ids);
    syncActions();

    for (const light of nav.querySelectorAll('.light')) {
      const on = live.has(light.parentNode.dataset.id);
      light.classList.toggle('live', on);
      light.title = on ? 'Поиск работает' : 'Поиск остановлен';
      light.setAttribute('aria-label', light.title);
    }
  }

  let resetId=null;
  function markReset(id){
    resetId=id;
    root.classList.toggle('reset-current',!!id && profile===id);
    for(const row of nav.querySelectorAll('#market-list .filter-row')){
      row.classList.toggle('reset-row',row.dataset.profile===id);
    }
  }
  function render() {
    if(filters.length)window.kBookRecord?.('profiles',filters);
    popup.hidePopover();
    normalize();
    if (activeFolder && ![savedFeed,negativeFeed].includes(activeFolder) && !groups().includes(activeFolder)) activeFolder = groups().find(g => !g.name);
    const savedButton = document.getElementById('show-favorites');
    savedButton.disabled = false;
    savedButton.setAttribute('aria-current',String(activeFolder === savedFeed));
    document.getElementById('show-negative').setAttribute('aria-current',String(activeFolder === negativeFeed));
    root.classList.toggle('folder-mode', !!activeFolder);
    document.getElementById('favorite-frequency').hidden = activeFolder !== savedFeed;
    document.querySelector('.tab-row h1').textContent = activeFolder ? activeFolder.name || 'Без папки' : 'Kufar Monitor';
    root.classList.toggle('rail-off', layout.collapsed);
    marketUI.show(profile);
    const top = document.getElementById('catalog')?.scrollTop || 0;
    const bottom = document.getElementById('market-list')?.scrollTop || 0;
    const analysis = filters.filter(f=>marketUI.isMarket(f.profile));
    const closed=localStorage.getItem('market-closed')==='1';
    const folded=localStorage.getItem('filters-closed')==='1';
    const tools=document.getElementById('filter-tools');
    nav.innerHTML='<div class="market-head"><button id="market-toggle" aria-controls="market-list" aria-expanded="'+!closed+'">'+
      (closed?'▸':'▾')+' 📊 Аналитика ('+analysis.length+')</button><button id="market-new" title="Создать фильтр аналитики" aria-label="Создать фильтр аналитики">＋</button></div>'+
      '<div id="market-list" '+(closed?'hidden':'')+'>'+analysis.map(row).join('')+'</div>'+
      '<div class="market-head"><button id="filters-toggle" aria-controls="catalog" aria-expanded="'+!folded+'">'+
      (folded?'▸':'▾')+' 📁 Фильтры</button></div>'+
      '<div id="catalog" '+(folded?'hidden':'')+'>'+groups().map(folder).join('')+(byId('test')?row(byId('test')):'')+'</div>';
    document.getElementById('catalog').before(tools);
    tools.hidden=folded;
    window.syncMarketScope?.(profile,byId(profile)?.name);
    status(live);
    paintProgress();
    paintBadges(lastBadges,false);
    markReset(resetId);
    // Restore after timers and badges give the rows their full height.
    document.getElementById('catalog').scrollTop=top;
    document.getElementById('market-list').scrollTop=bottom;
  }

  function rename(g) {
    const answer = prompt(g ? 'Переименовать папку' : 'Название новой папки', g?.name || '');
    if (answer === null) return;
    const name = answer.trim();
    if (!name || name.length > 60 || groups().some(other => other !== g &&
        (other.name || 'Без папки').toLowerCase() === name.toLowerCase())) {
      return toast('Введите уникальное название от 1 до 60 символов', false);
    }
    change(() => {
      if (g) g.name = name;
      else groups().splice(groups().length-1, 0, {name, folded:false, ids:[]});
    });
  }

  function collapse(value) {
    return change(() => { layout.collapsed = value; });
  }
  document.getElementById('new-folder').onclick = () => { if (layout && !pending) rename(); };
  for (const [id,feed] of [['show-favorites',savedFeed],['show-negative',negativeFeed]])
  document.getElementById(id).onclick = () => withFilter(() => {
    if (activeFolder !== feed) {
      activeFolder = feed;
      profile = renderedKey = '';
      grid.replaceChildren();
      grid.scrollTop = 0;
      document.querySelector('#status').textContent = 'Загрузка…';
      render();
    }
    if (matchMedia('(max-width:950px)').matches) collapse(true);
    refresh(false,true);
  });
  document.getElementById('open-rail').onclick = () => collapse(false);
  document.getElementById('hide-rail').onclick = () => collapse(true);
  document.getElementById('rail-shade').onclick = () => collapse(true);

  const popup=document.createElement('div');
  popup.id='filter-menu';
  popup.setAttribute('popover','auto');
  document.body.append(popup);
  let opener, repeatPress;
  // A native popover can dismiss itself before the trigger receives the click.
  nav.addEventListener('pointerdown',e=>{
    repeatPress=opener?.contains(e.target)?opener:null;
  },true);
  popup.addEventListener('beforetoggle',e=>{
    opener?.setAttribute('aria-expanded',String(e.newState==='open'));
    if(e.newState==='closed')opener=null;
  });
  function menu(button,g,i){
    if(pending||busy)return;
    const repeat=opener===button||repeatPress===button;
    repeatPress=null;
    if(repeat){popup.hidePopover();return}
    const id=button.closest('.filter-row')?.dataset.profile;
    popup.hidePopover();
    opener=button;
    popup.replaceChildren();
    function option(label,fn,needsCatalog=false){
      const item=document.createElement('button');
      item.textContent=label;
      item.type='button';
      item.onclick=()=>{
        popup.hidePopover();
        if(needsCatalog)popup.dispatchEvent(new Event('open-catalog'));
        fn();
      };
      popup.append(item);
    }
    if(id){
      option('Изменить',()=>withFilter(()=>{
        openProfile(id);
        expandForm(true);
        if(matchMedia('(max-width:950px)').matches)collapse(true);
        document.getElementById('f-name').focus();
      }),true);
      option('Копировать',()=>marketUI.isMarket(id)?marketUI.create(true,id):withFilter(()=>clone([id])),true);
      if(!marketUI.isMarket(id))option('Копировать в аналитику',()=>marketUI.create(true,id),true);
      option('Экспортировать фильтр',()=>download('filter',id,byId(id).name));
      if(marketUI.isMarket(id))option('Очистить аналитику',()=>window.clearFilterAnalytics(id));
      option('Удалить',()=>withFilter(()=>deleteCurrent(id)),true);
    }else{
      option('Изменить',()=>rename(g));
      option('Копировать вместе с фильтрами',()=>{
        const name=prompt('Название копии папки',g.name+' (копия)');
        if(name!==null)withFilter(()=>clone([...g.ids],name));
      });
      option('Экспорт набора',()=>download('folder',g.name,g.name));
      option('Удалить',()=>{
        if(confirm('Удалить папку «'+g.name+'»? Фильтры останутся в разделе «Без папки».')){
          change(()=>{
            groups().splice(i,1);
            const loose=groups().find(x=>!x.name);
            loose.ids.push(...g.ids);
            loose.folded=false;
          });
        }
      });
    }
    button.setAttribute('aria-controls',popup.id);
    popup.showPopover();
    positionMenu();
    popup.firstElementChild.focus({preventScroll:true});
  }
  window.addEventListener('resize',positionMenu);
  nav.addEventListener('scroll',positionMenu,true);
  function positionMenu(){
    if(!opener)return;
    if(!opener.isConnected)return popup.hidePopover();
    const r=opener.getBoundingClientRect();
    popup.style.left=Math.max(6,Math.min(innerWidth-popup.offsetWidth-6,r.right-popup.offsetWidth))+'px';
    const below=innerHeight-r.bottom-9, above=r.top-9;
    const top=below>=popup.offsetHeight||below>=above?r.bottom+3:r.top-popup.offsetHeight-3;
    popup.style.top=Math.max(6,Math.min(top,innerHeight-popup.offsetHeight-6))+'px';

  }

  const transferNote=document.getElementById('transfer-note');
  function message(text,ok){
    if(document.getElementById('archive-dialog').open){
      transferNote.textContent=text;
      transferNote.classList.toggle('bad',!ok);
    }else toast(text,ok);
  }
  async function response(r){
    const data=await r.json();
    if(!r.ok)throw Error(r.status===404?'Проверьте выбор и перезапустите сервер Kufar Monitor':
      typeof data.detail==='string'?data.detail:'Неверный формат файла фильтров');
    return data;
  }
  function transfer(task){
    return withFilter(async()=>{
      if(pending||!layout)return message('Дождитесь сохранения папок',false);
      pending=true;
      const taskJob=window.kBusy?.start(document.querySelector('#archive-dialog[open]')||document.body,'Обрабатываем фильтры',{button:document.activeElement?.closest('button')})
      try{await task()}
      catch(e){message(e.message,false)}
      finally{taskJob?.finish();pending=false}
    });
  }
  function download(kind,key,name){
    return transfer(async()=>{
      const params=new URLSearchParams({kind,key,revision:layout.revision});
      const data=await response(await fetch('/api/filters/export?'+params,{cache:'no-store'}));
      const link=document.createElement('a');
      link.download='Kufar '+name.replace(/[^\p{L}\p{N} ()_-]/gu,'_').slice(0,90)+'.json';
      link.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(()=>URL.revokeObjectURL(link.href),30000);
      message('Файл подготовлен — '+link.download,true);
    });
  }
  document.getElementById('export-one').onclick=()=>download('filter',profile,byId(profile)?.name||'Фильтр');
  document.getElementById('export-all').onclick=()=>download('all','','Все фильтры');
  const picker=document.getElementById('import-file');
  document.getElementById('import-filter').onclick=()=>picker.click();
  picker.onchange=()=>{
    const file=picker.files[0];
    picker.value='';
    if(!file)return;
    transfer(async()=>{
      if(file.size>16*1024*1024)throw Error('Файл превышает 16 МБ');
      let data;
      try{data=JSON.parse(await file.text())}
      catch{throw Error('Не удалось прочитать JSON. Выберите файл экспорта Kufar Monitor.')}
      const result=await response(await fetch('/api/filters/import?revision='+encodeURIComponent(layout.revision),{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}));
      const current=activeFolder;
      layout=result.layout;
      if(current&&![savedFeed,negativeFeed].includes(current))activeFolder=groups().find(g=>g.name===current.name)||null;
      filters.push(...result.copies);
      if(!profile&&!activeFolder&&result.copies.length)openProfile(result.copies[0].profile);
      else render();
      message('Импортировано фильтров — '+result.copies.length+'. Автозапуск отключён.',true);
    });
  };

  nav.onclick = e => {
    const button = e.target.closest('button');
    if (!button) return;
    if(button.id==='filters-toggle'){
      localStorage.setItem('filters-closed',button.getAttribute('aria-expanded')==='true'?'1':'0');
      return render();
    }
    if(button.closest('#filter-tools'))return;
    if (button.dataset.id) {
      window.returnToFilter?.(button.dataset.id);
      select(button.dataset.id);
      if (matchMedia('(max-width:950px)').matches) collapse(true);
      return;
    }
    if(button.id==='market-new')return marketUI.create();
    if(button.id==='market-toggle'){
      localStorage.setItem('market-closed',button.getAttribute('aria-expanded')==='true'?'1':'0');
      return render();
    }
    const i = Number(button.closest('.folder')?.dataset.index);
    const g = groups()[i];
    const action = button.dataset.action;
    if(action==='more')return menu(button,g,i);
    if (action === 'feed' && !pending) withFilter(() => {
      profile = '';
      activeFolder = g;
      renderedKey = '';
      grid.replaceChildren();
      grid.scrollTop = 0;
      document.querySelector('#status').textContent = 'Загрузка…';
      render();
      if (matchMedia('(max-width:950px)').matches) collapse(true);
      refresh(false,true);
    });
    if(action==='fold')change(()=>{g.folded=!g.folded});
    if (action === 'start' || action === 'stop') {
      const ids = targets(button);
      if (button.disabled || !ids.length) return;
      withFilter(async () => {
        const results = await Promise.allSettled(ids.map(async id => {
          const r = await fetch('/api/' + action + '?profile=' + encodeURIComponent(id), {method:'POST'});
          if (!r.ok) throw Error();
        }));
        await refresh();
        const failed = ids.filter((id,j) => results[j].status === 'rejected');
        if (failed.length) toast('Ошибка для фильтров — ' + failed.map(id=>byId(id)?.name).join(', '), false);
        else toast((action === 'start' ? 'Запущено фильтров — ' : 'Остановлено фильтров — ') + ids.length, true);
      }, ids.includes(profile));
    }
  };

  function clearMarks() {
    nav.querySelectorAll('.over,.before').forEach(el => el.classList.remove('over','before'));
  }
  nav.ondragstart = e => {
    const target = e.target.closest('[draggable=true]');
    if (!target || pending) return e.preventDefault();
    drag = target.dataset.id ? {id:target.dataset.id} :
      {index:Number(target.closest('.folder').dataset.index)};
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain',drag.id || groups()[drag.index].name);
  };
  nav.ondragover = e => {
    const area = e.target.closest('.folder');
    if (!area || !drag) return;
    e.preventDefault();
    clearMarks();
    const row = drag.id && e.target.closest('[data-id]');
    (row || area).classList.add(row || !drag.id ? 'before' : 'over');
  };
  nav.ondragend = () => { drag = null; clearMarks(); };
  nav.ondrop = e => {
    const area = e.target.closest('.folder');
    if (!area || !drag) return;
    e.preventDefault();
    const to = Number(area.dataset.index);
    const before = e.target.closest('[data-id]')?.dataset.id;
    const {id,index} = drag;
    nav.ondragend();
    if (id && before === id) return;
    change(() => {
      const dest = groups()[to];
      if (id) {
        for (const g of groups()) g.ids = g.ids.filter(x => x !== id);
        dest.ids.splice(before ? dest.ids.indexOf(before) : dest.ids.length,0,id);
        dest.folded = false;
      } else {
        const [moving] = groups().splice(index,1);
        groups().splice(Math.min(to,groups().length-1),0,moving);
      }
    });
  };
  function feedOptions() {
    return {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({badges:true,market_tab:marketUI.tab,sale_period:marketUI.salePeriod,inline_stats:document.body.classList.contains('inline-feed'),negative:activeFolder===negativeFeed,favorites:activeFolder===savedFeed, groups:groups().map(g=>g.ids), selected:groups().indexOf(activeFolder)})};
  }
  async function clone(ids, folder=null) {
    if (pending) throw Error('Дождитесь сохранения папок');
    pending = true;
    try {
      const r = await fetch('/api/clone', {method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({ids,folder,revision:layout.revision})});
      const result = await r.json();
      if (!r.ok) throw Error(result.detail || 'Не удалось создать копию');
      layout = result.layout;
      filters.push(...result.copies);
      if (folder === null) openProfile(result.copies[0].profile);
      else {
        activeFolder = layout.folders[0];
        profile = renderedKey = '';
        grid.replaceChildren();
        render();
        refresh(false,true);
      }
      toast('Копия создана', true);
    } finally { pending = false; }
  }
  function parent(id) {
    if(marketUI.isMarket(id))return 'Аналитика';
    return groups().find(g=>g.ids.includes(id))?.name || 'Без папки';
  }
  return {filterHint, setAiProgress, paintBadges, viewed, render, syncActions, status, load, feedOptions, parent, clone, markReset};
})();
