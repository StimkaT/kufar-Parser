import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone
from types import SimpleNamespace
from fastapi import HTTPException
import analytics_reset as reset
import market
import favorites


class Reset(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(market,"PATH",root/"data"/"market.db"))
        self.enterContext(patch.object(favorites,"PATH",root/"fav.db"))
        self.enterContext(patch.object(reset,"load_config",return_value={"queries":[{"profile":"mkt_a"}]}))
        self.enterContext(patch.object(reset,"_requests",{}))
        self.enterContext(patch.object(reset,"_active",None))
        self.req=SimpleNamespace(headers={"x-kufar":"2"})
        await market.init()
        for profile in ("mkt_a","mkt_b"):
            await market.capture(profile,dict(ad_id="17",subject="Test",price_byn=50,
                                 image_url=None), datetime.now(timezone.utc))
        await market.exclude("mkt_a","17",True)
        async with market.connect() as db:
            await db.execute("INSERT INTO unread_lots(profile,uid) VALUES('normal','18')")
            await db.commit()

    async def start(self):
        body=await reset.prepare(self.req)
        key=body["operation"]
        stamp,profile=reset._requests[key]
        reset._requests[key]=(stamp-11,profile)
        self.assertEqual(await reset.stage(self.req,body),{"count":1})
        return body

    async def check_data(self,deleted):
        async with market.connect() as db:
            counts=[(await db.execute_fetchall("SELECT count(*) FROM "+name))[0][0]
                    for name in ("favorites","membership","unread_lots","market_reset")]
            self.assertEqual(counts,[0,0,1,2] if deleted else [1,2,3,0])
            self.assertEqual(await db.execute_fetchall("PRAGMA foreign_key_check"),[])

    async def test_cancel(self):
        with self.assertRaises(HTTPException):
            await reset.stage(self.req,await reset.prepare(self.req))
        body=await self.start()
        with self.assertRaises(HTTPException):
            await reset.finish(self.req,dict(body,commit=True))
        self.assertFalse((await reset.finish(self.req,dict(body,commit=False)))["committed"])
        await self.check_data(False)

    async def test_commit(self):
        body=await self.start()
        reset._active["ready_at"]-=4
        self.assertTrue((await reset.finish(self.req,dict(body,commit=True)))["committed"])
        await self.check_data(True)
        with self.assertRaises(HTTPException):
            await reset.stage(self.req,body)

    async def test_filter_reset(self):
        import radar
        self.enterContext(patch.object(radar,"DB",market.PATH.parent/"radar.db"))
        await market.capture("mkt_a",dict(ad_id="19",subject="Unique",price_byn=20,
                             image_url=None), datetime.now(timezone.utc))
        from contextlib import closing
        with closing(radar.database()) as db, db:
            db.executemany("INSERT INTO origins VALUES(?,?)",[("17","mkt_a"),("17","mkt_b"),("19","mkt_a")])
        for commit in (False,True):
            body=await reset.prepare_filter(self.req,{"profile":"mkt_a"})
            key=body["operation"]
            stamp,profile=reset._requests[key]
            reset._requests[key]=(stamp-11,profile)
            self.assertEqual(await reset.stage(self.req,dict(body,profile=profile)),{"count":2})
            reset._active["ready_at"]-=4
            self.assertEqual(await reset.finish(self.req,dict(body,commit=commit)),{"committed":commit})
            async with market.connect() as db:
                rows=await db.execute_fetchall("SELECT profile,ad_id FROM membership JOIN favorites ON fid=id ORDER BY profile,ad_id")
                self.assertEqual(rows,[("mkt_b","17")] if commit else [("mkt_a","17"),("mkt_a","19"),("mkt_b","17")])
                self.assertEqual(await db.execute_fetchall("SELECT count(*) FROM favorites"),[(1 if commit else 2,)])
                self.assertEqual(await db.execute_fetchall("SELECT profile FROM market_reset"),[("mkt_a",)] if commit else [])
                self.assertEqual(await db.execute_fetchall("PRAGMA foreign_key_check"),[])
        snapshot=radar.dashboard()
        self.assertEqual(snapshot["origins"]["17"],["mkt_b"])
        self.assertNotIn("19",snapshot["origins"])
        self.assertEqual(snapshot["resetProfiles"],["mkt_a"])

    async def test_invalid_target(self):
        for profile in ("normal","mkt_unknown","",None):
            with self.assertRaises(HTTPException):
                await reset.prepare_filter(self.req,{"profile":profile})
        body=await reset.prepare_filter(self.req,{"profile":"mkt_a"})
        stamp,profile=reset._requests[body["operation"]]
        reset._requests[body["operation"]]=(stamp-11,profile)
        with self.assertRaises(HTTPException):
            await reset.stage(self.req,body)
        await self.check_data(False)

    async def test_disconnect(self):
        await self.start()
        task=reset._active["task"]
        self.assertFalse(await task)
        await self.check_data(False)
