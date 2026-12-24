import asyncio
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch, AsyncMock

import app
import favorites
import lot_tracking
import main
import market
from test_resale import sample


class MarketTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp)
        self.enterContext(patch.object(market, "PATH", self.root / "a.db"))
        self.enterContext(patch.object(favorites, "PATH", self.root / "f.db"))
        self.enterContext(patch.object(app, "states", {}))
        self.enterContext(patch.object(app, "workers", {}))
        self.enterContext(patch.object(market, "_cache", {}))
        self.card = dict(ad_id="17", subject="Дрель", description="старая",
                         list_time="2026-01-01T00:00:00Z", price_byn=100, image_url=None)
        self.start = main.parse_timestamp(self.card["list_time"])
        await market.init()

    async def tick(self, status, **item):
        with patch.object(lot_tracking,"fetch",AsyncMock(return_value=(status,item))):
            await lot_tracking.check(None,1,market.connect)

    async def test_schedule_after_restart(self):
        await market.capture("mkt_a",self.card,self.start)
        self.assertEqual(await market.due(time.time()),[(1,)])
        await self.tick("active",price_byn="10000")
        checked=(await market.history("17"))["summary"]["checked"]
        await app.stop("mkt_a")
        await market.init()
        self.assertEqual(await market.due(checked+1799),[])
        self.assertEqual(await market.due(checked+1800),[(1,)])
        self.assertEqual(await market.due(checked+7200),[(1,)])

    async def test_history(self):
        await market.capture("mkt_a",self.card,self.start)
        await market.capture("mkt_a",self.card,self.start)
        await market.capture("mkt_b",self.card,self.start)
        self.assertEqual(await market.counts(), {"mkt_a":1,"mkt_b":1})
        self.assertEqual((await favorites.read(False))[0],{})
        with patch.object(favorites,"download", AsyncMock(return_value=(b"photo","image/png"))):
            await self.tick("active",price_byn="7500",body="новая",images=[dict(path="1.jpg")],
                            ad_parameters=[dict(pl="Цвет",vl="Синий")])
        await self.tick("sold")
        market._cache.clear()
        await market.init()
        rec=await market.history("17")
        self.assertEqual(rec["photos"],["/api/market/photos/1"])
        self.assertEqual((await market.photo(1)).body,b"photo")
        self.assertEqual(rec["details"]["description"],"новая")
        self.assertEqual(rec["details"]["params"],[["Цвет","Синий"]])
        self.assertEqual(len(rec["events"]),2)
        stats=(await market.dashboard("mkt_b",0,{}))["market_stats"]
        self.assertEqual((stats["sold"],stats["percent"],stats["last"],stats["drop"]),(1,100,75,25))
        result=await app.add_favorite("17",app.FavoriteSource(source="test"))
        await favorites.remove("17",result["version"])
        await market.remove("mkt_a")
        self.assertEqual(len((await market.history("17"))["events"]),2)
        await market.remove("mkt_b")
        self.assertEqual(await market.counts(),{})

    async def test_boundaries(self):
        ads=[]
        for seconds,expected in [(86399,1),(86400,2),(604799,2),(604800,3),(2591999,3),(2592000,5)]:
            m=market.measure(dict(self.card,published_ts=10),dict(known="sold",disappeared=10+seconds))
            self.assertEqual(m["bucket"],expected)
            ads.append(dict(market=m))
        self.assertEqual(market.aggregate(ads)[1]["counts"],[6,1,2,2,0,1])

    async def test_sale_period(self):
        day = 86400
        durations = [None, -1, 0, day-1, day, 3*day-1, 3*day, 7*day-1,
                     7*day, 30*day-1, 30*day, 80*day]
        cards = [dict(ad_id=str(i), market=dict(duration=d)) for i,d in enumerate(durations)]
        feed = dict(ads=cards, found=len(cards), market_stats=dict(withdrawn=len(cards)), reset_at='base')
        async def page(period, tab=9, **kw):
            layout = app.FeedGroups(groups=[], market_tab=tab, sale_period=period)
            return await app.grouped_status(layout, profile='mkt_a', **kw)
        with patch.object(market, 'dashboard', AsyncMock(return_value=feed)):
            self.assertEqual((await page(0))['ads'], cards)
            self.assertEqual((await page(1, tab=0))['ads'], cards)
            for i in range(1, 6):
                result = await page(i)
                self.assertEqual(result['ads'], cards[2*i:2*i+2])
                self.assertEqual(result['found'], 2)
                self.assertEqual(result['market_stats']['withdrawn_found'], 2)
                self.assertEqual(result['market_stats']['withdrawn'], len(cards))
            self.assertNotIn('withdrawn_found', feed['market_stats'])
            cards.extend(dict(ad_id=str(i), market=dict(duration=day)) for i in range(100,145))
            first = await page(2)
            self.assertEqual((first['found'],len(first['ads'])), (47,40))
            more = dict(offset=40, known=47, generation=first['generation'])
            self.assertEqual((await page(2, **more))['ads'], cards[-7:])
            self.assertEqual((await page(3, **more))['ads'], cards[6:8])
            with patch.object(app.radar, 'review_ids', return_value={'4','6'}):
                self.assertEqual((await page(2, review='rated'))['ads'], cards[4:5])

    async def test_withdrawn_view(self):
        await market.capture("mkt_a",self.card,self.start)
        for status,live,gone in [(None,0,0),("active",1,0),("missing",0,0),("missing",0,1),
                                 ("active",1,0),("sold",0,1),("removed",0,1),("expired",0,1)]:
            if status:
                await self.tick(status)
            page=await market.dashboard("mkt_a",9,{})
            self.assertEqual(page["found"],gone)
            self.assertEqual(page["market_stats"]["verified"],live+gone)
            _,counts=await market.counts(purchase=True,include_live=True)
            self.assertEqual(counts.get("mkt_a",0),live)


    async def test_status_changes(self):
        await market.capture("mkt_a",self.card,self.start)
        for status,tab,possible in [("error",4,0),("missing",4,0),("missing",5,1),
                                    ("removed",4,0),("expired",5,0),("active",4,0)]:
            await self.tick(status)
            s=await app.grouped_status(app.FeedGroups(groups=[],market_ids=["mkt_a"],market_tab=tab),
                                       profile="mkt_a")
            self.assertEqual((s["found"],s["market_stats"]["possible"],s["market_stats"]["sold"]),(1,possible,0))
        self.assertIn("Снова в продаже",(await market.history("17"))["events"][-1][-1])

    async def test_worker(self):
        stop=asyncio.Event()
        async def pages(*args):
            yield [sample(),sample(),sample(ad_id=43, subject="Другой товар")]
            stop.set()
        q=app.FilterRequest(name="Пример",profile="mkt_a",text_words=["лазерный"]).model_dump()
        with patch.object(main,"load_config",return_value=dict(queries=[q])), \
             patch.object(main.KufarClient,"pages",pages), \
             patch.object(main,"Database",return_value=main.Database(str(self.root/"test.db"))):
            spoken=[]
            await main.run(stop,dict(ads=[],found=0),q["profile"],on_lots=lambda *args:spoken.append(args))
        self.assertEqual([(event[0],event[2],len(event[3])) for event in spoken],[("mkt_a",1,1)])
        self.assertEqual(await market.counts(),{"mkt_a":1})
        await self.tick("active",price_byn="50000")
        self.assertEqual((await market.dashboard("mkt_a",0,{}))["found"],1)
