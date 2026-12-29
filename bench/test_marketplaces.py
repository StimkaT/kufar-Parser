import unittest, json, httpx, retail, marketplaces as mp
from unittest.mock import patch

class TestMarket(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.q='Makita HR2470'
        self.o=dict(priceCurrency='BYN',price='100',availability='https://schema.org/InStock',
                    seller=dict(name='Store'),shippingDetails=dict(shippingDestination=dict(addressCountry='BY')))
        self.o['@type']='Offer'

    def parse(self,h='ozon.by',name='Перфоратор Makita HR2470',**kwargs):
        path = '/product/1' if h == 'ozon.by' else '/catalog/1/detail.aspx'
        data={'@type':'Product','name':name,'brand':'Makita','url':path,'offers':dict(self.o,**kwargs)}
        return list(mp.entries(h,httpx.Response(200,json=data),self.q))

    def test_strict(self):
        for h in mp.SITES:
            self.assertEqual(self.parse(h)[0]['price'],100)
        for kw in [dict(priceCurrency='RUB'),dict(availability='OutOfStock'),dict(shippingDetails=[]),
                   dict(name='Makita HR2470FT'),dict(name='Кейс для Makita HR2470'),dict(name='Makita HR2470 по карте'),
                   dict(seller={}),dict(url='https://other.invalid/example')]:
            self.assertFalse(self.parse(**kw))

    def test_consensus(self):
        offers=[dict(self.parse()[0],seller=str(i),url=str(i),price=p) for i,p in enumerate([20,90,100,110,250])]
        offers[2].update(host='www.wildberries.by',rating=4.9,scale=5,reviews=101)
        scores={('ozon.by','1','makita'):'official',('ozon.by','3','makita'):'dealer'}
        result=mp.consensus(offers+[offers[0]],scores)
        self.assertEqual(result['price'],100)
        self.assertEqual([o['trust'] for o in result['candidates']],[-30,65,45,55,0])
        self.assertEqual(mp.consensus(offers[1:3])['candidatePrice'],95)
        self.assertNotIn('price',mp.consensus(offers[:2]))
        self.assertFalse(mp.for_listing(dict(title='Перфоратор 800 Вт'),self.q,
            dict(marketOffers=[dict(offers[0],name=self.q+' 600 Вт')])).get('candidatePrice'))

    async def test_block(self):
        with patch.object(retail,'_cooldown',{}):
            async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(498))) as client:
                self.assertTrue((await retail._fetch(client,'www.wildberries.by',self.q,None))['paused'])

    def test_models(self):
        self.assertEqual(retail.identify(dict(title='Циркулярная пила EINHELL TC-CS 860'),{}),'Einhell TC-CS 860')
        self.assertFalse(retail.accessory('Циркулярная пила для металла'))
        self.assertTrue(retail.accessory('Полотно для сабельной пилы'))

    async def test_queue_boundary(self):
        async def fake(client,h,*args):
            if h=='ozon.by':return dict(host=h,marketOffers=self.parse())
        with patch.object(retail,'source',fake),patch.object(retail,'_cache',{}):
            result=await retail.lookup(self.q)
        self.assertNotIn('price',result)
        self.assertEqual(result['candidatePrice'],100)
        self.assertEqual(mp.for_listing(dict(title='Перфоратор Makita HR2470'),self.q,result)['candidatePrice'],100)

    def test_confirmed_ocr(self):
        import photo_series
        row=dict(title='Шлифмашина P.I.T. PWS115-C',vision=dict(model='PWS115-C'))
        self.assertEqual(photo_series.corroborated(row)[0],'P.I.T. PWS115-C')
        row['vision']['model']='PWS115'
        self.assertIsNone(photo_series.corroborated(row))
