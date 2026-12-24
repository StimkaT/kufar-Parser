import asyncio
import tempfile
import time
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
import app
import market
import market_archive as archive
import market_retention as store
import lot_tracking
import locations
from fastapi import HTTPException


class Retention(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.profile = "mkt_a"
        self.now = datetime.now(timezone.utc)
        self.old = app.FilterRequest(profile=self.profile,name="Memory").model_dump()
        self.config = dict(queries=[self.old.copy()])
        for module, name, value in [(market,"PATH",self.root/"data"/"market.sqlite3"),
            (locations,"roots",{}),(app,"states",{}),(app,"workers",{}),(market,"_cache",{}),
            (archive,"lock",asyncio.Lock()),(archive,"load_config",lambda:self.config),
            (app,"load_config",lambda:self.config),(app,"save_config",lambda data:None)]:
            self.enterContext(patch.object(module,name,value))
        await market.init()
        self.card = dict(ad_id="17",subject="RAM",description="DDR3",price_byn=50,
                         list_time=self.now.isoformat(), image_url=None)
        await market.capture(self.profile,self.card,self.now)
        await market.capture(self.profile,dict(self.card,ad_id="18",description="DDR4"),self.now)

    async def edit(self,**changes):
        return await app.save_filter(app.FilterRequest(**(self.old|changes)))

    async def test_restart_and_restore(self):
        await store.checkpoint(self.profile,self.old,self.now,self.now)
        await self.edit(name="Renamed",interval_seconds=60)
        await market.init()
        start,last,ids = await store.resume(self.profile,self.config["queries"][0],self.now+timedelta(days=1))
        self.assertEqual((start,last,ids),(self.now,self.now,{"17","18"}))
        await lot_tracking.check(None,1,market.connect,market.active,result=("active",{"body":"DDR3"}))
        report = await self.edit(exclude_words=["ddr3"])
        self.assertEqual(report["refilter"],dict(total=2,removed=1,kept=1,pending=0))
        await market.init()
        self.assertEqual(await market.counts(),{self.profile:1})
        self.assertFalse(await market.capture(self.profile,self.card,self.now))
        self.assertIsNone((await store.resume(self.profile,self.old,self.now))[1])
        binfeed = await market.dashboard(self.profile,7,{})
        self.assertEqual(binfeed["found"],1)
        self.assertEqual(binfeed["market_stats"]["counts"][0],1)
        self.assertEqual(binfeed["ads"][0]["ad_id"],"17")
        expiry=binfeed["ads"][0]["market"]["expires"]
        self.assertAlmostEqual(expiry-time.time(),604800,delta=10)
        await store.restore(self.profile,"17")
        self.assertEqual(await market.counts(),{self.profile:2})
        self.assertEqual(len((await market.history("17"))["events"]),1)

    async def test_expiry_shared_and_files(self):
        await market.capture("mkt_b",self.card,self.now)
        await archive.batch()
        folder=next((self.root/"Archive").glob("*mkt_a*"))
        keep=folder/"17"/"personal.txt"
        keep.write_text("test")
        await self.edit(min_price_byn=100)
        await archive.batch()
        await store.maintain()
        self.assertTrue((folder/"18").exists())
        with patch.object(time,"time",return_value=time.time()+store.WEEK+10):
            with self.assertRaises(HTTPException):
                await store.restore(self.profile,"17")
            await store.maintain()
        self.assertEqual(await market.counts(),{"mkt_b":1})
        self.assertEqual((await market.dashboard(self.profile,7,{}))["found"],0)
        self.assertTrue(keep.exists())
        self.assertFalse((folder/"17"/"Объявление.json").exists())
        self.assertFalse((folder/"18").exists())
        async with market.connect() as db:
            self.assertEqual(await db.execute_fetchall("SELECT ad_id FROM favorites"),[("17",)])
            self.assertFalse(await db.execute_fetchall("PRAGMA foreign_key_check"))

    async def test_missing_data(self):
        report=await self.edit(locations={"7":[]})
        self.assertEqual(report["refilter"]["pending"],2)
        await lot_tracking.check(None,1,market.connect,market.active,
            result=("active",{"ad_parameters":[{"p":"region","v":"5"}]}))
        await store.maintain()
        self.assertEqual((await market.dashboard(self.profile,7,{}))["found"],1)
        self.assertEqual(await market.counts(),{self.profile:1})

    async def test_interrupted_first_scan(self):
        q = dict(self.old,period={"mode":"launch"})
        await store.resume(self.profile,q,self.now)
        await market.init()
        launch,last,ids = await store.resume(self.profile,q,self.now+timedelta(days=2))
        self.assertEqual(launch,self.now)
        self.assertIsNone(last)
        self.assertEqual(ids,{"17","18"})

    async def test_local_rules(self):
        card = dict(self.card,published_ts=self.now.timestamp(),
                    facts=dict(category="123",region_code="7",area_code="4",is_company=False))
        q = dict(self.old,locations={"7":["4"]},category="123",only_private=True,
                 text_words=["ddr3"],min_price_byn=20,max_price_byn=100)
        rule = await store.rule_for(self.old,q)
        self.assertTrue(store.matches(rule,card,{},{}))
        self.assertFalse(store.matches(rule,card,{},{"price":101}))
        self.assertFalse(store.matches(rule,card,{"facts":{"category":"124"}},{}))
        self.assertFalse(store.matches(rule,card,{"facts":{"area_code":"5"}},{}))
        self.assertFalse(store.matches(rule,card,{"facts":{"is_company":True}},{}))
        self.assertFalse(store.matches(rule,card,{"description":"DDR4"},{}))

    async def test_worker_resumes_after_complete_scan(self):
        import main
        seen=[]
        async def scan(client,query,size,boundary,stats,stop,*args):
            seen.append(boundary)
            if len(seen)==2:
                stop.set()
            if False:
                yield None
        first = datetime.now(timezone.utc)
        async def once():
            stop=asyncio.Event()
            state=dict(ads=[],found=0)
            task=asyncio.create_task(main.run(stop,state,self.profile))
            try:
                for _ in range(150):
                    if task.done() or state.get("next_check"):
                        break
                    await asyncio.sleep(.02)
            finally:
                stop.set()
                await task
        with patch.object(main,"scan_ads",scan),patch.object(main,"load_config",lambda:self.config),patch.object(main,"Database",lambda _:__import__("database").Database(str(self.root/"tmp.sqlite3"))):
            await once()
            await market.init()
            await once()
        self.assertEqual(len(seen),2)
        self.assertLess(seen[0],first-timedelta(minutes=110))
        self.assertGreaterEqual(seen[1],first-timedelta(seconds=60))

    async def test_full_period_after_reset(self):
        import main
        from kufar_client import Ad
        q = self.config["queries"][0]
        q.update(period={"mode":"relative","minutes":43200},only_private=True,
                 locations={"7":[],"5":[]})
        await store.checkpoint(self.profile,q,self.now,self.now)
        async with market.connect() as db:
            await db.execute("INSERT INTO market_reset VALUES(?,?)",(self.profile,self.now.timestamp()))
            await db.commit()
        state=dict(ads=[],found=0,reset_at=self.now.isoformat())
        seen=[]
        async def scan(client,query,size,boundary,stats,stop,*args):
            seen.append(boundary)
            for uid,days,company,private in [("21",29,False,True),("22",31,False,True),
                                             ("23",1,True,False),("24",1,False,False)]:
                yield Ad(uid,"Phone","Phone",50,(self.now-timedelta(days=days)).isoformat(),
                         "Минск","Минск","",None,company,region_code="7",private_confirmed=private)
            stop.set()
        with patch.object(main,"scan_ads",scan),patch.object(main,"load_config",lambda:self.config),patch.object(main,"Database",lambda _:__import__("database").Database(str(self.root/"tmp.sqlite3"))):
            await asyncio.wait_for(main.run(asyncio.Event(),state,self.profile),5)
        self.assertLess(seen[0],self.now-timedelta(days=29))
        self.assertEqual([x["ad_id"] for x in state["ads"]],["21"])
        self.assertEqual((await store.resume(self.profile,q,self.now))[2],{"17","18","21"})

    async def test_failed_save(self):
        def fail():
            raise OSError()
        with self.assertRaises(OSError):
            await store.apply(self.profile,self.old,dict(self.old,max_price_byn=20),fail)
        self.assertEqual(await market.counts(),{self.profile:2})
