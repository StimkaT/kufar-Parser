"""Public Belarus storefronts. Unknown delivery, seller or currency is not evidence."""
import json
import re
import statistics
from urllib.parse import urljoin, urlsplit

SITES = {'ozon.by': ('/search/', 'text'),
         'www.wildberries.by': ('/catalog/0/search.aspx', 'search')}


def products(node):
    if isinstance(node, list):
        for item in node:
            yield from products(item)
    elif isinstance(node, dict):
        if node.get('@type') == 'Product':
            yield node
        for key in ('@graph', 'itemListElement', 'item', 'mainEntity'):
            if key in node:
                yield from products(node[key])


def product_id(host, path):
    if host == 'ozon.by':
        match = re.fullmatch(r'/product/(?:[^/]+-)?([1-9]\d*)/?', path)
    elif host == 'www.wildberries.by':
        match = re.fullmatch(r'/catalog/([1-9]\d*)/detail\.aspx/?', path)
    else:
        return None
    return match[1] if match else None


def entries(host, response, query):
    import retail
    if 'application/json' in response.headers.get('content-type', ''):
        blocks = [response.text]
    else:
        blocks = re.findall(r'<script\b[^>]*application/ld\+json[^>]*>(.*?)</script>', response.text, re.I | re.S)
    for block in blocks:
        try:
            data = json.loads(block)
        except ValueError:
            continue
        for product in products(data):
            name = product.get('name', '')
            brand = product.get('brand', '')
            if isinstance(brand, dict):
                brand = brand.get('name', '')
            if brand.casefold() != query.split()[0].casefold() or not retail.matches(query, name):
                continue
            if not isinstance(name, str) or re.search(
                    r'(?i)восстановлен|уцен|б/у|неоригинал|совместим|муляж|реплик|копия|запчаст|аналог для', name):
                continue
            offers = product.get('offers') or []
            for offer in offers if isinstance(offers, list) else [offers]:
                if offer.get('@type') != 'Offer' or offer.get('priceCurrency') != 'BYN':
                    continue
                if offer.get('availability', '').split('/')[-1] != 'InStock':
                    continue
                if offer.get('itemCondition','NewCondition').split('/')[-1] != 'NewCondition':
                    continue
                if offer.get('eligibleCustomerType') or offer.get('priceSpecification') or re.search(
                        r'(?i)подписк|карт[аеоы]|кошел|premium|персональн|member|loyalty|wallet|cardprice|'
                        r'балл|бонус|скидк|купон|промокод|кешбэк|кэшбэк|discount|oldprice|saleprice|cashback|points|promo',
                        json.dumps(offer, ensure_ascii=False)+' '+name+' '+str(product.get('description',''))):
                    continue
                shipping = offer.get('shippingDetails', [])
                if not any(d.get('shippingDestination', {}).get('addressCountry') == 'BY'
                           and not d.get('doesNotShip') and not d['shippingDestination'].get('addressRegion')
                           and not d['shippingDestination'].get('postalCode')
                           for d in (shipping if isinstance(shipping, list) else [shipping])):
                    continue
                seller = offer.get('seller') or {}
                identity = ' '.join(seller.get('name', '').casefold().split())
                link = offer.get('url') or product.get('url')
                if not identity or not link:
                    continue
                url = urlsplit(urljoin('https://'+host, link))
                if url.scheme != 'https' or url.netloc != host or not product_id(host, url.path):
                    continue
                price = float(offer['price'])
                if not 0 < price < 1000000:
                    continue
                rating = seller.get('aggregateRating') or {}
                yield dict(host=host, url=url._replace(query='', fragment='').geturl(), name=name,
                           brand=brand.casefold(), seller=identity, price=price, rating=float(rating.get('ratingValue') or 0),
                           scale=float(rating.get('bestRating') or 5), reviews=int(rating.get('reviewCount') or 0),
                           sku=product.get('mpn') or '', specs=product.get('additionalProperty') or [])


