import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import favorites
import lot_tracking as t


class WatchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test.db"
        self.enterContext(patch.object(favorites, "PATH", path))
        self.photo = self.enterContext(patch.object(favorites, "download", AsyncMock(return_value=(b"jpeg","image/jpeg"))))
        await t.init()
        self.version = (await favorites.save(dict(ad_id="42", price_byn=100, subject="Лот"), "Источник"))["version"]
        self.fid, = await t.due(0)

    async def test_schedule_history_and_removal(self):
        item = dict(subject="Лот", price_byn="7500", body="A", images=[dict(path="one.jpg")])
        with patch.object(t, "fetch", AsyncMock(return_value=("active",item))):
            await t.check(None, self.fid)
            h = await t.history("42")
            stamp = h["summary"]["checked"]
            self.assertEqual(h["summary"]["delta"], -25)
            self.assertEqual(h["events"][0][2],75)
            self.assertEqual(await t.due(stamp+1799),[])
            self.assertEqual(await t.due(stamp+1800),[self.fid])
            await t.init()
            item.update(price_byn=12000,body="B")
            await t.check(None,self.fid)
            h = await t.history("42")
            self.assertEqual(h["summary"]["delta"],45)
            self.assertEqual([e[3] for e in h["events"]],["A","B"])
            self.assertEqual(len(h["photos"]),1)
            self.assertEqual(self.photo.await_count,2)
            self.assertEqual(len((await t.summaries())["events"]),2)
            await favorites.remove("42",self.version)
            self.assertFalse(await t.due(stamp+5000))
            await t.check(None,self.fid)
            self.assertEqual(await t.summaries(),dict(items={},events=[]))
            async with favorites.connect() as db:
                for table in ("gallery","observations","watches"):
                    self.assertFalse(await db.execute_fetchall("SELECT 1 FROM "+table))

    async def test_statuses(self):
        s = {}
        t.observe(s,"active",{},100)
        t.observe(s,"error",{},150)
        self.assertEqual(s["known"],"active")
        t.observe(s,"missing",{},200)
        self.assertFalse(s.get("sale"))
        t.observe(s,"missing",{},300)
        self.assertEqual(s["known"],"absent")
        self.assertEqual(s["sale"],[100,200])
        self.assertIn("Снова",t.observe(s,"active",{},400)[1])
        self.assertIsNone(s["sale"])
        t.observe(s,"removed",{},450)
        self.assertIsNone(s["sale"])
        t.observe(s,"sold",{},500)
        self.assertEqual(s["sale"],[400,450])
        self.assertEqual(t.classify({"is_sold":True}),"sold")
        self.assertEqual(t.classify({"is_active":False}),"removed")
        self.assertEqual(t.classify({}),"error")

    async def test_kufar_errors(self):
        for code in (403,429,503,404,410):
            async with httpx.AsyncClient(transport=httpx.MockTransport(
                    lambda r: httpx.Response(code))) as client:
                status,_ = await t.fetch(client,"42")
                self.assertEqual(status,"missing" if code in (404,410) else "error")
