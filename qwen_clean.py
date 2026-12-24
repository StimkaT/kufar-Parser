"""Build a separate, auditable training pool. Never write to the source databases."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import re
import tempfile

import product_class as pc
import training_data as td
import passport_rules as pr

OLD = 'run-ac2af1480cd3'
NEW = 'run-c2c7766589ea'
NUMERIC = set('мощность объём объем давление озу размер напряжение вес'.split())
UNKNOWN = {'не указано','не указан','не определено','нет данных','неизвестно'}
SIGNAL = re.compile(r'(?i)\d|\b(?:модель|артикул|бренд|марка|[a-z]{3,})\b')
CONDITION = re.compile(r'(?i)(?<!\w)(?:в отличном состоянии|в хорошем состоянии|в рабочем состоянии|как нов(?:ый|ая|ое)|б/у|новый|новая|новое)(?!\w)')
STANDARD = {v.casefold():v.lower() if k!='generic' else v for k,v in pc.LABELS.items()}
COMPAT = re.compile(r'(?i)\b(?:для|аналог|совместим\w* с|вместо|под аккумулятор\w*|как у|не)\s+[^,.;\n]*$')
ALIASES = {'керхер':'karcher','kärcher':'karcher','бош':'bosch','штиль':'stihl',
           'вортекс':'wortex','макита':'makita','хилти':'hilti','хускварна':'husqvarna',
           'деволт':'dewalt','деко':'deko','хилда':'hilda','хюпар':'huepar'}


ALIASES.update(pr.ALIASES)


def key(v):
    s = td.norm(v)
    return ALIASES.get(s,s)


def invalid(k,v,title,y):
    if not td.norm(v) or v.casefold() in UNKNOWN and k!='класс':
        return 'placeholder'
    if k in NUMERIC and not re.search(r'\d',v):
        return 'not_numeric'
    if k=='модель':
        if len(v)>35 or len(v.split())>4:
            return 'model_length'
        if td.norm(v) in {td.norm(x) for x in (title,y.get('тип',''),y.get('бренд',''))}:
            return 'model_copy'
    return ''


def parsed_ok(k,v,title,body,y):
    return (len(v)>1 and v.casefold() in (title+'\n'+body).casefold()
            and not invalid(k,v,title,y)
            and all(td.norm(v)!=td.norm(x) for x in y.values()))


class Validator:
    def __init__(self,old,pool):
        counts = defaultdict(Counter)
        words = set(pr.BRANDS)
        for row in [*old,*pool]:
            brand = row['answer'].get('бренд','').strip()
            if brand and brand.casefold() not in UNKNOWN:
                words.add(brand.casefold())
        for row in old:
            y=row['answer']
            if y.get('бренд'):
                counts[key(y['бренд'])][y['класс']] += 1
        self.classes={k:c.most_common(1)[0][0] for k,c in counts.items()}
        words.update(ALIASES)
        words.update(['de longhi','de-longhi','кёрхер'])
        self.words=sorted(words)
        self.pattern=re.compile(r'(?<!\w)(?:'+'|'.join(map(re.escape,sorted(words,key=lambda s:(-len(s),s))))+r')(?!\w)',re.I)

    def brands(self,title):
        result={}
        for pat in (self.pattern,pc.BRAND,pc.CN,pc.PRO):
            for m in pat.finditer(title.casefold()):
                if COMPAT.search(title[:m.start()]):
                    continue
                name=title[m.start():m.end()]
                if name.lower().startswith(('bosch ','бош ')):
                    name=name.split()[0]
                result.setdefault(key(name),name)
        return result

    def segment(self,t,d,y):
        tag=pc.classify(dict(title=t,text=d,attrs=y))[0]
        if tag in ('pro','replica','generic'):
            return pc.LABELS[tag].lower() if tag!='generic' else 'NoName'
        brand=key(y.get('бренд',''))
        if brand:
            return self.classes.get(brand,'китайский бренд' if tag=='cn' else 'брендовый')
        return 'не определено'

    def clean(self,row):
        t,d=row['title'],row['description']
        fixes=[]
        y={k.casefold().strip():v.strip() for k,v in row['answer'].items() if not td.field_error(k,v)}
        if row['source'] not in ('manual','pilot','2k'):
            value=y.get('модель','')
            if re.search(r'(?i)смотр|на фото|в наличии|по запросу|неизвест',value):
                del y['модель']
                fixes.append('bad_model')
            if 'состояние' not in y:
                states={m.group().lower() for m in CONDITION.finditer(t)}
                states.update(m.group().lower() for m in CONDITION.finditer(d)
                              if m.group().lower() not in ('новый','новая','новое')
                              or re.search(r'(?i)состояние\s*[:–-]?\s*$',d[:m.start()]))
                if len(states)==1 and not re.search(r'(?i)\bне\s+(нов|в отличном|в хорошем|в рабочем)',t+' '+d):
                    y['состояние']=states.pop()
                    fixes.append('condition_restored')
        found=self.brands(t)
        if len(found)>1 and not (row['source']=='manual' and key(y.get('бренд','')) in found):
            return None,'ambiguous_brand',fixes
        if found and key(y.get('бренд','')) not in found:
            if y.get('бренд','').casefold() not in UNKNOWN|{''}:
                return None,'brand_conflict',fixes
            y['бренд']=next(iter(found.values()))
            fixes.append('brand_restored')
        if row['source']!='manual':
            model,decision=pr.suggest(t,y,self.words)
            if model:
                if td.norm(y.get('артикул',''))==td.norm(model):
                    del y['артикул']
                    fixes.append('article_to_model')
                y['модель']=model
                fixes.append('model_restored')
        if row['source']!='manual' and pr.numeric_issue('мощность',y.get('мощность',''),t+' '+d)=='oil_grade':
            power=re.search(r'(?i)\b\d+(?:[.,]\d+)?\s*л[.]?\s*с\b[.]?',t)
            if power:
                y['мощность']=power.group()
                fixes.append('power_from_title')
        for k,v in list(y.items()):
            reason=invalid(k,v,t,y) or pr.numeric_issue(k,v,t+' '+d)
            if reason:
                fixes.append(reason)
                del y[k]
        inherited=STANDARD.get(y.get('класс','').casefold())
        if row['source'] in ('2k','pilot','manual') and inherited and not (
                inherited=='не определено' and 'brand_restored' in fixes):
            y['класс']=inherited
        else:
            y['класс']=self.segment(t,d,y)
        used={}
        for k in sorted(list(y),key=lambda k: (k not in ('тип','бренд','класс'),k=='модель',k)):
            value=td.norm(y[k])
            if value in used and {k,used[value]}!={'тип','категория'}:
                if k in ('бренд','тип','класс'):
                    return None,'core_duplicate',fixes
                del y[k]
                fixes.append('duplicate_value')
            else:
                used[value]=k
        if not y.get('тип'):
            return None,'no_type',fixes
        if set(y)<= {'тип','категория','класс'} and (
                found or self.brands(d) or SIGNAL.search(t+' '+d) or not d.strip()):
            return None,'type_only_signal',fixes
        if any(td.field_error(k,v) for k,v in y.items()):
            return None,'invalid_value',fixes
        return dict(row,answer=dict(sorted(y.items()))),'',fixes


def samples(db,run):
    return {i:dict(uid=i,title=t,description=d,answer=json.loads(a),source='2k' if run==OLD else '5k')
            for i,t,d,a in db.execute("SELECT uid,title,description,answer FROM samples WHERE run=? AND split='pool' ORDER BY rowid",(run,))}


def stats(rows,validator):
    n=hits=miss=fields=classes=0
    for row in rows:
        n+=1
        y=row['answer']
        fields+=len(y)
        classes+=bool(y.get('класс'))
        if validator.brands(row['title']):
            hits+=1
            miss+=not y.get('бренд')
    return dict(count=n,fields=fields,mean=round(fields/n,3),classes=classes,brand_titles=hits,missing=miss)


def build(db,extra,controls,rules,write=True):
    old,pool=samples(db,OLD),samples(db,NEW)
    if (len(old),len(pool))!=(2000,5000):
        raise ValueError('Неполные исходные данные')
    manual={i:td.fields(a) for i,a in db.execute('SELECT uid,answer FROM corrections')}
    pilot=td.pilots()[0]
    validator=Validator(old.values(),pool.values())
    conflicts={i for i in old.keys() & pool.keys() if old[i]['answer']!=pool[i]['answer']}
    reserved={str(u) for u,_,_ in controls}
    titles={td.norm(t) for _,t,_ in controls if t}
    prefixes={td.norm(d)[:80] for _,_,d in controls if d}
    sources={str(r['uid']):r for r in extra}
    def priority(r):
        uid=r['uid']
        return 0 if uid in manual else 1 if uid in pilot else 2 if uid in old else 3
    candidates=sorted(pool.values(),key=priority)+[r for i,r in old.items() if i not in pool]
    reserve=[r for i,r in sources.items() if i not in pool and i not in old]
    reserve.sort(key=lambda r:(priority(r),not r['description'],'тип' not in r['answer'],
                               -len(r['answer']),r['uid']))
    candidates.extend(reserve)
    fixes=Counter()
    rejected=Counter()
    review=[]
    accepted=[]
    audit=[]
    seen=set()
    used=set()
    chosen=set()
    for raw in candidates:
        if len(accepted)>=5000 and raw['uid'] not in pool:
            break
        uid=str(raw['uid'])
        base='original' if uid in pool else 'reserve'
        row=dict(raw,uid=uid)
        if manual.get(uid):
            row.update(answer=manual[uid],source='manual')
        elif uid in pilot and td.fields(pilot[uid][0]):
            row.update(answer=td.fields(pilot[uid][0]),source='pilot')
        elif uid in old:
            row=dict(old[uid])
        elif raw.get('source')=='manual':
            row['source']='manual'
        t,d=row['title'][:140],row['description'][:600]
        row.update(title=t,description=d)
        y=dict(row['answer'])
        # Ignore repeated machine values even when the fields have different names.
        freq=Counter(td.norm(v) for v in y.values())
        # Repeated machine values are quarantined below, before export.
        for k,v in rules(t,d).items():
            if k not in ('бренд','класс') and k not in y:
                y[k]=v
        row['answer']=y
        item,why,edits=validator.clean(row)
        if max(freq.values(),default=0)>=3:
            why='repeated_noise'
        text=(td.norm(t),td.norm(d))
        prefix=text[1][:80]
        if uid in reserved or text[0] in titles or (prefix and prefix in prefixes):
            why='control'
        elif not text[0] or td.SENSITIVE.search(t+' '+d):
            why='unsafe_input'
        elif uid in chosen or text in seen or (prefix and prefix in used):
            why='duplicate_text'
        if uid in conflicts:
            audit.append(dict(uid=uid,source=row['source'],reason=why or 'kept'))
        if why:
            rejected[base+':'+why]+=1
            review.append(dict(uid=uid,source=row['source'],reason=why,group=base))
            continue
        fixes.update(edits)
        chosen.add(uid)
        seen.add(text)
        if prefix:
            used.add(prefix)
        accepted.append(item)
    if len(audit)!=len(conflicts) or len(chosen)!=len(accepted):
        raise RuntimeError('Ошибка проверки конфликтов')
    report=dict(original=stats(pool.values(),validator),baseline=stats(old.values(),validator),
                clean=stats(accepted,validator),rejected=rejected,repairs=fixes,
                sources=Counter(r['source'] for r in accepted),conflicts=len(audit),
                conflict_result=Counter(r['source']+':'+r['reason'] for r in audit),
                reserve=len(chosen-pool.keys()),controls=len(reserved),training_started=False)
    print(json.dumps(report,ensure_ascii=False))
    if write:
        dest=td.AI/'qwen5000-clean'
        if dest.exists():
            raise FileExistsError(dest)
        stage=Path(tempfile.mkdtemp(prefix='clean-',dir=td.AI))
        for name,rows in [('pool',accepted),('review',review),('conflicts',audit)]:
            with (stage/(name+'.jsonl')).open('x',encoding='utf8') as f:
                for r in rows:
                    print(json.dumps(r,ensure_ascii=False),file=f)
        (stage/'manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        stage.rename(dest)
    return accepted,review
