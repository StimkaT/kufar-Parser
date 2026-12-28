import unittest,time
from unittest.mock import patch
import model_evidence as m
import retail,pricing,httpx

class Round2(unittest.IsolatedAsyncioTestCase):
    def test_invalid_key(self):
        self.assertFalse(retail.valid_query('PITATEL TPR-014-041280124-12'))
        self.assertFalse(retail.matches('Bosch 185','Пильный диск Bosch 2.608.641.185'))
        self.assertFalse(retail.matches('Makita 6281','Makita 6281 DWAE'))
    def test_extraction(self):
        for title,q in [
            ('Дисковая пила Макита 5008MG','MAKITA 5008MG'),
            ('Электро лобзик BOSCH PSТ 700Е','BOSCH PST700E'),
            ('Перфоратор GBH2-26 DRE Bosch','BOSCH GBH2-26 DRE'),
            ('Дрель Bosch GSR 6-45 TE','BOSCH GSR 6-45 TE')]:
            self.assertEqual(m.resolve(dict(title=title)),q)
            self.assertTrue(retail.matches(q,q))
        for title in ['Кейс для болгарки Makita 9565CVR','Ротор к перфоратору Bosch GBH2-26 DRE','Шуруповерт Bosch на12V','Дрель Makita 1200W','Шлифмашина Makita 5008MG Bosch','Дрель Makita 5008MG на запчасти']:
            self.assertIsNone(m.resolve(dict(title=title)),title)
        self.assertEqual(pricing.profile(dict(title='AEG BS12 C2',text='На запасные части'),{})['kind'],'part')
        self.assertIsNone(m.resolve(dict(title='Дрель Makita 6271D',productClass='replica')))
    async def test_cooldown(self):
        host='shop.by'
        with patch.object(retail,'_cooldown',{}), patch.object(httpx.AsyncClient,'get',return_value=httpx.Response(429,headers={'Retry-After':'7200'})) as get:
            async with httpx.AsyncClient() as client:
                for i in range(2):
                    self.assertTrue((await retail.source(client,host,'Makita 9555HN'))['paused'])
                self.assertGreater(retail._cooldown[host]-time.monotonic(),7100)
                self.assertEqual(get.call_count,1)
