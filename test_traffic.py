import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch,AsyncMock
import httpx
import locations
import lot_queue
import lot_tracking
import traffic


class TrafficTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(locations,"BASE",base))
        self.enterContext(patch.object(locations,"roots",{}))
        self.enterContext(patch.object(traffic,"gates",{}))
        self.enterContext(patch.object(traffic,"queue",{}))
        await traffic.start()

    async def test_move_statistics_and_restart(self):
        import storage
        import storage_api
        base = locations.BASE
        self.enterContext(patch.object(locations, "MANIFEST",base/"data/storage_paths.json"))
        row = '2026-12-18 12:00:00,123 INFO HTTP Request: GET https://www.kufar.by/item/17 "HTTP/1.1 429 Too Many Requests"'
        locations.log().write_text(row+chr(10),encoding="utf8")
        before = traffic.report()
        gate = traffic.gates["items"]
        gate.feedback(429,"120",traffic.time.time())
        gate.persist()
        old = storage.roots(base/"archive")
        new = old | {"traffic":base/"Статистика"}
        args = (old,new,[],base/"data/kufar.sqlite3",{})
        source = old["traffic"]/"traffic.sqlite3"
        with patch.object(storage,"persist",side_effect=OSError("test")):
            with self.assertRaises(OSError):
                storage_api.transfer(*args)
        self.assertTrue(source.exists())
        self.assertEqual(traffic.report()["bins"],before["bins"])
        storage_api.transfer(*args)
        locations.roots = locations.read()
        await traffic.start()
        self.assertEqual(traffic.report()["bins"],before["bins"])
        self.assertEqual(traffic.gates["items"].delay,gate.delay)
        self.assertEqual(traffic.gates["items"].resume,gate.resume)
        self.assertFalse(source.exists())
        self.assertTrue((new["traffic"]/source.name).is_file())
        with locations.log().open("a") as out:
            print(row.replace("429 Too Many Requests","200 OK"),file=out)
        self.assertEqual(traffic.report()["total"],2)
        self.assertEqual(locations.roots,{"traffic":new["traffic"]})

    def test_log_cursor_and_dates(self):
        row = '2026-12-18 12:00:00,123 INFO HTTP Request: GET https://www.kufar.by/item/17 "HTTP/1.1 200 OK"'
        locations.log().write_text(row+chr(10),encoding="utf8")
        self.assertEqual(traffic.report()["total"],1)
        self.assertEqual(traffic.report()["total"],1)
        with locations.log().open("a") as out:
            print(row.replace("200 OK","429 Too Many Requests"),file=out)
            print(row.replace("kufar.by","example.org"),file=out)
        d=traffic.report()
        self.assertEqual(d["total"],2)
        self.assertEqual(d["bins"][0],[2,1,1])

    async def test_limit_no_price_record_and_persistence(self):
        schedule=lot_queue.Schedule()
        def limited(req):
            return httpx.Response(429,headers={"Retry-After":"120"})
        with patch.object(lot_tracking,"check",AsyncMock()) as save:
            async with httpx.AsyncClient(transport=httpx.MockTransport(limited)) as client:
                await schedule.process(client,"17",[(True,1,None),(False,2,None)])
            save.assert_not_awaited()
        self.assertIn("17",schedule.retry)
        gate=traffic.gates["items"]
        self.assertGreater(gate.delay,5)
        self.assertGreater(gate.resume,traffic.time.time()+110)
        await traffic.start()
        self.assertEqual(traffic.gates["items"].resume,gate.resume)
        for i in range(40):
            gate.feedback(200,None,gate.resume+i*10)
        self.assertLess(gate.delay,8)
        self.assertEqual(traffic.retry_seconds("Thu, 01 Jan 1970 00:01:00 GMT",5),55)

    async def test_shared_response(self):
        with patch.object(lot_tracking,"fetch",AsyncMock(return_value=("active",{"subject":"A"}))) as fetch, patch.object(lot_tracking,"check",AsyncMock()) as save:
            await lot_queue.Schedule().process(None,"17",[(True,1,None),(False,42,None)])
            fetch.assert_awaited_once()
            self.assertEqual(save.await_count,2)

    async def test_concurrent_duplicate(self):
        client=AsyncMock()
        client.get.return_value=httpx.Response(200)
        await asyncio.gather(*(traffic.get("items",client,"url") for i in range(5)))
        client.get.assert_awaited_once()

    def test_card_floor_and_backoff(self):
        gate = traffic.gates["items"]
        for n in range(800):
            gate.feedback(200,None,n)
        self.assertEqual(gate.delay,1)
        gate.feedback(429,"120",900)
        self.assertGreater(gate.delay,1)
        self.assertGreaterEqual(gate.resume,1020)

    def test_sweep_confirmation(self):
        lots = lot_queue.Inventory()
        lots["item"] = [(True,1,1000)]
        lots.pending.add("item")
        schedule = lot_queue.Schedule()
        self.assertIsNone(schedule.choose(lots,1300,1))
        lots.confirm.add("item")
        self.assertIsNone(schedule.choose(lots,1299,1))
        self.assertEqual(schedule.choose(lots,1300,1),"item")
        schedule.retry["item"] = 1500
        self.assertIsNone(schedule.choose(lots,1400,1))

    def test_sweep_fairness(self):
        lots = lot_queue.Inventory()
        lots.update(other=[(True,2,None)],item=[(True,1,None)],old=[(True,3,0)])
        lots.pending.add("item")
        schedule = lot_queue.Schedule()
        self.assertEqual([schedule.choose(lots,9000+i,1) for i in range(5)],
                         ["item"]*4+["old"])

    def test_even_spacing(self):
        s=lot_queue.Schedule()
        rows={str(n):[(True,n,0)] for n in range(300)}
        self.assertIsNotNone(s.choose(rows,2000,5))
        self.assertIsNone(s.choose(rows,2005,5))
        self.assertIsNotNone(s.choose(rows,2006,5))
        self.assertEqual(traffic.queue["cycle"],1800)
        s.choose(rows,2012,8)
        self.assertEqual(traffic.queue["cycle"],2400)

    def test_growth_and_retry(self):
        s=lot_queue.Schedule()
        rows={"one":[(True,1,0)]}
        self.assertEqual(s.choose(rows,2000,5),"one")
        self.assertIsNone(s.choose(rows,2010,5))
        rows.update({str(n):[(True,n,0)] for n in range(600)})
        self.assertIsNotNone(s.choose(rows,2010,5))
        self.assertEqual(traffic.queue["interval"],5)
        s.retry["one"]=2015
        self.assertEqual(s.choose({"one":rows["one"]},2016,5),"one")

    def test_new_and_old(self):
        s=lot_queue.Schedule()
        rows={"old":[(True,1,0)],"new":[(False,1,None)]}
        self.assertEqual([s.choose(rows,2000+n*5,5) for n in range(3)],["new","new","old"])
