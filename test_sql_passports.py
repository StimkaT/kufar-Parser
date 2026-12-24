import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import test_lora_isolation as base
import train_passport as tp
import ml_core as ml


class SQLitePassports(unittest.TestCase):
    def setUp(self):
        base.IsolationTest.setUp(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = tmp.name + "/radar.sqlite3"
        db = sqlite3.connect(path, timeout=.01)
        self.addCleanup(db.close)
        self.db.backup(db)
        self.db = db
        self.writer = sqlite3.connect(path, timeout=.01)
        self.addCleanup(self.writer.close)

    process = base.IsolationTest.process

    def test_three_prompts_and_reserve(self):
        row = dict(title="Пила", text="а"*2000)
        for size in (300,600,1500,2500):
            self.assertEqual(tp.prompt(row,size).splitlines()[-1],row["text"][:size])
        with self.assertRaises(ValueError):
            tp.prompt(row,301)
        def infer(adapter,rows,chars,**kw):
            tp.prompt(rows[0],chars)
            return ["bad"]
        self.session.predict.side_effect = infer
        with patch.object(self.w,"reserve",return_value=self.ok) as reserve:
            self.assertEqual(self.process(self.entries[2:]),1)
            reserve.assert_called_once()
        self.assertEqual([x.args[2] for x in self.session.predict.call_args_list],[1500,600,300])

    def test_status_busy_and_recovery(self):
        self.writer.execute("BEGIN IMMEDIATE")
        def predict(*args,**kw):
            self.assertTrue(kw["guard"]())
            self.assertEqual(self.db.execute("PRAGMA busy_timeout").fetchone()[0],10)
            return [self.ok]
        self.session.predict.side_effect = predict
        with patch.object(self.w.time,"sleep",side_effect=lambda _:self.writer.rollback()):
            self.assertEqual(self.process(self.entries[:1]),1)
        self.session.predict.assert_called_once()
        self.assertFalse(self.db.execute("SELECT * FROM lora_attempts").fetchall())

    def test_long_lock(self):
        self.writer.execute("BEGIN IMMEDIATE")
        pending=[]
        original=self.w.lora_batch
        def batch(*args):
            return original(*args,pending=pending)
        self.session.predict.return_value=[self.ok,self.ok]
        with patch.object(self.w,"lora_batch",side_effect=batch),patch.object(self.w.time,"sleep") as pause:
            self.assertEqual(self.process(self.entries[:2]),0)
            self.assertEqual(pause.call_count,4)
        self.assertEqual(len(pending),2)
        self.writer.rollback()
        self.w.flush_passports(self.db,pending)
        self.w.flush_passports(self.db,pending)
        self.assertEqual(self.db.execute("SELECT count(*) FROM passport_source").fetchone()[0],2)
        self.session.predict.assert_called_once()

    def test_restart_pending(self):
        from pathlib import Path
        path=Path(self.db.execute("PRAGMA database_list").fetchone()[2]).with_suffix(".json")
        pending=self.w.DeferredPassports(path)
        original=self.w.lora_batch
        self.writer.execute("BEGIN IMMEDIATE")
        self.session.predict.return_value=[self.ok,self.ok]
        with patch.object(self.w,"lora_batch",side_effect=lambda *a:original(*a,pending=pending)),patch.object(self.w.time,"sleep"):
            self.assertEqual(self.process(self.entries[:2]),0)
        self.writer.rollback()
        with self.writer:
            self.writer.execute("UPDATE ml_items SET parsed='manual' WHERE uid='b'")
        self.assertEqual(len(self.w.DeferredPassports(path)),2)
        self.w.flush_passports(self.db,self.w.DeferredPassports(path))
        self.assertFalse(path.exists())
        self.assertEqual(self.db.execute("SELECT uid FROM passport_source").fetchall(),[("a",)])
        self.assertEqual(self.db.execute("SELECT parsed FROM ml_items WHERE uid='b'").fetchone(),("manual",))
        self.assertEqual(self.process(self.entries[:1]),0)
        self.session.predict.assert_called_once()

    def test_guard_error_no_charge(self):
        self.session.predict.side_effect=sqlite3.OperationalError("disk I/O error")
        with self.assertRaises(sqlite3.OperationalError):
            self.process(self.entries[:1])
        self.assertFalse(self.db.execute("SELECT * FROM lora_attempts").fetchall())

    def test_new_passport_wins(self):
        def replace(*args,**kw):
            with self.writer:
                self.writer.execute("UPDATE ml_items SET parsed=? WHERE uid=?",("new","a"))
            return [self.ok]
        self.session.predict.side_effect=replace
        self.assertEqual(self.process(self.entries[:1]),0)
        self.assertEqual(self.db.execute("SELECT parsed FROM ml_items WHERE uid=?",("a",)).fetchone()[0],"new")

    def test_manual_requeue_wins(self):
        def request(*args,**kw):
            with self.writer:
                self.w.versions.reserve.request(self.writer,"a")
            return [self.ok]
        self.session.predict.side_effect=request
        self.assertEqual(self.process(self.entries[:1]),0)
        self.assertIsNone(self.db.execute("SELECT parsed FROM ml_items WHERE uid=?",("a",)).fetchone()[0])

    def test_no_retry_non_lock(self):
        with patch.object(self.w.time,"sleep") as pause:
            with self.assertRaises(sqlite3.OperationalError):
                self.w.write_retry(self.db,"test",lambda:self.db.execute("SELECT * FROM missing"))
            pause.assert_not_called()
