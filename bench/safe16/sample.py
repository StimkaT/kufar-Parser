import collections,json,pathlib,re
p=pathlib.Path('safe16')
rows=json.loads(pathlib.Path('safe15/second.json').read_text(encoding='utf8'))[0]
print(collections.Counter(v[0] for v in rows.values()))
used={v[1].casefold() for v in rows.values() if v[1] and v[0]!='Невозможно оценить'}
models={}
for uid,(status,q,reason,*_) in rows.items():
    if q and q.casefold() not in used and reason.startswith(('Поиск не завершён','Нет цены')) and re.search(r'[a-zA-Z].*\d{2}',q.partition(' ')[2]) and '70745' not in q:
        models[q]=uid
        used.add(q.casefold())
        if len(models)==20: break
assert len(models)==20
print(list(models))
(p/'models.json').write_text(json.dumps(models,ensure_ascii=False),encoding='utf8')
