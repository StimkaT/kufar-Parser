import asyncio
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch, AsyncMock

import httpx
import app
import favorites
import lot_queue as queue
import lot_tracking as tracking
import market
import traffic


class ManualCheck(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for mod in (favorites,market):
            self.enterContext(patch.object(mod,"PATH",root/(mod.__name__+".db")))
        self.gate = traffic.Pace("items",5,2)
        self.enterContext(patch.object(traffic,"gates",{"items":self.gate}))
        self.enterContext(patch.object(queue,"_pending",{}))
        self.enterContext(patch.object(favorites,"blocked",set()))
        await market.init()
        await tracking.init()
        card = dict(ad_id="17",subject="Дрель",price_byn=100,saved_at=1,
                    image_url=None,list_time="2026-01-01T00:00:00Z")
        await favorites.save(card,"Тест")
        await market.capture("mkt_a",card,datetime.now(timezone.utc))
        for connect in (market.connect,favorites.connect):
            await tracking.check(None,1,connect,result=("active",dict(subject="Дрель",price_byn=10000)))
        self.fetch = self.enterContext(patch.object(tracking,"fetch",AsyncMock(
            return_value=("active",dict(subject="Дрель",price_byn=8000,body="Новое описание",
                                        images=[dict(path="sample.jpg")])))))
        self.enterContext(patch.object(favorites,"download",AsyncMock(return_value=(b"img","image/jpeg"))))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app.app),base_url="http://127.0.0.1:8000"))
        self.worker = asyncio.create_task(queue.monitor())
        await asyncio.sleep(0)

    async def asyncTearDown(self):
        self.worker.cancel()
        await asyncio.gather(self.worker,return_exceptions=True)

    async def post(self, uid="17"):
        return await asyncio.wait_for(self.client.post("/api/tracking/"+uid+"/refresh"),5)

    async def test_shared_and_duplicate(self):
        self.gate.cache["https://www.kufar.by/item/17"] = (9999999999,None)
        results = await asyncio.gather(self.post(),self.post())
        self.assertEqual([x.status_code for x in results],[200,200])
        self.fetch.assert_awaited_once()
        self.assertFalse(self.gate.cache)
        for history in (tracking.history,market.history):
            data = await history("17")
            self.assertEqual(data["summary"]["price"],80)
            self.assertEqual(data["details"]["description"],"Новое описание")
            self.assertEqual(len(data["photos"]),1)
            self.assertEqual(len(data["events"]),2)
        lots = await queue.inventory()
        stamp = next(t for a,_,t in lots["17"] if not a)
        self.assertIsNone(queue.Schedule().choose(lots,stamp+179,2))
        self.assertEqual(queue.Schedule().choose(lots,stamp+180,2),"17")

    async def test_frequency(self):
        async def change(query, code=200):
            result = await self.client.put("/api/favorite-rate?"+query)
            self.assertEqual(result.status_code,code)
        await change("minutes=0",422)
        await change("minutes=1&uid=99",404)
        await change("minutes=1&uid=17")
        await change("minutes=6")
        data = await queue.rate_status()
        self.assertEqual(data["minutes"],6)
        self.assertEqual(data["items"]["17"]["minutes"],1)
        lots = await queue.inventory()
        stamp = next(t for a,_,t in lots["17"] if not a)
        lots["99"] = [(True,3,0)]
        self.assertEqual(queue.Schedule().choose(lots,stamp+60,5),"17")
        await change("minutes=0&uid=17")
        lots = await queue.inventory()
        self.assertIsNone(queue.Schedule().choose(lots,stamp+359,5))
        self.assertEqual(queue.Schedule().choose(lots,stamp+360,5),"17")

    async def test_failures(self):
        for status,code in (("error",502),("limited",429)):
            self.fetch.return_value = (status,{})
            self.assertEqual((await self.post()).status_code,code)
        for history in (tracking.history,market.history):
            data = await history("17")
            self.assertEqual(data["summary"]["price"],100)
            self.assertEqual(len(data["events"]),1)

    async def test_unknown_and_pause(self):
        self.assertEqual((await self.post("99")).status_code,404)
        self.gate.resume = 9999999999
        self.assertEqual((await self.post()).status_code,429)
        self.fetch.assert_not_awaited()
