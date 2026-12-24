import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

import app
import config
import locations


class TransferTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(locations, "roots", {"filters":base}))
        self.enterContext(patch.object(app, "LAYOUT_PATH",base/"sidebar.json"))
        self.enterContext(patch.object(app, "workers",{}))
        self.enterContext(patch.object(app, "states",{}))
        config.save_config(dict(queries=[
            dict(profile="one",name="A",text_words=["велосипед"],interval_seconds=230,
                 period={"mode":"launch"},private_note="internal"),
            dict(profile="two",name="B",only_free=True),
            dict(profile="test",name="Test"),
            dict(profile="loose",name="C"),
            dict(profile="mkt_x",name="D",category_params={"bike":"road"})]))
        self.client = TestClient(app.app)
        self.rev = self.client.put("/api/sidebar",json={"folders":[
            dict(name="Транспорт",ids=["two","one"],folded=True)]}).json()["revision"]

    def export(self,kind,key=""):
        r=self.client.get("/api/filters/export",params=dict(kind=kind,key=key,revision=self.rev))
        self.assertEqual(r.status_code,200)
        return r.json()

    def upload(self,data):
        return self.client.post("/api/filters/import",params=dict(revision=self.rev),json=data)

    def test_roundtrip(self):
        data=self.export("all")
        self.assertNotIn("internal",str(data))
        self.assertNotIn("profile",str(data))
        result=self.upload(data).json()
        items=result["copies"]
        self.assertEqual([q["name"] for q in items], [x+" (копия)" for x in "BACD"])
        self.assertTrue(items[-1]["profile"].startswith("mkt_"))
        self.assertEqual(items[1]["text_words"],["велосипед"])
        self.assertEqual(items[1]["interval_seconds"],230)
        self.assertEqual(items[1]["period"],{"mode":"launch"})
        self.assertTrue(all(app.workers[q["profile"]]["task"] is None for q in items))
        folders=result["layout"]["folders"]
        self.assertEqual(folders[-1]["name"],"Транспорт (копия)")
        self.assertTrue(folders[-1]["folded"])
        self.assertEqual(folders[-1]["ids"],[q["profile"] for q in items[:2]])
        self.assertEqual(len(config.load_config()["queries"]),9)
        self.assertEqual(self.upload(data).status_code,409)

    def test_single(self):
        data=self.export("filter","one")
        self.assertEqual(len(self.upload(data).json()["copies"]),1)

    def test_folder(self):
        data=self.export("folder","Транспорт")
        self.assertEqual(len(self.upload(data).json()["copies"]),2)

    def test_invalid_is_atomic(self):
        before=config.load_config()
        data=self.export("all")
        data["analytics"][0]["profile"]="one"
        self.assertEqual(self.upload(data).status_code,400)
        self.assertEqual(config.load_config(),before)
        self.assertEqual(self.client.get("/api/sidebar").json()["revision"],self.rev)

    def test_write_failure(self):
        data=self.export("all")
        before=config.load_config()
        with patch.object(app,"save_sidebar",side_effect=OSError("test")):
            with self.assertRaises(OSError):
                self.upload(data)
        self.assertEqual(config.load_config(),before)
