import asyncio
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import bulk_check as bulk
import sweep_pages as pages
import traffic
import test_bulk_check


def card(uid):
    return SimpleNamespace(ad_id=str(uid),price_byn=100,list_time=None)


class PagesTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await test_bulk_check.BulkTest.asyncSetUp(self)
        self.enterContext(patch.object(pages,"_active",{}))

    async def test_checkpoint_and_fallback(self):
        pages.register("a",dict(category="1"),None)
        async def fetch(q,size,cursor,sweep):
            self.assertTrue(sweep)
            self.assertEqual(size,100)
            result = [card(1),card(1)] if cursor is None else [card(99)]
            await bulk.reconcile(result,time.time())
            return result,"next"
        client = SimpleNamespace(_page=AsyncMock(side_effect=fetch))
        await pages.step(client)
        self.assertEqual((await bulk.report())["done"],1)
        pages.unregister()
        self.assertFalse(await pages.step(client))
        await bulk.start()
        pages.register("a",dict(category="1"),None)
        await pages.step(client)
        self.assertEqual(client._page.await_args.args[2],"next")
        self.assertFalse(await pages.step(client))  # repeated cursor
        self.assertEqual((await bulk.report())["done"],1)
        import lot_queue, favorites, market, lot_tracking
        self.enterContext(patch.object(favorites,"PATH",market.PATH.with_name("favorites.db")))
        await lot_tracking.init()
        self.assertIn("2",(await lot_queue.inventory()).pending)

    async def test_stopped_and_shared_scopes(self):
        stop = asyncio.Event()
        pages.register("a",dict(category="1"),stop)
        pages.register("b",dict(category="1"),None)
        self.assertEqual(len(pages.groups()),1)
        stop.set()
        self.assertIsNone(await pages.choose())

    async def test_failure_retains_position(self):
        pages.register("a",dict(category="1"),None)
        client = SimpleNamespace(_page=AsyncMock(side_effect=[([card(99)],"second"),TimeoutError()]))
        await pages.step(client)
        await pages.step(client)
        self.assertIsNone(await pages.choose())
        with patch.object(pages,"time",SimpleNamespace(time=lambda:time.time()+100)):
            self.assertEqual((await pages.choose())[1][4],"second")

    async def test_expired_cursor_is_bounded(self):
        import httpx
        pages.register("a",dict(category="1"),None)
        req = httpx.Request("GET","https://example.invalid/")
        bad = httpx.HTTPStatusError("expired",request=req,response=httpx.Response(410,request=req))
        client = SimpleNamespace(_page=AsyncMock(side_effect=[([card(99)],"x"),bad,([card(99)],"y"),bad]))
        for i in range(4):
            with patch.object(pages,"time",SimpleNamespace(time=lambda:time.time()+100*i)):
                self.assertTrue(await pages.step(client))
        with patch.object(pages,"time",SimpleNamespace(time=lambda:time.time()+600)):
            self.assertIsNone(await pages.choose())

    async def test_recent_unique_speed(self):
        await bulk.reconcile([card(1)],time.time())
        with patch.object(bulk,"time",SimpleNamespace(time=lambda:time.time()+600)):
            stats = await bulk.report()
            self.assertEqual(stats["speed"],6)
            self.assertIn(stats["eta"],(10,11))
        with patch.object(bulk,"time",SimpleNamespace(time=lambda:time.time()+1000)):
            stats = await bulk.report()
            self.assertEqual(stats["speed"],0)
            self.assertIsNone(stats["eta"])

    async def test_fair_gate(self):
        gate = traffic.Pace("items",0,0)
        first = asyncio.Event()
        order = []
        async def send(client,url):
            async with gate.lock:
                order.append(url)
                await first.wait()
        gate._send = send
        tasks = [asyncio.create_task(gate.get(None,i)) for i in range(5)]
        await asyncio.sleep(0)
        token = traffic.checking.set(True)
        try:
            tasks.append(asyncio.create_task(gate.get(None,99)))
        finally:
            traffic.checking.reset(token)
        await asyncio.sleep(0)
        first.set()
        await asyncio.gather(*tasks)
        self.assertEqual(order,[0,99,1,2,3,4])
