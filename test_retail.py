import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import app
import radar
import retail


class RetailTests(unittest.TestCase):
    def test_free_model(self):
        query = 'lasertank 4-360 green'
        self.assertEqual(retail.normalize_query('  lasertank  4‑360 green '), query)
        self.assertTrue(retail.matches(query, 'Нивелир LaserTank 4–360 Green'))
        self.assertTrue(retail.matches('Лазер Линия Плюс', 'Уровень ЛАЗЕР Линия Плюс'))
        self.assertTrue(retail.matches('Apple iPhone 15 Pro Max', 'Apple iPhone 15 Pro Max'))
        for title in ('Lasertank 4-360', 'Lasertank 4-360 Red', 'Lasertank 14-360 Green',
                      'Lasertank 4-360 Green Pro', 'Lasertank 4-360 Green2',
                      'Other 4-360 Green', 'Кейс для '+query, 'Штатив '+query,
                      'Б/у '+query, query+' (уценка)', 'Case for '+query):
            self.assertFalse(retail.matches(query, title), title)
        for invalid in ('', ' ', 'Lasertank', 'Lasertank ---', 'Test https://site', 'a b@c.ru', 'A '*40):
            self.assertFalse(retail.normalize_query(invalid))

    def test_free_store_price(self):
        from unittest.mock import patch
        import httpx
        query = 'Lasertank 4-360 green'
        offers = [('Lasertank 4-360 red','/red','15'), ('Чехол для '+query,'/case','3'),
                  ('Нивелир '+query,'/green','250')]
        async def fetch(client, url, **kwargs):
            self.assertIn(query, kwargs['params'].values())
            return httpx.Response(200, text='ok', request=httpx.Request('GET',url))
        with patch.object(httpx.AsyncClient, 'get', fetch), patch.object(retail,'parse',return_value=offers), patch.object(retail,'_cache',{}):
            result = asyncio.run(retail.lookup(query))
            self.assertEqual(result['price'], 250)
            self.assertTrue(all(o['url'].endswith('/green') for o in result['offers']))
            query = 'Lasertank 4-360 blue'
            self.assertNotIn('price', asyncio.run(retail.lookup(query)))

    def test_tool_models(self):
        import pricing
        def profile(title):
            return pricing.profile({'title': title}, {})
        makita = profile('Шлифмашина ленточная MAKITA 9404')
        self.assertEqual(makita['query'], 'Makita 9404')
        self.assertTrue(pricing.compatible(makita, profile('ленточная шлифмашина makita 9404')))
        hilti = profile('УШМ HILTI AG 125-13S')
        self.assertEqual(hilti['query'], 'Hilti AG125-13S')
        self.assertFalse(pricing.compatible(hilti, profile('Ушм Hilti AG 125-19SE')))
        self.assertTrue(retail.matches('Makita 9404','Шлифмашина Makita 9404'))
        for code in ('2023', '1200 Вт', '125 мм', '532 BYN', '9404 руб.', '125x100'):
            self.assertIsNone(retail.identify({'title': 'Makita '+code}, {}), code)
        self.assertFalse(retail.matches('Makita 9404','Makita 9404 руб.'))

    def test_model_sources(self):
        row = dict(title='Шлифмашина', ai={'facts': {'бренд':'Makita'}},
                   photoModel={'Модель':'9404'})
        self.assertEqual(retail.identify(row, {}), 'Makita 9404')
        row['ai']['facts']['модель'] = 'HP1630'
        self.assertEqual(retail.identify(row, {}), 'Makita HP1630')
        row['title'] = 'Hilti AG 125-13S'
        self.assertEqual(retail.identify(row, {}), 'Hilti AG125-13S')
        row['ocr_confirmed'] = {'Модель':'AG125-19SE'}
        self.assertEqual(retail.identify(row, {}), 'Hilti AG125-19SE')
        self.assertEqual(retail.identify(row, {'model':'AG125-13S'}), 'Hilti AG125-13S')

    def test_exact(self):
        for title in ['Makita HP1620K','Makita HP1630','Кейс Makita HP1620','Аккумулятор для Makita HP1620']:
            self.assertFalse(retail.matches('Makita HP1620',title))
        self.assertTrue(retail.matches('Makita HP1620','Дрель MAKITA HP 1620'))
        self.assertFalse(retail.matches('Makita HP1620','Makita HP1620 K'))
        self.assertTrue(retail.matches('Makita HP 1620','Дрель Makita HP1620'))
        self.assertEqual(retail.identify(dict(title='Дрель Makita HP 1620, оригинал'),{}),'Makita HP1620')
        self.assertEqual(retail.identify(dict(title='Дрель Bosch GSB 16 RE'),{}),'Bosch GSB16RE')
        self.assertEqual(retail.identify(dict(title='Дрель',ocr_confirmed={'Бренд':'Makita','Модель':'HP1630'}),{}),'Makita HP1630')
        self.assertIsNone(retail.identify(dict(title='Кейс Bosch GSR 18'),{}))

    def test_sources(self):
        async def fake(client,host,query):
            return dict(price={'catalog.onliner.by':255,'shop.by':255,'www.21vek.by':275.88,'7745.by':316,'www.amd.by':265.44,'1k.by':265.44}[host])
        with patch.object(retail,'source',fake),patch.object(retail,'_cache',{}):
            result=asyncio.run(retail.lookup('Makita HP1630'))
            self.assertEqual(result['price'],265.44)
            self.assertEqual(result['confidence'],'средняя')

    def test_catalog(self):
        request=SimpleNamespace(headers={'x-kufar':'2'})
        with tempfile.TemporaryDirectory() as tmp,patch.object(radar,'DB',Path(tmp)/'db.sqlite3'):
            radar.save('123',dict(note='keep'),request)
            for price in [120,100]:
                record=radar.catalog_review('123',dict(offerReview=dict(decision='Выгодно',snapshot=dict(price=price))),request)
            self.assertEqual(record['note'],'keep')
            self.assertEqual(record['offerReview']['snapshot']['price'],120)
            self.assertEqual(radar.review_ids(),{'123'})
