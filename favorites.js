const favorites = (() => {
  const count = document.getElementById('favorite-count');
  const dialog = document.getElementById('favorite-confirm');
  const notices = document.getElementById('favorite-notices');
  const pending = new Map(), writing = new Set();
  let versions = {}, ready = false, selected = null;
  let negative = new Set();

  function paint(button) {
    const id = button.dataset.favorite;
    const down = button.hasAttribute('data-negative');
    const liked = down ? negative.has(id) : !!versions[id];
    if (!down) button.closest('.card').querySelector('.lot-note').hidden = !liked;
    button.setAttribute('aria-pressed', String(liked));
    button.disabled = !ready || pending.has(id) || writing.has(id);
    button.title = down ? (liked ? 'Восстановить из ЧС' : 'Добавить в ЧС') : liked ? 'Удалить из избранного' : 'Добавить в избранное';
    button.setAttribute('aria-label', button.title);
  }

  function update() {
    count.textContent = Object.keys(versions).length;
    document.getElementById('negative-count').textContent = negative.size;
    document.querySelectorAll('[data-favorite]').forEach(paint);
  }

  function sync(next, ids) {
    negative = new Set(ids);
    ready = true;
    versions = next;
    update();
  }

  async function write(id, version, source, hasPhoto, down = false) {
    if (writing.has(id)) return;
    writing.add(id);
    const task=window.kBusy?.start(document.activeElement||document.body,'Обновляем оценку лота',{key:'favorite-'+id,button:document.activeElement?.closest('button')})
    update();
    try {
      const url = '/api/favorites/' + encodeURIComponent(id);
      const response = down && negative.has(id)
        ? await fetch(url + '/negative',{method:'DELETE'})
        : await (version
        ? fetch(url + '?version=' + encodeURIComponent(version), {method:'DELETE'})
        : fetch(url, {method:'PUT',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({source,negative:down})}));
      if (!response.ok) throw Error();
      const result = await response.json();
      if (down) {
        delete versions[id];
        if (negative.has(id)) negative.delete(id);
        else negative.add(id);
      } else if (version) {
        if (versions[id] === version) delete versions[id];
      } else {
        negative.delete(id);
        versions[id] = result.version;
        if (hasPhoto && !result.photo_saved) toast('Сохранено в избранное. Фото доступно только по ссылке', false);
      }
    } catch {
      toast('Не удалось изменить оценку лота', false);
    } finally {
      task?.finish();writing.delete(id);
      update();
      refresh();
    }
  }

  function countdown({id, version, title}) {
    const notice = document.createElement('div');
    notice.className = 'favorite-notice';
    notice.innerHTML = '<div><strong></strong><span role="status">Удаление через <b>3</b> сек.</span></div><button type="button">Отменить</button><i></i>';
    notice.querySelector('strong').textContent = title;
    notice.querySelector('strong').insertAdjacentHTML('beforeend',window.dealBadge?.(id)||'');
    notices.append(notice);
    const start = performance.now();
    function cancel() {
      clearInterval(timer);
      pending.delete(id);
      notice.remove();
      update();
    }
    const timer = setInterval(() => {
      const left = Math.ceil(3 - (performance.now() - start) / 1000);
      if (left > 0) {
        const label = notice.querySelector('b');
        if (label.textContent !== String(left)) label.textContent = left;
      } else {
        cancel();
        if (versions[id] === version) write(id, version);
      }
    }, 50);
    notice.querySelector('button').onclick = cancel;
    pending.set(id, cancel);
    update();
  }

  window.addEventListener('pagehide', () => {
    for (const cancel of pending.values()) cancel();
  });
  dialog.addEventListener('close', () => {
    if (dialog.returnValue === 'remove' && selected && versions[selected.id] === selected.version)
      countdown(selected);
    selected = null;
  });

  function attach(el, ad) {
    const id = String(ad.ad_id);
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.favorite = id;
    button.textContent = '👍';
    const down = button.cloneNode();
    down.dataset.negative = id;
    down.textContent = '👎';
    down.onclick = () => write(id,null,el.querySelector('.sources')?.textContent ||
      filters.find(f=>f.profile===profile)?.name || '',!!ad.image_url,true);
    const note = document.createElement('button');
    note.type = 'button';
    note.className = 'lot-note';
    note.textContent = '💬 Комментарий по лоту';
    note.onclick = () => editLotNote(id,ad.subject);
    el.querySelector('.price').after(note);
    button.onclick = () => {
      if (versions[id]) {
        selected = {id, version:versions[id], title:ad.subject || 'Объявление ' + id};
        dialog.querySelector('p').textContent = selected.title;
        dialog.querySelector('p').insertAdjacentHTML('beforeend',window.dealBadge?.(id)||'');
        dialog.returnValue = '';
        dialog.showModal();
      } else {
        const source = button.closest('.card').querySelector('.sources')?.textContent ||
          filters.find(f=>f.profile===profile)?.name || '';
        write(id, null, source, !!ad.image_url);
      }
    };
    el.prepend(button,down);
    paint(button);
    paint(down);
  }

  return {attach, sync, blocked:id=>negative.has(String(id))};
})();

