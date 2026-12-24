import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import locations
import storage


class StorageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        patches = patch.multiple(locations, BASE=base, MANIFEST=base/"data/paths.json", roots={})
        patches.start()
        self.addCleanup(patches.stop)
        self.old = storage.roots(base/"archive")
        self.new = {k:base/"Новые папки"/k for k in self.old}
        self.group = "Фильтр [mkt_1]"
        self.card = Path(self.group)/"123"
        self.history = base/"data/kufar.sqlite3"
        self.files = []
        for key, names in storage.FILES.items():
            for name in names:
                src = self.old[key]/name
                src.parent.mkdir(parents=True,exist_ok=True)
                if name.endswith(".sqlite3"):
                    db = sqlite3.connect(src)
                    db.execute("CREATE TABLE sample AS SELECT 42 AS n")
                    db.commit()
                    db.close()
                else:
                    src.write_text("test")
                self.files.append((src,self.new[key]/name,src.read_bytes()))
        for name in [*storage.CARDS,"Фото/01.jpg"]:
            src = self.old["archive"]/self.card/name
            src.parent.mkdir(parents=True,exist_ok=True)
            src.write_bytes(b"test")
            self.files.append((src,self.new["archive"]/self.card/name,b"test"))
        self.extra = self.old["archive"]/self.card/"manual.txt"
        self.extra.write_text("manual")

    def move(self):
        status = {}
        storage.move(self.old,self.new,[self.group],self.history,status)
        return status

    def test_move_all_and_reload(self):
        status = self.move()
        self.assertEqual(status["cards"],1)
        self.assertEqual(status["images"],1)
        self.assertEqual(status["done"],status["total"])
        self.assertEqual(locations.read(),self.new)
        for src,dest,data in self.files:
            self.assertFalse(src.exists())
            self.assertEqual(dest.read_bytes(),data)
        self.assertEqual(self.extra.read_text(),"manual")

    def test_rollback_and_retry(self):
        with patch.object(storage,"persist",side_effect=OSError("test")):
            with self.assertRaises(OSError):
                self.move()
        self.assertEqual(locations.read(),{})
        for src,dest,data in self.files:
            self.assertEqual(src.read_bytes(),data)
            self.assertFalse(dest.exists())
        self.move()

    def test_conflict(self):
        dest = self.new["market"]/"market.sqlite3"
        dest.parent.mkdir(parents=True)
        dest.write_text("external")
        with self.assertRaises(ValueError):
            self.move()
        self.assertEqual(dest.read_text(),"external")
        self.assertTrue(self.history.exists())

    def test_space(self):
        with patch("storage.shutil.disk_usage") as usage:
            usage.return_value.free = 0
            with self.assertRaisesRegex(ValueError,"места"):
                self.move()
        self.assertTrue(self.history.exists())

    def test_only_logs(self):
        self.new = self.old | {"logs":self.new["logs"]}
        self.move()
        self.assertEqual(locations.read(),{"logs":self.new["logs"]})
        self.assertTrue(self.history.exists())
        self.assertTrue(self.extra.exists())
