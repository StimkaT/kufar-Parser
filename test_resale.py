import asyncio
import copy
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, AsyncMock

import app
import main
import resale
import resale_sets
from database import Database
from kufar_client import KufarClient


def sample(price=500, **fields):
    item = dict(ad_id=42, price_byn=round(price * 100), subject="Лазерный уровень",
                body="Срочно, торг", company_ad=False,
                list_time=datetime.now(timezone.utc).isoformat(),
                ad_parameters=[dict(p="region", v=5, vl="Минская область"),
                               dict(p="area", v=144, vl="Фаниполь")])
    item.update(fields)
    return KufarClient._map(None, item)


class ResaleTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.items = list(resale_sets.presets())
        self.q = self.items[0][1]
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_rules(self):
        self.assertEqual(len(self.items), 17)
        self.assertEqual(len({q["profile"] for _,q in self.items}), 17)
        for folder,q in self.items:
            for price in [q["min_price_byn"],q["max_price_byn"]]:
                self.assertTrue(resale.candidate(q,sample(price,subject=q["text_words"][0].upper())))
            self.assertFalse(resale.candidate(q,sample(price+1,subject=q["text_words"][0])))
            for stop in q["exclude_words"]:
                self.assertFalse(resale.allowed(q,resale.normalize("Текст " + stop.upper())))
        self.assertFalse(resale.candidate(self.q,sample(company_ad=True)))
        self.assertFalse(resale.candidate(self.q,sample(company_ad=None)))
        self.assertFalse(resale.candidate(self.q,sample(ad_parameters=[])))
        self.assertFalse(resale.candidate(self.q,sample(subject="Иное",body="Нивелир")))
        self.assertFalse(resale.allowed(self.q,"ип продавец"))
        self.assertTrue(resale.allowed(self.q,"отличная оптика"))

    async def test_threshold(self):
        db = Database(str(self.temp / "history.sqlite"))
        await db.connect()
        self.addAsyncCleanup(db.close)
        self.assertTrue(await db.claim_alert("a", "1", 500))
        self.assertTrue(await db.claim_alert("b", "1", 500))
        self.assertFalse(await db.claim_alert("a", "1", 500))
        self.assertFalse(await db.claim_alert("a", "1", 425))
        self.assertTrue(await db.claim_alert("a", "1", 424.99))
        self.assertFalse(await db.claim_alert("a", "1", 400))

    async def test_import_and_clone(self):
        data = {"queries":[{"profile":"old","name":"Old"}]}
        self.enterContext(patch.object(app, "LAYOUT_PATH", self.temp / "sidebar.json"))
        for module in [app,resale_sets]:
            self.enterContext(patch.object(module,"load_config",lambda:copy.deepcopy(data)))
            self.enterContext(patch.object(module,"save_config",data.update))
        await resale_sets.install()
        await resale_sets.install()
        self.assertEqual(len(data["queries"]),18)
        layout = await app.sidebar()
        self.assertEqual([len(g.ids) for g in layout.folders],[5,4,3,3,2])
        for name,ids in [("Копия",layout.folders[0].ids),(None,[self.q["profile"]])]:
            result = await app.clone(app.CloneRequest(revision=layout.revision, ids=ids, folder=name))
            layout = result["layout"]
            self.assertEqual(len(result["copies"]), len(ids))
            self.assertTrue(all(c["profile"] not in ids for c in result["copies"]))
            self.assertEqual(result["copies"][0]["exclude_words"], self.q["exclude_words"])
        self.assertEqual(data["queries"][0],{"profile":"old","name":"Old"})

    async def test_old_match_rechecked(self):
        client = KufarClient()
        self.addAsyncCleanup(client.close)
        async def pages(query, size):
            yield [sample(ad_id=11, list_time="100")]
        client.pages = pages
        item = dict(ad_id=42, price_byn=41000, body="торг", subject="Нивелир",
                    company_ad=False, list_time="100")
        self.enterContext(patch.object(resale, "item_data", AsyncMock(return_value=item)))
        ads = [ad async for ad in main.scan_ads(
            client, self.q, 30, datetime.now(timezone.utc), {"pages":0,"rows":0},
            None, [{"ad_id":"42"}], {"cursor":0})]
        self.assertEqual([(a.ad_id,a.price_byn) for a in ads], [("42",410)])

    async def test_worker(self):
        stop = asyncio.Event()
        state = dict(ads=[],found=0,started_at=1000000000)
        events = []
        prices = iter([500,425,424.99])
        async def pages(client,query,size):
            if query["region"] == "7":
                return
            price = next(prices)
            yield [sample(price),sample(ad_id=47,body="ТРЕБУЕТ РЕМОНТА"),sample(ad_id=49,list_time="100")]
            if price < 425:
                stop.set()
        async def cycle(waiter, **kwargs):
            waiter.close()
        self.enterContext(patch.object(main,"load_config",return_value={"queries":[self.q]}))
        self.enterContext(patch.object(main,"Database",return_value=Database(str(self.temp/"db"))))
        self.enterContext(patch.object(main,"TelegramNotifier",return_value=None))
        self.enterContext(patch.object(main.KufarClient,"pages",pages))
        self.enterContext(patch.object(asyncio,"wait_for",cycle))
        self.enterContext(patch.object(resale,"usd_rate",AsyncMock(return_value=3)))
        await main.run(stop,state,self.q["profile"],lambda *args:events.append(args))
        self.assertEqual(len(events),2)
        self.assertEqual(state["found"],1)
        card = state["ads"][0]
        self.assertEqual(card["price_byn"],424.99)
        self.assertEqual(card["markers"],["срочно","торг"])
        self.assertEqual(card["usd"],141.66)
        self.assertIn("Фаниполь",card["area_name"])