async function editLotNote(id,title) {
  const box = document.getElementById('lot-note');
  const get = s=>box.querySelector(s);
  const files = get('#lot-files'), input = get('input'), body = get('textarea');
  const record = get('#lot-record'), save = get('#lot-save'), cancel = get('#lot-cancel');
  const error = get('output'), clock = get('time'), photo = get('#lot-photo');
  const url = '/api/notes/' + encodeURIComponent(id);
  const session = new AbortController();
  const items = new Map();
  let stream, recorder, timer, saving = false, revision;
  function busy(value) {
    save.disabled = record.disabled = photo.disabled = body.disabled = value;
  }
  function stopMic() {
    clearInterval(timer);
    stream?.getTracks().forEach(t=>t.stop());
    clock.textContent = '';
    record.textContent = 'Записать голос';
    record.setAttribute('aria-pressed','false');
  }
  function add(kind,file,key) {
    const row = document.createElement('div');
    const media = document.createElement(kind==='voice'?'audio':'img');
    if (kind==='voice') media.controls = true;
    else media.alt = 'Фото к комментарию';
    media.src = file ? URL.createObjectURL(file) : url + '/' + key;
    const del = document.createElement('button');
    del.textContent = '×';
    del.title = kind==='voice'?'Удалить запись':'Удалить фото';
    del.setAttribute('aria-label',del.title);
    const release = () => {
      if (media.pause) media.pause();
      if (file) URL.revokeObjectURL(media.src);
      items.delete(row);
      row.remove();
    };
    del.onclick = ()=>{if (!saving) release()};
    items.set(row,{file,kind,key,release});
    row.append(media,del);
    files.append(row);
  }
  get('p').textContent = title || 'Лот ' + id;
  get('p').insertAdjacentHTML('beforeend',window.dealBadge?.(id)||'');
  body.value = error.textContent = input.value = '';
  busy(true);
  cancel.disabled = false;
  cancel.onclick = ()=>box.close();
  box.oncancel = e=>{if(saving)e.preventDefault()};
  box.onclose = () => {
    session.abort();
    if (recorder?.state==='recording') recorder.stop();
    stopMic();
    for (const item of items.values()) item.release();
  };
  box.showModal();
  const job=window.kBusy?.start(box,'Загружаем комментарий')
  try {
    const r = await fetch(url,{signal:session.signal});
    if(!r.ok) throw Error();
    const data = await r.json();
    if(session.signal.aborted) return;
    revision = data.revision;
    body.value = data.body;
    for (const f of data.files) add(f.mime==='audio/mpeg'?'voice':'photo',null,f.key);
    busy(false);
    body.focus();
  } catch {
    if(!session.signal.aborted) error.textContent = 'Не удалось загрузить комментарий';
    if(!session.signal.aborted)job?.fail('Не удалось загрузить комментарий',()=>{box.close();setTimeout(()=>editLotNote(id,title),0)})
    return;
  }finally{job?.finish()}
  photo.onclick = ()=>input.click();
  input.onchange = () => {
    for(const f of input.files) add('photo',f);
    input.value = '';
  };
  record.onclick = async () => {
    if(recorder?.state==='recording') {
      record.disabled = true;
      recorder.stop();
      return;
    }
    error.textContent = '';
    record.disabled = save.disabled = true;
    try {
      stream = await navigator.mediaDevices.getUserMedia({audio:true});
      if(session.signal.aborted) return stream.getTracks().forEach(t=>t.stop());
      recorder = new MediaRecorder(stream,{mimeType:'audio/webm;codecs=opus'});
      const chunks = [];
      recorder.ondataavailable = e=>{if(e.data.size)chunks.push(e.data)};
      recorder.onstop = () => {
        if(session.signal.aborted) return;
        stopMic();
        if(chunks.length) add('voice',new Blob(chunks,{type:'audio/webm'}));
        else error.textContent = 'Пустая запись. Повторите ещё раз';
        record.disabled = save.disabled = false;
      };
      recorder.start();
      const start = Date.now();
      clock.textContent = '00:00';
      timer = setInterval(()=>{
        const s = Math.floor((Date.now()-start)/1000);
        clock.textContent = [Math.floor(s/60),s%60].map(n=>String(n).padStart(2,'0')).join(':');
      },250);
      record.textContent = 'Остановить';
      record.setAttribute('aria-pressed','true');
      record.disabled = false;
    } catch {
      if(session.signal.aborted)return;
      stopMic();
      error.textContent = 'Микрофон недоступен. Проверьте разрешение на запись';
      record.disabled = save.disabled = false;
    }
  };
  save.onclick = async () => {
    saving = cancel.disabled = true;
    busy(true);
    const savingJob=window.kBusy?.start(box,'Сохраняем комментарий',{button:save})
    error.textContent = 'Сохранение…';
    const data = new FormData();
    data.append('body',body.value);
    data.append('revision',revision);
    for(const {file,kind,key} of items.values()) {
      if(key) data.append('keep',key);
      else data.append(kind,file);
    }
    try {
      const r = await fetch(url,{method:'POST',body:data,headers:{'X-Kufar-Note':'1'}});
      if(!r.ok) throw Error((await r.json()).detail || 'Ошибка сохранения');
      box.close();
      toast('Комментарий сохранён',true);
    } catch(e) {
      error.textContent = e.message;
      saving = cancel.disabled = false;
      busy(false);
    }finally{savingJob?.finish()}
  };
}
