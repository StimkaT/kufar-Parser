"""Migration of the former purchase price and common filter checks."""

# Values displayed by the old UI for profiles predating saved purchase areas.
BOUNDS = {
    '1_1': (120,850), '1_2': (80,450), '1_3': (120,550), '1_4': (180,650),
    '1_5': (400,2000), '2_1': (180,850), '2_2': (220,850), '2_3': (120,750),
    '3_1': (220,550), '3_2': (40,160), '3_3': (150,550), '4_1': (80,550),
    '4_3': (250,1100)
}
def migrate(q):
    buy = q.get('purchase')
    old = (buy or {}).get('criteria')
    if buy is not None and 'criteria' in buy:
        q['purchase'] = {k:v for k,v in buy.items() if k != 'criteria'}
    if not q.get('profile', '').startswith('mkt_'):
        return
    if old is not None:
        for key in ('min_price_byn', 'max_price_byn'):
            if q.get(key) is None and old.get(key) is not None:
                q[key] = old[key]
    if buy is not None or not q.get('resale'):
        return
    for key, value in zip(('min_price_byn','max_price_byn'), BOUNDS.get(q.get('spec'), ())):
        if q.get(key) is None:
            q[key] = value
    if q.get('profile') == 'mkt_personal_resale_1_5' and q.get('category') == '14180' and q.get('category_params') == {'req':'3'} and not q.get('categories'):
        q.update(category='',category_params={},section='',subcategory='',
                 categories={'Ремонт и стройка':['Строительный инструмент','Строительное оборудование']})


def matches(q, card, details, facts, price):
    if q.get('only_free'):
        if not card.get('is_free'):
            return False
    else:
        low, high = q.get('min_price_byn'), q.get('max_price_byn')
        if low is not None or high is not None:
            if type(price) not in (int,float) or (low is not None and price < low) or (high is not None and price > high):
                return False
    # Membership already encodes the category and Kufar query. Recheck
    # titles because legacy purchase keywords could widen the collection.
    title = details.get('title') or facts.get('title') or card.get('subject') or ''
    body = details.get('description') or card.get('description') or ''
    text = (title + ' ' + body).casefold()
    if q.get('resale'):
        import resale, mowing
        if q.get('spec') in mowing.SPECS:
            return True  # Custom machinery rules run during capture.
        words = q.get('text_words') or []
        title, text = resale.normalize(title), resale.normalize(text)
        return (not words or any(resale.contains(title, w) for w in words)) and not any(
            resale.contains(text, w) for w in q.get('exclude_words', []))
    words = [w.casefold() for w in q.get('text_words', []) if w.strip()]
    return (not words or any(w in text for w in words)) and not any(
        w.casefold() in text for w in q.get('exclude_words', []) if w.strip())
