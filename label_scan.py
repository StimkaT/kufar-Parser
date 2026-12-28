"""Bounded re-read of model labels using the existing local OCR engine."""
import io,json,sqlite3,subprocess,re,math
from contextlib import closing
from PIL import Image,ImageOps,ImageFilter
import retail
import photo_series

VERSION=4

def regions(pages):
    ranked=[]
    for h,page in pages:
        if page.get('kind')!='Маркировка / другое':
            continue
        for line in page.get('lines',[]):
            box=line.get('box')
            if not isinstance(box,list) or len(box)!=4 or not all(isinstance(z,(int,float)) and math.isfinite(z) and 0<=z<=1 for z in box):
                continue
            x,y,w,b=box
            if min(w,b)<=0 or x+w>1.01 or y+b>1.01:
                continue
            t=line['text'].strip().upper()
            if re.search(r'SERIAL|СЕРИЙН|S/N|IMEI|GALAXY|HONOR|REDMI|KUFAR|^\d{7,}',t):
                continue
            label=re.search(r'\b(?:MODEL|TYPE|МОДЕЛЬ|ТИП|АРТ)\b',t)
            code=re.search(r'[A-ZА-Я]{1,6}\s*[-/]?\s*\d{2,5}|\b\d{3,4}[A-Z]{1,3}\b',t)
            power=re.search(r'\d\s*(?:[VWВ]|ВТ|HZ|ГЦ|RPM|MM|ММ)\b',t)
            logo = t in photo_series.BRANDS
            if not (label or code or power or logo):
                continue
            rank=4 if label else 3 if code and not power else 2 if logo else 1
            if rank>=3 and line['score']<.91:
                rank+=1
            dx=min(.30,max(.08,w*.45,b*3))
            dy=min(.27,max(.06,b*4))
            rect=(max(0,x-dx),max(0,y-dy),min(1,x+w+(.55 if label or logo else dx)),min(1,y+b+dy))
            if logo:
                rect = (max(0,x-.25), max(0,y-.20), rect[2], min(1,y+b+.40))
            ranked.append((rank,line['score'],h,rect,b > 1.6*w))
    selected=[]
    for rank,_,h,rect,vertical in sorted(ranked,reverse=True):
        if selected and (rank<3 or selected[0][0]==h):
            continue
        selected.append((h,rect,vertical))
        if len(selected)==2:
            break
    return selected

def crop(data,rect,vertical=False):
    with Image.open(io.BytesIO(data)) as original:
        if original.width*original.height>45000000:
            return
        im=ImageOps.exif_transpose(original)
        im=im.crop(tuple(round(a*z) for a,z in zip(rect,im.size*2)))
        if min(im.size)<8:
            return
        if vertical:
            im=im.transpose(Image.Transpose.ROTATE_90)
        scale=min(4,1600/max(im.size))
        im=im.resize(tuple(max(1,round(z*scale)) for z in im.size),Image.Resampling.LANCZOS)
        im=ImageOps.autocontrast(im.convert('L'),cutoff=1)
        if im.resize((1,1)).getpixel((0,0))<100:
            im=ImageOps.invert(im)
        buf=io.BytesIO()
        im.filter(ImageFilter.UnsharpMask(radius=1.4,percent=120,threshold=4)).save(buf,'PNG')
        return buf.getvalue()

def eligible(row):
    title = row.get('title') or ''
    text = retail.latin(title + ' ' + (row.get('text') or '')[:1200])
    pricing = row.get('pricing') or {}
    if (row.get('productClass') == 'replica' or pricing.get('kind') == 'part'
            or any(pricing.get(k) for k in ('broken', 'missing', 'doubtful'))
            or retail.PART_TITLE.search(title) or retail.accessory(title)
            or photo_series.EXCLUDE.search(title)):
        return False
    # Without a named brand only a supported multi-photo rule can confirm a model.
    return (any(re.search(category, title, re.I) for _, category, _ in photo_series.RULES)
            or any(re.search(r'\b' + re.escape(b) + r'\b', text, re.I) for b in retail.BRANDS))

def detect(uid,row):
    if not eligible(row):return {}
    import photo_ocr as o
    if not o.python.exists() or not o.path.exists():return {}
    pages=photo_series.reports({uid:row},all_categories=True).get(uid,[])
    targets=regions(pages)
    if not targets:return {}
    packets=[]
    with closing(sqlite3.connect(o.path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        cfg=o.config(db)
        if not cfg['auto']:return {}
        for h,rect,vertical in targets:
            hit=db.execute('SELECT raw FROM originals WHERE hash=?',(h,)).fetchone()
            if not hit or not hit[0]:continue
            raw=crop(hit[0],rect,vertical)
            if raw:
                header=('%d %d %d\n'%(len(raw),cfg['cpu'],cfg['free'])).encode()
                packets.append((h,header+raw))
    if not packets:return {}
    res=subprocess.run([str(o.python),'-B',str(o.ml.ROOT/'ocr_engine.py')],
        input=b''.join(p for _,p in packets),capture_output=True,timeout=60,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    answers=res.stdout.splitlines()
    if res.returncode or len(answers)!=len(packets):raise ValueError('incomplete OCR')
    lines=[]
    codes={}
    for (h,_),answer in zip(packets,answers):
        result=json.loads(answer)
        if result.get('pause'):raise TimeoutError()
        if result.get('error'):raise ValueError('OCR unavailable')
        lines.extend(result['lines'])
        found=photo_series.tokens(result['lines'])
        if found:codes[h]=found
    # A logo alone must not hide a different, complete branded marking.
    if codes and any(t not in photo_series.BRANDS for marks in codes.values() for t in marks):
        return {'labelCodes':codes}
    if codes:
        return {'labelCodes':codes, **confirm(row,lines)}
    return confirm(row,lines)

def confirm(row,lines):
    text=retail.latin(row.get('title','')+' '+(row.get('text') or '')[:1200])
    if photo_series.EXCLUDE.search(text) or re.search(r'без (?:акб|аккумулятора)|тушка|аккумуляторн',text,re.I):
        return {}
    candidates=set()
    for line in lines:
        if line['score']<.92:continue
        code=re.sub(r'(?i)^(?:model|type|модель|тип)\s*[:№-]?\s*','',line['text'].strip())
        for brand in retail.BRANDS:
            if not re.search(r'\b'+brand+r'\b',text,re.I):continue
            m=re.sub('^'+brand+r'\s+','',code,flags=re.I)
            if not re.fullmatch(retail.MODEL,m) and not retail.extended(brand+' '+m):continue
            if not re.search(r'\d',m) or m.isdigit():continue
            q=retail.identify(dict(title=text),{})
            if q and q.lower().replace(' ','')!=(brand+m).lower().replace(' ',''):continue
            if m!=code or retail.verified(brand,m,text):
                candidates.add((brand,m))
    if len(candidates)!=1:return {}
    brand,m=candidates.pop()
    if any(b != brand and re.search(r'\b'+re.escape(b)+r'\b',text,re.I) for b in retail.BRANDS):
        return {}
    if any(l['score']>=.94 and l['text'].strip().upper() in photo_series.BRANDS
           and l['text'].strip().upper()!=brand.upper() for l in lines):
        return {}
    return dict(brand=brand,model=m,source='OCR маркировки')
