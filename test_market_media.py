import io
import sqlite3
from contextlib import closing
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from PIL import Image
import market
import market_archive
import market_media
import lot_tracking
import favorites
from datetime import datetime, timezone


class Media(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(market,"PATH",self.root/"data"/"market.sqlite3"))
        self.enterContext(patch.object(favorites,"PATH",self.root/"fav.sqlite3"))
        await market.init()
        await market.capture("mkt_a",dict(ad_id="17",subject="Test",price_byn=50,
                             image_url=None), datetime.now(timezone.utc))
        self.opts = market_archive.Options(path=str(self.root/"Archive"))
        out = io.BytesIO()
        Image.new("RGB",(1200,800),"red").save(out,"PNG")
        self.raw = out.getvalue()

    async def test_originals_survive_expiry(self):
        folder = Path(self.opts.path)/"one"/"17"/"Фото"
        folder.mkdir(parents=True)
        with closing(sqlite3.connect(market.PATH)) as db:
            db.execute("INSERT INTO archive_dirs VALUES('mkt_a','one')")
            for i in [1,2]:
                db.execute("INSERT INTO gallery(fid,url,photo,mime) VALUES(1,?,?,'image/png')",(str(i),self.raw))
                (folder/f"{i:02}.png").write_bytes(self.raw)
            (folder/"other.png").write_bytes(b"keep")
            db.commit()
            now=time.time()
            market_media.maintain(market.PATH,self.opts,10**9,now)
            photos=db.execute("SELECT photo FROM gallery").fetchall()
            self.assertEqual(len(photos),2)
            with Image.open(io.BytesIO(photos[0][0])) as im:
                self.assertEqual(im.size,(1200,800))
            self.assertEqual(len(list(folder.iterdir())),3)
            market_media.maintain(market.PATH,self.opts,10**9,now+31*86400)
            self.assertEqual(db.execute("SELECT count(photo) FROM gallery").fetchone()[0],2)
            self.assertEqual(db.execute("SELECT count(*) FROM membership").fetchone()[0],1)
            self.assertFalse(favorites.PATH.exists())

    async def test_all_originals_despite_old_quota(self):
        item=dict(body="ok",price_byn="5000",images=[dict(path="1.jpg"),dict(path="2.jpg")])
        with patch.object(favorites,"download",return_value=(self.raw,"image/png")) as get:
            async def check():
                await lot_tracking.check(None,1,market.connect,market.active,result=("active",item))
            await check()
            self.assertEqual(get.await_count,2)
            market_media.maintain(market.PATH,self.opts,1,time.time())
            await check()
            self.assertEqual(get.await_count,2)
            with closing(sqlite3.connect(market.PATH)) as db:
                self.assertEqual(db.execute("SELECT count(photo) FROM gallery").fetchone()[0],2)
                self.assertGreater(db.execute("SELECT count(*) FROM observations").fetchone()[0],0)
