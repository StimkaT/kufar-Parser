import unittest
from datetime import datetime, timezone
from unittest.mock import patch, AsyncMock

import mowing
import resale
from notifier import TelegramNotifier
from test_resale import sample


class MowingTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.work, self.service = [q for _, q in mowing.presets()]

    def accepts(self, q, title, price, body="", **fields):
        ad = sample(price, subject=title, body=body, **fields)
        return resale.candidate(q, ad) and resale.allowed(q, resale.normalize(title+" "+body), ad)

    def test_work(self):
        for price in (150, 700):
            self.assertTrue(self.accepts(self.work, "Мотокоса", price, "STIHL FS55"))
        for price in (149.99, 700.01):
            self.assertFalse(self.accepts(self.work, "Триммер stihl fs 55", price))
        self.assertFalse(self.accepts(self.work, "Бензопила Husqvarna 236", 300))
        self.assertTrue(self.accepts(self.work, "STIHL FS55", 300))
        self.assertFalse(self.accepts(self.service, "Шнур стартера триммера Echo", 50))
        self.assertFalse(self.accepts(self.work, "Газонокосилка бензиновая Champion", 300))
        self.assertTrue(self.accepts(self.work, "Газонокосилка Champion", 300, "Briggs"))
        self.assertFalse(self.accepts(self.work, "Газонокосилка Stiga", 300, company_ad=True))

    def test_service(self):
        for price, body, expected in [(39, "глохнет", False), (40,"",True),
                (129.99,"",True), (130,"",False), (130,"глохнет",True), (131,"глохнет",False)]:
            self.assertEqual(self.accepts(self.service,"Триммер Stihl",price,body),expected)
        for title, price, expected in [("Самоходная газонокосилка",220,True),
                ("Газонокосилка несамоходная",150,False), ("Газонокосилка",180,False),
                ("Самоходная газонокосилка",220.01,False), ("Бензопила",80,False),
                ("Карбюратор для триммера",45,False)]:
            self.assertEqual(self.accepts(self.service,title,price,"Honda после зимы"),expected)
        self.assertFalse(self.accepts(self.service,"Бензокоса",80,"глохнет"))
        self.assertTrue(self.accepts(self.service,"STIHL FS 55",90,ad_parameters=[
            dict(p="region",v=7,vl="Минск"),dict(p="agricultural_machinery",vl="Триммеры")]))

    def test_dictionaries(self):
        for q, price in [(self.work,300),(self.service,90)]:
            for word in q["exclude_words"]:
                with self.subTest(word=word):
                    self.assertFalse(self.accepts(q,"Триммер STIHL FS 55",price,word.upper()))
        for trigger in mowing.TRIGGERS:
            self.assertTrue(self.accepts(self.service,"Мотокоса Echo",130,trigger))
        self.assertFalse(self.accepts(self.service,"Триммер Echo",65,"задиры, после зимы"))
        self.assertFalse(self.accepts(self.work,"Триммер STIHL FS 55",300,"не заводится"))

    async def test_notifications(self):
        for q, price, body in [(self.work,300,"Срочно"),(self.service,130,"Не заводится после зимы, торг")]:
            ad = sample(price,subject="Триммер Stihl FS 55",body=body)
            card = vars(ad).copy() if hasattr(ad,"__dict__") else dict(subject=ad.subject,
                description=body, price_byn=price, area_name=ad.area_name)
            with patch.object(resale,"usd_rate",AsyncMock(return_value=None)):
                await resale.enrich(card,q,datetime.now(timezone.utc),mowing.FOLDER)
            with patch("notifier.httpx.AsyncClient") as client:
                post = client.return_value.__aenter__.return_value.post
                post.return_value = unittest.mock.Mock()
                await TelegramNotifier("test","test").send(ad,card)
                payload = post.call_args.kwargs["json"]
                message = payload.get("caption") or payload["text"]
                for word in [q["name"],"Техника для покоса","Фаниполь","item/42","BYN",card["published"],
                             "срочно" if q is self.work else "не заводится, после зимы, торг"]:
                    self.assertIn(word,message)
