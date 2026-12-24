import random
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import radar
import ml_core


class RadarWrites(unittest.TestCase):
    def test_hash_order_and_bit_boundaries(self):
        rng = random.Random(42)
        hashes = [rng.getrandbits(64) for _ in range(120)]
        values = hashes + [h ^ (1 | 1<<16 | 1<<32) for h in hashes]
        values += [hashes[0], hashes[0] ^ 15, hashes[0] ^ 2]
        cards = {str(i):dict(hash=str(h)) for i,h in enumerate(values)}
        expected = {key:{} for key in cards}
        for i,h in enumerate(values):
            for j,other in enumerate(values[:i]):
                if (other ^ h).bit_count()<=3:
                    expected[str(i)]["similar"]=str(j)
                    expected[str(j)]["similar"]=str(i)
                    break
        self.assertEqual(list(radar.photo_matches(cards).values()),values)
        self.assertEqual(cards,expected)

    def test_free_writer_during_pricing(self):
        import pricing
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"radar.sqlite3"
            calls=[]
            original=pricing.profile
            def price(*args,**kwargs):
                other=sqlite3.connect(path,timeout=0)
                try:
                    other.execute("BEGIN IMMEDIATE")
                    calls.append(True)
                    other.rollback()
                finally:
                    other.close()
                return original(*args,**kwargs)
            def cards(db):
                return {"1":dict(id="1",title="Makita 9404",price=100,category="tool",
                    posted=1,checked=2,status="active",sources=["mkt_demo"],photos=[])},{}
            with patch.object(radar,"DB",path),patch.object(radar,"collect",cards),patch.object(pricing,"profile",price):
                for _ in range(2):
                    data=radar.dashboard()
                    self.assertEqual(len(data["cards"][0]["trend"]),1)
                self.assertTrue(calls)

    def test_enqueue_retains_outer_transaction_by_default(self):
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(ml_core.SCHEMA)
        ml_core.enqueue(db,{"x":{"title":"A"}},1)
        db.rollback()
        self.assertEqual(db.execute("SELECT COUNT(*) FROM ml_items").fetchone()[0],0)
