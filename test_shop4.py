import unittest, httpx, retail
from unittest.mock import patch

class ShopRows(unittest.IsolatedAsyncioTestCase):
    def page(self,body):
        return httpx.Response(200,text=body,request=httpx.Request('GET','https://shop.by/find/?findtext=Bosch'))
    row = ('<div class="ModelList__ModelBlockRow ShopItemList__ItemBlockRow" data-price="1924">'
           '<span class="ModelList__NameBlock">Bosch GDS 18V-780</span>'
           '<span class="ShopItemList__PriceItemBlock"><span class="PriceBlock__PriceFirst ">'
           '<span>1 924,00</span><span> Ђ</span></span></span></div>')
    def test_spare(self):
        self.assertFalse(retail.matches('Makita HR2410','О-кольцо 11 резиновое HR2410(13/8), MAKITA (213117-2) (оригинал)'))
    def test_seller(self):
        r=self.page(self.row)
        self.assertEqual(list(retail.parse('shop.by',r)),[('Bosch GDS 18V-780',str(r.url),'1924.00')])
    def test_invalid_price(self):
        for row in (self.row.replace('1924','1'),self.row.replace('Ђ','USD')):
            self.assertFalse(list(retail.parse('shop.by',self.page(row))))
    def test_split(self):
        r=self.page(self.row.split('<span class="ShopItem')[0]+self.row.replace('NameBlock','Other'))
        self.assertFalse(list(retail.parse('shop.by',r)))
    async def test_model(self):
        async with httpx.AsyncClient() as client:
            with patch.object(client,'get',return_value=self.page(self.row)):
                self.assertIsNone(await retail._fetch(client,'shop.by','Bosch GDS18-2',None))
                self.assertEqual((await retail._fetch(client,'shop.by','Bosch GDS18V-780',None))['price'],1924)
