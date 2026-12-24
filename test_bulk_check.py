import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import bulk_check as bulk
import lot_tracking
import lot_queue
import market
import traffic


class BulkTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "bulk.sqlite3"
        self.enterContext(patch.object(market,"PATH",path))
        self.enterContext(patch.object(bulk,"enabled",False))
        await market.init()
        async with market.connect() as db:
            for uid in (1,2,3):
                await db.execute("INSERT INTO favorites(id,ad_id,version,snapshot) VALUES(?,?,?,?)",
                                 (uid,str(uid),"1",json.dumps(dict(subject="Test",price_byn=100))))
                await db.execute("INSERT INTO membership VALUES(?,?,?)",("a",uid,int(uid==3)))
            await db.commit()
        await bulk.start()

    async def test_merge_and_resume(self):
        ad = SimpleNamespace(ad_id="1",price_byn=80)
        t = time.time()
        await bulk.reconcile([ad,ad,SimpleNamespace(ad_id="3",price_byn=25)],t)
        await bulk.reconcile([ad],t+.1)
        await bulk.start()
        self.assertEqual((await bulk.report())["done"],1)
        async with market.connect() as db:
            self.assertEqual(await db.execute_fetchall("SELECT fid,price FROM observations"),[(1,80)])
        await lot_tracking.check(None,2,market.connect,result=("missing",{}))
        self.assertEqual((await bulk.report())["done"],1)
        await lot_tracking.check(None,2,market.connect,result=("error",{}))
        self.assertEqual((await bulk.report())["errors"],1)
        await lot_tracking.check(None,2,market.connect,result=("active",dict(price_byn=5100)))
        self.assertEqual((await bulk.report())["done"],2)
        await bulk.advance()
        self.assertEqual((await bulk.report())["done"],0)

    async def test_new_price(self):
        for price in (100,70,0):
            await bulk.reconcile([SimpleNamespace(ad_id="1",price_byn=price)],time.time())
        async with market.connect() as db:
            self.assertEqual(await db.execute_fetchall("SELECT price FROM observations ORDER BY id"),[(100,),(70,)])
        self.assertEqual((await bulk.report())["bulk"],1)

    async def test_no_rewrite_or_lock_for_repeat(self):
        ad=SimpleNamespace(ad_id="1",price_byn=100)
        t=time.time()
        await bulk.reconcile([ad],t)
        async with market.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            await __import__('asyncio').wait_for(bulk.reconcile([ad],t+3600),2)
            self.assertEqual(await db.execute_fetchall("SELECT checked FROM watches"),[(t,)])
        await bulk.reconcile([SimpleNamespace(ad_id="1",price_byn=50)],t+3601)
        self.assertEqual((await bulk.report())["done"],1)
        async with market.connect() as db:
            self.assertEqual(await db.execute_fetchall("SELECT price FROM observations ORDER BY id"),[(100,),(50,)])

    async def test_background_gallery_survives_restart(self):
        item=dict(subject="test",price_byn=7500,images=[dict(path="p.jpg")])
        with patch.object(bulk.favorites,"download",side_effect=AssertionError):
            await lot_tracking.check(None,1,market.connect,result=("active",item),defer_media=True)
            self.assertEqual((await bulk.report())["direct"],1)
            await bulk.start()
            with patch.object(bulk,"archived_photo",return_value=(b"original","image/jpeg")):
                self.assertEqual(await bulk.gallery_batch({}),1)
                self.assertEqual(await bulk.gallery_batch({}),0)
            async with market.connect() as db:
                self.assertEqual(await db.execute_fetchall("SELECT photo FROM gallery"),[(b"original",)])

    def test_targeted_turns(self):
        lots=lot_queue.Inventory()
        lots.coverage={"a":.98,"b":.02}
        lots.categories={1:"a",2:"b",3:"b"}
        for n in (1,2,3):
            lots[str(n)]=[(True,n,None)]
        lots.pending={"1","2"}
        lots.completed={"3"}
        self.assertEqual(lot_queue.Schedule().choose(lots,9000,2),"2")
        lots.completed.update(lots.pending)
        lots.pending.clear()
        self.assertIsNone(lot_queue.Schedule().choose(lots,9000,2))

    def test_priority(self):
        lots = lot_queue.Inventory()
        lots.periods["fav"]=60
        lots["fav"]=[(False,1,1)]
        lots["fresh"]=[(True,2,None)]
        schedule = lot_queue.Schedule()
        self.assertEqual(sum(schedule.choose(lots,9000+i*10,5)=="fav" for i in range(100)),10)
