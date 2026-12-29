"""Public Belarus retail offers linked to an exact Onliner catalogue product."""
import re
import math
from urllib.parse import urlsplit
from collections import Counter

HOST='shop.api.onliner.by'
CAT='catalog.onliner.by'

def product_ref(name,url,key,pid):
    u=urlsplit(url)
    if (u.scheme!='https' or u.netloc!=CAT or not re.fullmatch('[a-z0-9_-]{1,100}',key)
            or u.path.split('/')[-1]!=key or type(pid)!=int or pid<=0):
        return
    return dict(name=name,url=url,key=key,pid=pid)

def linked(payload,title,url):
    refs=[]
    for p in payload.get('products',[]):
        if p.get('full_name')!=title or p.get('html_url')!=url:continue
        ref=product_ref(title,url,p.get('key') or '',p.get('id'))
        if ref and (p.get('prices') or {}).get('url')=='https://'+HOST+'/products/'+ref['key']+'/positions':
            refs.append(ref)
    if len(refs)==1:return refs[0]

def extract(ref,payload):
    shops=payload['shops']
    positions=payload['positions']['primary']
    if not isinstance(shops,dict) or not isinstance(positions,list):raise ValueError('schema')
    output=[]
    rejected=Counter()
    for pos in positions:
        try:
            sid=pos['shop_id']
            s=shops[str(sid)]
            if (not isinstance(sid,int) or sid<=0 or s['id']!=sid or pos['product_id']!=ref['pid']
                    or pos['product_url']!='https://catalog.api.onliner.by/products/'+ref['key']):
                rejected['identity']+=1
                continue
            price=pos['position_price']
            value=float(price['amount'])
            if price['currency']!='BYN' or not 0<value<1000000:
                rejected['currency']+=1
                continue
            shipping=pos.get('shipping') or {}
            delivery=pos.get('delivery') or {}
            if (not shipping.get('term') or shipping.get('preorder') is not False
                    or not (delivery.get('courier') or delivery.get('pickup_point'))
                    or pos.get('stock_status') not in (None,'in_stock')):
                rejected['availability']+=1
                continue
            if re.search(r'(?i)под заказ|уцен|восстанов|выставоч|с витрины|реплик|аналог\b|б/у|по карт|по подписк|только при|промокод|персональн|без гарант|не оригинал',
                         (pos.get('comment') or '')+' '+shipping['term']):
                rejected['conditions']+=1
                continue
            # position_price is the public base price. Ignore prime_info, installments and bank prices.
            seller=re.sub(r'[^a-zа-яё0-9]','',' '.join(s['title'].casefold().split()).removesuffix('.by'))
            if not seller:raise ValueError('seller')
            reviews=s.get('reviews') or {}
            rating=float(reviews.get('rating') or 0)
            if not math.isfinite(rating):raise ValueError('rating')
            output.append(dict(host=CAT,name=ref['name'],url=ref['url']+'#prices',seller=seller,
                               shopId=sid,bareOnly=ref.get('bareOnly',False),price=value,rating=rating,scale=5,reviews=int(reviews.get('count') or 0)))
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            rejected['invalid']+=1
    return dict(merchants=output,excluded=dict(rejected),listed=len(positions))

def designation(row,query):
    """Recover a full bare-tool code from text, or a unique standard bare package."""
    if not query or ' ' not in query:return
    brand,model=query.split(' ',1)
    brand=brand.lower()
    model=model.upper().replace(' ','')
    text=(row.get('title') or '')+' '+(row.get('text') or '')[:1800]
    if not (row.get('pricing') or {}).get('bare'):return
    if re.search(r'(?i)реплик|копия|подделк|на запчасти|неисправ|под ремонт|не работает|муляж|просекатель|корпус|переходник|чехол|адаптер|с кейсом|в кейсе|с аккумулятором|в комплекте акб',text):return
    if brand=='makita' and re.fullmatch(r'D(?:TD|DF|HP|GA|HR)\d{3}',model):
        suffix='Z'
    elif brand=='dewalt' and re.fullmatch(r'DC[HGSF]\d{3}F?',model):
        suffix='N'
    else:return
    if not re.search(r'(?i)\b'+brand+r'\b',text):return
    pat=r'\s*'.join(re.findall('[A-Z]+|[0-9]+',model))
    hits=re.findall(r'(?i)(?<![\w/-])'+pat+r'([a-z0-9/-]*)(?![\w/-])',text)
    if not hits or any(i.upper() not in ('',suffix) for i in hits):return
    if re.search(r'(?i)'+pat+r'\s+(?:NT|ZJ|RTJ|RFJ|KIT|SET|PRO)\b',text):return
    if not re.search(r'(?i)без\s+(?:акб|батаре|аккум)|тушк[аиу]',text):return
    return query.split()[0]+' '+model+suffix


def literal(row,query):
    model=query.split(' ',1)[1]
    code=r'\s*'.join(re.findall('[A-Z]+|[0-9]+',model.upper()))
    return bool(re.search(r'(?i)(?<![\w/-])'+code+r'(?![\w/-])',
                          row.get('title','')+' '+(row.get('text') or '')[:1800]))
