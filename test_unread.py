import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import app
import favorites
import market
import unread


class UnreadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(market, "PATH", root/"data"/"stats.db"))
        self.enterContext(patch.object(favorites, "PATH", root/"fav.db"))
        self.enterContext(patch.object(app, "states", {}))
        self.enterContext(patch.object(app, "workers", {}))
        self.enterContext(patch.object(market, "_cache", {}))
        await market.init()
        self.now = datetime.now(timezone.utc)
        self.card = dict(ad_id="101",subject="Лот",price_byn=100,list_time=self.now.isoformat())
        self.layout = app.FeedGroups(groups=[["a","b"]], badges=True, market_ids=["mkt_a","mkt_b"])
        for profile in ("a","b"):
            app.ensure_profile(profile)
            app.states[profile].update(ads=[self.card],found=1)
            await unread.record(profile,[self.card])

    async def status(self, key="test"):
        return (await app.grouped_status(self.layout,profile=key))["unread"]

    async def test_open(self):
        data = await self.status()
        self.assertEqual(data["folders"],[1])
        self.assertEqual(data["filters"],{"a":1,"b":1})
        self.assertEqual(data["ack"],[])
        data = await self.status("a")
        await unread.viewed(unread.Viewed(ids=data["ack"]))
        await unread.record("a",[dict(self.card,price_byn=30)])
        self.assertEqual((await self.status())["filters"],{"b":1})
        self.layout.selected=0
        data=await self.status()
        await unread.viewed(unread.Viewed(ids=data["ack"]))
        self.assertEqual((await self.status())["folders"],[0])

    async def test_snapshot_and_restart(self):
        self.layout.selected=0
        data=await self.status()
        newer=dict(self.card,ad_id="102")
        await unread.record("b",[newer])
        await unread.viewed(unread.Viewed(ids=data["ack"]))
        await market.init()
        self.assertEqual(dict(await unread.restore()),{"b":[newer]})
        await app.clear_ads("b")
        self.assertFalse(await unread.snapshot())
        await unread.record("a",[self.card])
        self.assertFalse(await unread.snapshot())

    async def test_analytics(self):
        for key in self.layout.market_ids:
            await market.capture(key,self.card,self.now)
            await market.capture(key,dict(self.card,price_byn=20),self.now)
        data=await self.status()
        self.assertEqual(data["market"],1)
        self.layout.market_tab=1
        self.assertEqual((await self.status("mkt_a"))["ack"],[])
        self.layout.market_tab=0
        self.assertEqual(len((await self.status("mkt_a"))["ack"]),1)
        await market.exclude("mkt_a","101",True)
        await market.exclude("mkt_a","101",False)
        self.assertNotIn("mkt_a",(await self.status())["filters"])
        await market.clear("mkt_b",1)
        self.assertEqual((await self.status())["market"],0)

    async def test_old_analytics_not_backfilled(self):
        async with market.connect() as db:
            await db.execute("DROP TRIGGER unread_new")
            await db.commit()
        await market.capture("mkt_a",self.card,self.now)
        await market.init()
        await market.capture("mkt_a",self.card,self.now)
        self.assertEqual((await self.status())["market"],0)
