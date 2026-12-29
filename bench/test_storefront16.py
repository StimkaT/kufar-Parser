import unittest
from unittest.mock import patch, AsyncMock
import httpx
import marketplaces as mp
import retail


class Storefront(unittest.IsolatedAsyncioTestCase):
    def test_links(self):
        self.assertEqual(mp.product_id('ozon.by','/product/makita-123/'),'123')
        self.assertEqual(mp.product_id('www.wildberries.by','/catalog/345/detail.aspx'),'345')
        for host in mp.SITES:
            for path in ['/search/', '/catalog/0/search.aspx','/product/random','/product/0']:
                self.assertIsNone(mp.product_id(host,path))
        offers=[dict(host='ozon.by',seller=str(i),url=f'https://ozon.by/product/a{i}-123/',price=100)
                for i in range(3)]
        self.assertEqual(len(mp.consensus(offers)['offers']),1)

    def test_prices(self):
        offer={'@type':'Offer','seller':{'name':'A'},'priceCurrency':'BYN','price':100,
               'shippingDetails':{'shippingDestination':{'addressCountry':'BY'}},'availability':'InStock'}
        item={'@type':'Product','name':'Makita HR2470','brand':'Makita','url':'/product/123','offers':offer}
        for label in ['за баллы','со скидкой','по карте','WB Кошелёк','по промокоду','бонусы','кешбэк','']:
            data=httpx.Response(200,json=dict(item,description=label))
            self.assertEqual(bool(list(mp.entries('ozon.by',data,'Makita HR2470'))),not label)

    async def test_unavailable(self):
        for html in ['<title>Доступ ограничен</title>','<html>нет результатов</html>']:
            with patch.object(retail,'_cooldown',{}):
                async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(200,text=html))) as c:
                    result=await retail._fetch(c,'ozon.by','Makita HR2470',None)
                    self.assertTrue(result['paused'])
                    self.assertEqual(result['failed'],'ozon.by')
                    self.assertIn('ozon.by',retail._cooldown)

    async def test_cache(self):
        fetch=AsyncMock(return_value=dict(host='ozon.by',marketOffers=[dict(price=100)]))
        with patch.object(retail,'_fetch',fetch),patch.object(retail,'_market_cache',{}),patch.object(retail,'_cooldown',{}),patch.object(retail,'_next',{}):
            args=(None,'ozon.by','Makita HR2470')
            first=await retail.source(*args)
            first['marketOffers'].clear()
            self.assertTrue((await retail.source(*args))['marketOffers'])
            fetch.assert_awaited_once()