def consensus(offers, verified=None):
    """verified maps (platform, seller, brand) to platform-confirmed badges only."""
    unique = {}
    seen = set()
    for o in sorted(offers, key=lambda x: (x['seller'], x['url'], x['price'])):
        key = o['seller']
        if o['host'] in SITES:
            link = (o['host'], product_id(o['host'], urlsplit(o['url']).path) or o['url'])
        else:
            link = (o['url'], o.get('shopId'))
        if key in unique or link in seen:
            continue
        seen.add(link)
        unique[key] = dict(o)
    rows = sorted(unique.values(), key=lambda o: o['price'])
    if not rows:
        return {}
    groups = []
    for i, first in enumerate(rows):
        for j in range(i+1, len(rows)+1):
            last = rows[j-1]['price']
            if last*9 > first['price']*11:
                break
            group = rows[i:j]
            mid = (i+j-1)//2
            center = (rows[mid]['price'] + rows[(i+j)//2]['price']) / 2
            if first['price']*10 >= center*9 and last*10 <= center*11:
                groups.append(group)
    groups.sort(key=lambda g: (-len(g), g[-1]['price']/g[0]['price']))
    group = groups[0]
    tied = any(len(g)==len(group) and g!=group for g in groups[1:])
    center = statistics.median(o['price'] for o in group)
    for o in rows:
        badge = (verified or {}).get((o['host'],o['seller'],o.get('brand')))
        score = {'official':30, 'dealer':20}.get(badge,0)
        score += 5 * (o.get('scale') == 5 and 4.7 <= o.get('rating',0) <= 5)
        score += 5 * (o.get('reviews',0) >= 100)
        if o in group and len(group)>1 and not tied:
            score += 20
            if any(x['host']!=o['host'] or (o.get('shopId') and x.get('shopId')
                    and x['shopId']!=o['shopId']) for x in group):
                score += 15
        if not tied and o['price'] < center*.9:
            score -= 30
        o['trust'] = score
    if tied:
        return dict(candidates=rows, offers=[], status='ambiguous')
    field = 'price' if len(group)>=3 else 'candidatePrice'
    return dict(candidates=rows, offers=group, status='priced' if field=='price' else 'preliminary',
                **{field:round(center,2)})


def for_listing(row, query, quote):
    import price_catalog
    text = (row.get('title','')+' '+(row.get('text') or '')).lower()
    def features(s):
        return {unit: set(re.findall(r'(?<!\d)(\d+(?:[.,]\d+)?)\s*'+unit+r'\b',s.lower()))
                for unit in ('вт','мм','в','ач','бар')}
    expected = features(text)
    valid = []
    for o in quote['marketOffers']:
        if not price_catalog.compatible(row,query,dict(offers=[o])):
            continue
        if o.get('sku') and not re.search(r'(?<!\w)'+re.escape(str(o['sku']).lower())+r'(?!\w)',text):
            continue
        specs = o.get('specs') or []
        if not isinstance(specs,list):
            specs = [specs]
        details = ' '.join(str(x.get('value',''))+' '+str(x.get('unitText',''))
                           for x in specs if isinstance(x,dict))
        actual = features(o['name']+' '+details)
        if any(v and expected[k] and v != expected[k] for k,v in actual.items()):
            continue
        valid.append(o)
    result = dict(quote)
    for k in ('price','candidatePrice','candidates','offers'):
        result.pop(k,None)
    result.update(status='unverified',offers=[])
    result.update(consensus(valid))
    return result



def combined(row, query, quote):
    """Aggregators may list the same merchants. Keep them out of seller counts."""
    direct = {'7745.by','www.amd.by','www.21vek.by'}
    sellers = list(quote.get('marketOffers',[]))
    catalogs = []
    for o in quote['offers']:
        if o['host']=='catalog.onliner.by' and o.get('merchants'):
            # Check this pool separately. A direct store can also be listed on Onliner.
            catalogs.extend(o['merchants'])
        elif o['host'] in direct:
            sellers.append(dict(o,seller=o['host']))
        elif o['host'] not in SITES:
            catalogs.append(dict(o,seller=o['host']))
    result = for_listing(row,query,dict(quote,marketOffers=sellers))
    linked=[o for o in catalogs if o.get('shopId')]
    if linked and not result.get('price'):
        checked=for_listing(row,query,dict(quote,marketOffers=linked))
        if checked.get('price') or not result.get('candidates'):
            result=checked
    if catalogs and not linked and not result.get('candidates'):
        result = for_listing(row,query,dict(quote,marketOffers=catalogs))
        if result.get('price'):
            result.update(status='preliminary',candidatePrice=result.pop('price'))
        for o in result.get('candidates',[]):
            o.pop('trust',None)
    result['marketOffers']=quote.get('marketOffers',[])
    result['confidence']='средняя' if result.get('price') else 'низкая'
    return result
