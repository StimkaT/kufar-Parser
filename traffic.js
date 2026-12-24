(()=>{
  const el=id=>document.getElementById('load-'+id), dialog=el('panel');
  const svg=dialog.querySelector('svg'), ranges=el('range').querySelectorAll('button');
  const num=n=>n.toLocaleString('ru-RU',{maximumFractionDigits:2});
  const date=m=>new Date(m*60000).toLocaleString('ru-RU',{timeZone:'Europe/Minsk',day:'2-digit',
    month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'});
  let period='all', timer, serial=0, selected=null;
  function readings(id,values){
    el(id).innerHTML=values.map(([k,v])=>'<div><small>'+k+'</small><b>'+v+'</b></div>').join('');
  }
  function chart({bins,start,step}){
    const W=Math.max(270,svg.clientWidth),H=180,left=43,right=W-9,top=15,base=149;
    const max=Math.max(2,...bins.map(row=>row[0]));
    const x=i=>left+(right-left)*(i+.5)/bins.length;
    const y=n=>base-(base-top)*n/max;
    let html='';
    for(const n of [0,Math.round(max/2),max]){
      html+='<path stroke="#293b53" d="M'+left+' '+y(n)+'H'+right+'"/>'+
        '<text x="36" y="'+(y(n)+4)+'" fill="#abc0da" text-anchor="end" font-size="11">'+num(n)+'</text>';
    }
    const last=bins.length-1, end=Math.min(Math.floor(Date.now()/60000),start+bins.length*step-1);
    for(const [m,pos,align] of [[start,left,'start'],[end,right,'end']]){
      html+='<text x="'+pos+'" y="170" fill="#abc0da" font-size="11" text-anchor="'+align+'">'+
        (end-start>1440?date(m).slice(0,5):date(m).slice(-5))+'</text>';
    }
    ['#93b7ff','#65dfb8','#ff947d'].forEach((color,k)=>{
      const points=bins.map((row,i)=>x(i)+','+y(row[k])).join(' ');
      html+='<polyline fill="none" stroke="'+color+'" stroke-width="2" points="'+points+'"/>';
      html+=bins.map((row,i)=>'<circle cx="'+x(i)+'" cy="'+y(row[k])+'" r="'+(last<2?4:1.6)+'" fill="'+color+'"/>').join('');
    });
    svg.setAttribute('viewBox','0 0 '+W+' '+H);
    svg.innerHTML=html+'<line y1="8" y2="150" stroke="#fff9" stroke-dasharray="3 4"/>';
    function show(i){
      i=Math.min(last,Math.max(0,i));
      const [total,ok,limited]=bins[i], m=start+i*step;
      for(const attr of ['x1','x2'])svg.lastElementChild.setAttribute(attr,x(i));
      el('tip').textContent=date(m)+(step>1?' – '+date(Math.min(end,m+step-1)):'')+
        ' · Всего '+num(total)+' · 2xx '+num(ok)+' · 429 '+num(limited);
    }
    svg.onpointermove=e=>show(selected=Math.floor((e.clientX-svg.getBoundingClientRect().left-left)/(right-left)*bins.length));
    svg.onpointerleave=()=>{selected=null;show(last)};
    svg.onkeydown=e=>{
      if(!['ArrowLeft','ArrowRight'].includes(e.key))return;
      e.preventDefault();
      show(selected=Math.min(last,Math.max(0,(selected??last)+(e.key==='ArrowLeft'?-1:1))));
    };
    show(selected??last);
  }
  function render(d){
    const {live:l,hour:h,kinds:k}=d;
    const state=el('state'), wait=l.items?.pause||0, search=l.search?.pause||0;
    state.classList.toggle('warn',!!(wait||search));
    state.textContent=(wait?'Проверки на паузе ещё '+wait+' с':'Автоматическая регулировка включена')+
      (search?' · Поиск на паузе ещё '+search+' с':'')+' · Обновлено '+new Date().toLocaleTimeString('ru-RU');
    readings('now',[['На контроле',num(l.count)],['В очереди',num(l.waiting)],
      ['Между проверками',num(l.interval)+' с'],['Поштучный обход',l.count?'≈ '+Math.ceil(l.cycle/60)+' мин':'—']]);
    el('live').textContent='Последние 60 минут · '+num(h[0])+' ответов · '+num(h[1])+' успешных · 429 — '+num(h[2])+
      ' · За текущую минуту '+num(d.current)+' · В среднем '+num(h[0]/60)+' в минуту. Минимальная пауза между карточками '+num(l.items?.delay??5)+' с.';
    const s=l.sweep;
    if(s?.total){
      el('live').textContent+=' Сверка аналитики за '+s.minutes+' мин · '+num(s.done)+' из '+num(s.total)+
        ' ('+num(100*s.done/s.total)+'%) · из поиска '+num(s.bulk)+' · по карточкам '+num(s.direct)+
        ' (есть пересечения) · ошибок '+num(s.errors)+' · за первый час '+num(s.hour)+
        ' · '+num(s.speed)+' лотов/ч за последние '+num(Math.floor(s.window/60))+' мин · осталось '+
        (s.eta==null?(s.window>=300?'нет прогресса':'идёт замер'):'≈ '+num(s.eta)+' мин')+
        (s.previous!=null?' · прошлый круг '+num(s.previous)+' мин, за первый час '+num(s.previous_hour)+' из '+num(s.previous_total):'');
    }
    const [total,ok,limited]=d.bins.reduce((a,b)=>a.map((v,i)=>v+b[i]),[0,0,0]);
    readings('totals',[['Всего',num(total)],['Успешные',num(ok)],['Ответы 429',num(limited)],['Доля 429',total?num(100*limited/total)+'%':'—']]);
    el('dates').textContent='С '+date(d.start)+' · Минск · Шаг '+d.step+' мин';
    el('kinds').textContent='Карточки '+num(k.items||0)+' · Поиск '+num(k.search||0)+' · Фото '+num(k.photos||0)+' · Прочие '+num(k.other||0);
    const x=d.limited_by_kind?.items||0;
    el('kinds').textContent+=' · 429 по карточкам: '+num(x)+' ('+(k.items?num(x*100/k.items):'0')+'%)';
    el('source').textContent=(d.first?'С '+date(d.first)+' зарегистрировано '+num(d.total)+' ответов. ':'')+
      'Источник — журнал приложения. Учитываются HTTP-ответы Куфара, включая повторы и перенаправления. Запросы без ответа не учтены.';
    chart(d);
  }
  async function update(user=true){
    clearTimeout(timer);
    const id=++serial;
    const job=user?window.kBusy?.start(dialog,'Загружаем статистику'):null
    ranges.forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.period===period)));
    try{
      const r=await fetch('/api/traffic?period='+period,{cache:'no-store'});
      if(!r.ok)throw Error();
      const data=await r.json();
      if(id===serial&&dialog.open){render(data);if(!user)window.kBusy?.stop(dialog)}
    }catch{
      if(id===serial)el('state').textContent='Не удалось обновить данные. Повтор через 5 секунд.';
      if(id===serial)job?.fail('Не удалось обновить статистику',()=>update())
    }finally{job?.finish()}
    if(dialog.open&&id===serial)timer=setTimeout(()=>update(false),5000);
  }
  ranges.forEach(b=>b.onclick=()=>{period=b.dataset.period;selected=null;update()});
  el('open').onclick=()=>{dialog.showModal();update()};
  el('close').onclick=()=>dialog.close();
  dialog.onclose=()=>{serial++;clearTimeout(timer)};
})();
