import asyncio
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from collections import deque

import imageio_ffmpeg
from fastapi.testclient import TestClient
import app
import locations
import favorites
import market
import lot_tracking
import lot_queue
import storage


class NotesTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module, name, value in [
            (locations,"BASE",self.root),(locations,"roots",{}),
            (locations,"MANIFEST",self.root/"data/storage_paths.json"),
            (favorites,"PATH",self.root/"data/favorites.sqlite3"),
            (favorites,"blocked",frozenset()),(favorites,"revision",0),
            (market,"PATH",self.root/"data/market.sqlite3"),(market,"_cache",{}),
            (app,"states",{}),(app,"speech_events",deque())]:
            self.enterContext(patch.object(module,name,value))
        self.client = TestClient(app.app)
        self.card = dict(ad_id="17",subject="Lot",price_byn=300,
                         list_time="2026-12-19T13:00:00+03:00",image_url=None)
        for key in ["a","b"]:
            app.ensure_profile(key)
            app.states[key].update(ads=[self.card],found=1)

    def rate(self, negative):
        r = self.client.put("/api/favorites/17",json=dict(negative=negative))
        self.assertEqual(r.status_code,200)

    def test_exclude(self):
        asyncio.run(market.init())
        asyncio.run(lot_tracking.init())
        asyncio.run(market.capture("mkt_a",self.card,app.parse_timestamp(self.card["list_time"])))
        self.assertEqual(asyncio.run(market.counts()),{"mkt_a":1})
        asyncio.run(market.dashboard("mkt_a",0,{}))
        app.record_new_ads("a","A",2,["17","18"])
        self.rate(True)
        favorites.set_blocked([])
        asyncio.run(favorites.read(False))
        self.assertEqual(self.client.get("/api/status?profile=b").json()["found"],0)
        feed=self.client.post("/api/status?profile=a&speech_after=0",
            json=dict(groups=[["a","b"]],selected=0,badges=True)).json()
        self.assertEqual(feed["folder_counts"],[0])
        self.assertEqual(feed["counts"]["a"],0)
        self.assertEqual(feed["speech"][0]["count"],1)
        self.assertEqual(feed["unread"]["market"],0)
        self.assertFalse(asyncio.run(market.counts()))
        self.assertFalse(asyncio.run(market.dashboard("mkt_a",0,{}))["ads"])
        self.assertFalse(asyncio.run(lot_queue.inventory()))
        self.assertTrue(self.client.delete("/api/favorites/17/negative").is_success)
        self.assertEqual(self.client.get("/api/status?profile=b").json()["found"],1)
        self.assertFalse(asyncio.run(favorites.read(False))[0])

    def test_notes(self):
        url = "/api/notes/17"
        headers = {"X-Kufar-Note":"1"}
        self.assertEqual(self.client.get(url).status_code,403)
        self.rate(False)
        def generate(args):
            return subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(),"-loglevel","error",
                "-f","lavfi","-i",*args,"pipe:1"])
        voice=generate(["sine=duration=0.4","-f","webm"])
        img=generate(["color=blue:s=16x16","-frames:v","1","-c:v","png","-f","image2pipe"])
        files=[("photo",("pic.png",img))]*2+[("voice",("voice.webm",voice))]
        r=self.client.post(url,headers=headers,data={"body":"Пример"},files=files)
        self.assertEqual(r.status_code,200,r.text)
        self.rate(True)
        self.assertEqual(self.client.get(url).status_code,403)
        app.states.clear()
        self.rate(False)
        data=self.client.get(url).json()
        self.assertEqual(data["body"],"Пример")
        self.assertEqual(len(data["files"]),3)
        for item in data["files"]:
            binary=self.client.get(url+"/"+item["key"]).content
            if item["mime"]=="audio/mpeg":
                self.assertTrue(binary.startswith(b"ID3"))
            else:
                self.assertEqual(binary,img)
        self.assertEqual(self.client.post(url,headers=headers,data={"body":"old"}).status_code,409)
        r=self.client.post(url,headers=headers,data={"body":"updated","revision":data["revision"],
                                                    "keep":data["files"][0]["key"]})
        self.assertEqual(r.status_code,200)
        result=self.client.get(url).json()
        self.assertEqual(len(result["files"]),1)
        paths=storage.roots(self.root/"Archive")
        storage.move(paths,paths|{"comments":self.root/"NewNotes"},[],None,{})
        self.assertTrue((self.root/"NewNotes/comments.sqlite3").exists())
        self.assertEqual(self.client.get(url).json(),result)
