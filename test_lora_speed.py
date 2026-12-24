import json
import sqlite3
import time
import unittest
from threading import Event
from unittest.mock import patch

import sys
from importlib.util import find_spec
from unittest.mock import MagicMock

# The UI environment lacks the worker's native libraries.
missing = {k:MagicMock() for k in ('numpy','psutil','threadpoolctl')
           if k not in sys.modules and find_spec(k) is None}
with patch.dict(sys.modules,missing):
    import ml_worker as m


class SpeedTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript(m.SCHEMA)
        m.parse_queue.init(self.db)
        self.db.execute('CREATE TABLE IF NOT EXISTS passport_source(uid PRIMARY KEY,fingerprint,version)')

    def add(self, uid, size, created):
        body = json.dumps(dict(title=uid,text='x'*size))
        self.db.execute('INSERT INTO ml_items(uid,fingerprint,body,created) VALUES(?,?,?,?)',
                        (uid,'fp'+uid,body,created))

    def test_grouping_and_fresh_priority(self):
        q = m.LengthQueue()
        for i in range(40):
            self.add(str(i),1100 if i%2 else 50,i)
        batch = q.take(self.db,0,'a')
        self.assertEqual(len(batch),8)
        self.assertTrue(all(len(json.loads(b)['text'])==50 for _,b,_ in batch))
        self.add('latest',1400,time.time())
        seen = set()
        for i in range(6):
            batch = q.take(self.db,0,'a')
            if not i:self.assertIn('latest',[r[0] for r in batch])
            for uid,body,h in batch:
                self.assertEqual((uid,h),(json.loads(body)['title'],'fp'+uid))
                self.assertNotIn(uid,seen)
                seen.add(uid)
                self.db.execute('DELETE FROM ml_items WHERE uid=?',(uid,))
        self.assertEqual(len(seen),41)

    def test_stale_passport_and_vector(self):
        self.add('a',1,1)
        args = ('stale','a','fpa',None,False)
        self.db.execute("UPDATE ml_items SET parsed='{}'")
        self.assertEqual(self.db.execute(m.RESULT_SQL,args).rowcount,0)
        self.db.execute("UPDATE ml_items SET parsed=NULL,vector=x'00'")
        self.assertEqual(self.db.execute(m.RESULT_SQL,args).rowcount,0)
        self.assertEqual(self.db.execute(m.RESULT_SQL,(*args[:-1],True)).rowcount,1)

    def test_background_single_flight(self):
        rank = m.Ranking()
        started,release = Event(),Event()
        def run(conn,conf):
            self.assertIsNot(conn,self.db)
            conn.execute('SELECT 1')
            started.set()
            self.assertTrue(release.wait(5))
        with patch.object(m,'calculate',side_effect=run) as fn, m.ThreadPoolExecutor(1) as pool:
            def tick():
                rank.tick(pool,self.db,m.config(self.db),':memory:')
            tick()
            self.assertTrue(started.wait(3))
            original = rank.future
            m.put(self.db,'revision',5)
            tick()
            self.assertIs(rank.future,original)
            release.set()
            original.result(5)
            tick()
            rank.future.result(5)
            tick()
            self.assertEqual(fn.call_count,2)

    def test_background_error_is_retryable(self):
        rank=m.Ranking()
        with patch.object(m,'calculate',side_effect=[ValueError(),None]), m.ThreadPoolExecutor(1) as pool:
            def tick():
                rank.tick(pool,self.db,m.config(self.db),':memory:')
            tick()
            self.assertIsInstance(rank.future.exception(5),ValueError)
            with self.assertRaises(ValueError):tick()
            tick()
            rank.future.result(5)
