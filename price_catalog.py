"""Index the current quotes by exact designation. History is never a live price."""
from collections import defaultdict
import re
import statistics
import retail

SCHEMA="""
CREATE TABLE IF NOT EXISTS product_history(
 k TEXT, checked REAL, body TEXT, PRIMARY KEY(k,checked,body));
CREATE TRIGGER IF NOT EXISTS price_capture AFTER INSERT ON quotes
 WHEN json_extract(new.body,'$.price')>0
 BEGIN
 INSERT OR IGNORE INTO product_history VALUES(new.k,json_extract(new.body,'$.at'),new.body);
 END;
"""
def seed(db):
    if not db.execute('select 1 from product_history limit 1').fetchone():
        db.execute("""insert or ignore into product_history
            select k,json_extract(body,'$.at'),body from quotes where json_extract(body,'$.price')>0""")
        db.commit()

def signature(q):
    brand,model=retail.latin(q).lower().split(' ',1)
    return brand,re.sub(r'(?<=[a-zа-я]) +(?=\d)|(?<=\d) +(?=[a-zа-я])','',model)

def compatible(row,q,data):
    if not retail.confirmed_extension(row,q,data):return False
    p=row.get('pricing') or {}
    text=(row.get('title') or '')+' '+(row.get('text') or '')
    for o in data['offers']:
        name=o['name']
        if q.lower().startswith('oasis ') and re.search(r' 400$',name):
            if not re.search(r'(?i)\b400\s*(?:Вт|W)\b',text):return False
        if re.search(r'(?i)набор|комплект инструментов| \+ ',name):return False
        bare=bool(re.search(r'(?i)без акб|без аккумулятора|тушка|solo|body only',name))
        if bool(p.get('bare'))!=bare:return False
        if re.search(r'(?i)аккумуляторн|шурупов[её](?:рт|тр)|гайков[её]рт|\bакб\b',text) and not bare:
            if not any(s in text for s in re.findall(r'\b\d{7,10}\b',name)):return False
        for color in ('black','white','green','blue','red'):
            if bool(re.search(r'(?i)\b'+color+r'\b',name))!=bool(re.search(r'(?i)\b'+color+r'\b',text)):return False
    return True


class Catalog:
    def __init__(self,quotes,records,now):
        self.by_model=defaultdict(list)
        self.manual=defaultdict(set)
        for k,d in quotes.items():
            q=d.get('query')
            if (d.get('price') and q and retail.valid_query(q) and now-d.get('at',0)<retail.quote_ttl(d)
                    and k=='q:'+retail.normalize_query(q).lower()):
                self.by_model[signature(q)].append(d)
        for r in records.values():
            q=r.get('retailModel')
            if q and retail.valid_query(q) and signature(q) in self.by_model:
                self.manual[signature(q)[0]].add(q)

    def alternative(self,row,q):
        if not q or not retail.valid_query(q):return
        options=[d for d in self.by_model.get(signature(q),()) if compatible(row,q,d)]
        if len(options)==1:return options[0]

    def recover(self,row):
        title=row.get('title') or ''
        text=retail.latin(title+' '+(row.get('text') or '')[:1600])
        if (retail.accessory(title) or retail.PART_TITLE.search(title) or
                re.search(r'(?i)на запчасти|на запасные части|реплика|копия|совместим|без двигателя',text)):return
        brands={b for b in re.findall(r'(?i)\b[a-z][a-z0-9-]+\b',text.lower()) if b in self.manual}
        choices={q for b in brands for q in self.manual[b] if retail.matches(q,text)}
        if len(choices)==1 and len(brands)==1:return choices.pop(),'Ручное подтверждение и текст'
        from tool_series import identify_title
        candidate=identify_title(title,row.get('text') or '')
        if candidate:return candidate,'Тип товара и полная маркировка в тексте'
        photo=row.get('vision') or {}
        brand=retail.latin(photo.get('brand') or '')
        code=(photo.get('model') or '').upper()
        if not brand or not code or not re.fullmatch(retail.BRAND,brand):return
        code=re.sub('^'+re.escape(brand)+r'[- ]+','',code,flags=re.I)
        q=retail.canonical(brand,code)
        if not retail.valid_query(q) or not re.search('[A-Z]',code) or re.fullmatch(r'\d+(?:V|W|MM|AH)',code):return
        if not re.search(r'(?i)(?<![\w/-])'+r'\s*'.join(map(re.escape,retail.codes(code)))+retail._VARIANT,text):return
        if any(b.lower()!=brand.lower() and re.search(r'(?i)\b'+re.escape(b)+r'\b',text) for b in retail.BRANDS):return
        return q,'Маркировка на фото и в тексте'


def reason(row,status,partial):
    p=row.get('pricing') or {}
    q=row.get('retailQuery')
    d=row.get('autoQuote') or {}
    if row.get('productClass')=='replica':return 'Реплика'
    if p.get('kind')=='part' or retail.PART_TITLE.search(row.get('title','')):return 'Запчасть'
    if row.get('priceRejected'):return 'Не подтверждены модель или комплектация предложения'
    if not q:
        if re.search(r'(?i)\bBosch\s+\d-\d{2}\s+DRE\b',row.get('title','')):
            return 'Не подтверждены префикс модели Bosch и комплектация'
        if retail.accessory(row.get('title','')):return 'Признаки аксессуара или исключённый тип объявления'
        if (row.get('vision') or {}).get('model'):return 'Маркировка на фото требует подтверждения'
        return 'Не подтверждены бренд и точная модель'
    if partial:return 'Поиск не завершён · '+', '.join(partial)
    if row.get('refreshError') or d.get('error'):return 'Источник временно недоступен'
    if d.get('status')=='not_found':return 'Поиск завершён без точного совпадения'
    if d:return 'Нет цены с подтверждённым статусом поиска'
    return 'Ожидается проверка цены'


def checked(row,q,data):
    # Revalidate recovered identities. For legacy quotes remove only demonstrable
    # mismatches, retaining the original observation and timestamp in storage.
    strict=row.get('modelEvidence') or retail.designation(retail.latin(
        (row.get('title') or '')+' '+(row.get('text') or '')[:1600]))
    kept=[]
    for o in data['offers']:
        name=o.get('name') or ''
        if data.get('variant')=='black':
            if not re.search(r'(?i)\b(?:black|ч[её]рн\w*)\b',(row.get('title') or '')+' '+(row.get('text') or '')):continue
        if re.search(r'(?i)шлифподошва|переходная рамка|пистолет распылительный',name):continue
        if re.search(r'(?i)\bнабор\b(?! бит\b)',name) and not re.fullmatch(r'(?i)DeWalt DCK[\w-]+',q):continue
        if strict and not compatible(row,q,dict(offers=[o])):continue
        kept.append(o)
    if kept==data['offers']:return data
    price=round(statistics.median(o['price'] for o in kept),2) if kept else None
    return dict(data,price=price,offers=kept,confidence='низкая')
