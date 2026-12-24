import asyncio
import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch, AsyncMock

from fastapi import HTTPException
import app
import favorites
import lot_tracking
import market
import market_archive as archive


class ArchiveTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(market,"PATH",self.root/"data"/"test.db"))
        self.enterContext(patch.object(favorites,"PATH",self.root/"fav.db"))
        self.enterContext(patch.object(app,"states",{}))
        self.enterContext(patch.object(app,"workers",{}))
        self.enterContext(patch.object(market,"_cache",{}))
        self.enterContext(patch.object(archive,"load_config",return_value={
            "queries":[dict(profile="mkt_a",name="Пример /:*?")] }))
        self.enterContext(patch.object(archive,"lock",asyncio.Lock()))
        self.start=datetime.now(timezone.utc)-timedelta(days=2)
        self.card=dict(ad_id="17",subject="Пример",description="Первый текст",price_byn=300,
                       list_time=self.start.isoformat(), image_url=None)
        await market.init()
        await market.capture("mkt_a",self.card,self.start)

    async def test_exclusion(self):
        await market.exclude("mkt_a","17",True)
        await market.init()
        await market.capture("mkt_a",self.card,self.start)
        self.assertFalse(await market.due(time.time()))
        report=await market.dashboard("mkt_a",6,{})
        self.assertEqual(report["market_stats"]["counts"],[0,0,0,0,0,0,1])
        self.assertTrue(report["ads"][0]["market"]["excluded"])
        await market.capture("mkt_b",self.card,self.start)
        self.assertTrue(await market.due(time.time()))
        self.assertEqual(await market.counts(),{"mkt_b":1})
        await market.exclude("mkt_a","17",False)
        self.assertEqual(await market.counts(),{"mkt_b":1,"mkt_a":1})

    async def test_clear(self):
        await market.capture("mkt_a",dict(self.card,ad_id="18"),self.start)
        await market.exclude("mkt_a","18",True)
        await market.capture("mkt_b",self.card,self.start)
        with self.assertRaises(HTTPException):
            await market.clear("mkt_a",2)
        app.ensure_profile("mkt_a")
        app.states["mkt_a"].update(ads=[self.card],running=True)
        await app.clear_market("mkt_a",1)
        self.assertTrue(app.states["mkt_a"]["running"])
        self.assertEqual(app.states["mkt_a"]["ads"],[])
        self.assertEqual(await market.counts(),{"mkt_b":1})
        self.assertEqual((await market.dashboard("mkt_a",6,{}))["found"],1)
        self.assertFalse(await market.capture("mkt_a",dict(self.card,ad_id="19"),self.start))
        self.assertTrue(await market.capture("mkt_a",dict(self.card,ad_id="20"),datetime.now(timezone.utc)))
        self.assertEqual(await market.counts(),{"mkt_b":1,"mkt_a":1})

    async def test_specs_survive_partial_and_removed(self):
        item = {"ad_parameters":[dict(pl="Мощность",vl="",v=120),dict(pl="Пробег",v=0),
                                 dict(pl="Опции",vl=["ABS","ESP"]),dict(p="color",vl="Синий")]}
        for status,data in [("active",item),("active",{"ad_parameters":[dict(pl="Опции",vl="")]}),
                            ("removed",{})]:
            with patch.object(lot_tracking,"fetch",AsyncMock(return_value=(status,data))):
                await lot_tracking.check(None,1,market.connect,market.active)
        expected = {"Мощность":"120","Пробег":"0","Опции":"ABS, ESP","color":"Синий"}
        self.assertEqual(dict((await market.history("17"))["details"]["params"]),expected)
        dashboard = await market.dashboard("mkt_a",0,{})
        self.assertEqual(dict(dashboard["ads"][0]["market"]["params"]),expected)
        await archive.batch()
        folder=next((self.root/"Archive").glob("*/17"))
        self.assertEqual(dict(json.loads((folder/"Характеристики.json").read_text("utf8"))),expected)
        self.assertIn("Мощность: 120",(folder/"Характеристики.txt").read_text("utf-8-sig"))

    async def test_open_lot(self):
        from fastapi import Request
        request=Request({"type":"http","headers":[(b"x-kufar-archive",b"1")]})
        with patch.object(archive.os,"startfile",create=True) as start:
            with self.assertRaises(HTTPException):
                await archive.open_lot("mkt_b","17",request)
            start.assert_not_called()
            await archive.open_lot("mkt_a","17",request)
            start.assert_called_once_with(str(next((self.root/"Archive").glob("*/17"))))
            new=self.root/"Другой архив"
            with patch.dict(__import__("locations").roots,archive=new):
                await archive.open_lot("mkt_a","17",request)
                start.assert_called_with(str(next(new.glob("*/17"))))
        with self.assertRaises(ValueError):
            archive.lot_path(archive.Options(path=str(self.root)),"..","17")

    async def test_archive(self):
        item=dict(body="Обновлено",price_byn="25000",images=[dict(path="photo.jpg")],
                  ad_parameters=[dict(pl="Цвет",vl="Синий")])
        with patch.object(favorites,"download",AsyncMock(return_value=(b"photo","image/jpeg"))), \
             patch.object(lot_tracking,"fetch",AsyncMock(return_value=("active",item))):
            await lot_tracking.check(None,1,market.connect,market.active)
        self.assertTrue(await archive.batch())
        target=next((self.root/"Archive").glob("*/17"))
        self.assertEqual((target/"Фото"/"01.jpg").read_bytes(),b"photo")
        self.assertEqual((target/"Описание.txt").read_text(encoding="utf-8"),"Обновлено")
        self.assertIn("250",(target/"История цен.csv").read_text(encoding="utf-8-sig"))
        self.assertIn("Синий",(target/"Характеристики.json").read_text(encoding="utf-8"))
        self.assertGreater((await archive.info())["used"],0)
        await market.clear("mkt_a",1)
        opts=archive.Options(path=str(self.root/"Архив 2"),photos=False,history=False)
        await archive.save(opts,True)
        await market.init()
        self.assertEqual((await archive.info())["options"],opts)
        await archive.batch()
        copy=next((self.root/"Архив 2").glob("*/17"))
        self.assertTrue((copy/"Описание.txt").exists())
        self.assertFalse((copy/"Фото").exists())
        self.assertFalse((copy/"История цен.csv").exists())
        self.assertTrue((target/"Фото"/"01.jpg").exists())
        self.assertEqual((await archive.info())["pending"],0)

    async def test_unavailable(self):
        with self.assertRaises(HTTPException):
            await archive.save(archive.Options(path="relative"))
        with patch.object(archive,"save_files",side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                await archive.batch()
        self.assertEqual((await archive.info())["pending"],1)
        self.assertEqual((await market.history("17"))["card"]["description"],"Первый текст")
        await archive.batch()
        self.assertFalse(await archive.batch())
