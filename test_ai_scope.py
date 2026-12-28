import sqlite3
import time
import unittest
from unittest.mock import patch

import ai_scope as scope
import autoquote
import ml_core
import parse_queue
import passport_reserve
import radar


class ScopeTests(unittest.IsolatedAsyncioTestCase):
    def test_deadline(self):
        now = time.time()
        boundary = now - scope.WINDOW
        for state in scope.WITHDRAWN:
            for stamp in (None, 0, now + 1, boundary, boundary - 1):
                self.assertIsNone(scope.deadline(state, stamp, now))
            self.assertEqual(scope.deadline(state, boundary + 1, now), now + 1)
        self.assertEqual(scope.deadline('active', boundary, now), 0)

    def test_sources(self):
        now = time.time()
        cards = {u: dict(_ai_candidate=({'a'}, 'active', None), valuation=autoquote.STORE)
                 for u in 'abcdefg'}
        cards['a']['_ai_candidate'] = ({'a','b'}, 'absent', now-1)
        cards['b']['_ai_candidate'] = (set(), 'active', None)
        cards['c']['archived'] = True
        cards['d']['_ai_candidate'] = ({'a'}, 'sold', now-scope.WINDOW)
        memberships, limits = scope.select(cards, {'e':{'stage':'Куплено'}}, {'f':''}, now)
        self.assertEqual(set(limits), {'a','g'})
        self.assertEqual(radar.filter_valuations(cards,memberships,limits),
                         {k:dict(total=n,done=n,recent=1,processed=n,manual=0,unpriced=0,preliminary=0,
                                 left=0,refreshing=0,errors=0) for k,n in [('a',2),('b',1)]})

    def test_existing_backlog_and_expiry(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(ml_core.SCHEMA)
        parse_queue.init(db)
        now = time.time()
        for uid in 'abcd':
            db.execute("INSERT INTO ml_items VALUES(?,?,?, ?,NULL,NULL,NULL)", (uid,uid,'{}',now))
        scope.sync(db, {'a':0, 'b':now+100, 'c':now-1})
        self.assertEqual({r[0] for r in parse_queue.pending(db,0,10)}, {'a','b'})
        self.assertEqual(passport_reserve.counts(db,0,'test')['remaining'], 2)
        self.assertEqual(ml_core.metrics(db)['count'], 2)
        scope.sync(db,{})
        self.assertFalse(scope.allowed(db,'a'))
        self.assertEqual(parse_queue.pending(db,0,10), [])
        self.assertEqual(db.execute('SELECT count(*) FROM ml_items').fetchone()[0], 4)

    def test_exclusion_after_enqueue(self):
        import tempfile
        from pathlib import Path
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        from contextlib import closing
        db = self.enterContext(closing(sqlite3.connect(root/'radar.sqlite3')))
        db.execute('CREATE TABLE journal(uid TEXT, body TEXT)')
        scope.sync(db, {'1':0}, {'1':{'a'}})
        db.commit()
        market = self.enterContext(closing(sqlite3.connect(root/'market.sqlite3')))
        market.executescript("""
            CREATE TABLE favorites(id INTEGER, ad_id TEXT);
            CREATE TABLE membership(fid INTEGER, profile TEXT, disposition INTEGER);
            CREATE TABLE watches(fid INTEGER, summary TEXT);
            CREATE TABLE recycling(fid INTEGER, profile TEXT, expires REAL);
            INSERT INTO favorites VALUES(1,'1');
            INSERT INTO membership VALUES(1,'a',0),(1,'other',0);
        """)
        self.assertTrue(scope.ready(root/'radar.sqlite3','1'))
        market.execute("UPDATE membership SET disposition=1 WHERE profile='a'")
        market.commit()
        self.assertFalse(scope.allowed(db,'1'))

    async def test_stale_job(self):
        now = time.time()
        q = autoquote.Queue()
        cards = {u: dict(status='removed', retailQuery='Makita HP1630') for u in 'abc'}
        inputs = (None,{}, {}, {}, {'enabled':False,'gpu':False})
        with patch.object(q,'open',side_effect=lambda _:sqlite3.connect(':memory:')) as mock:
            def temp(_):
                db=sqlite3.connect(':memory:')
                db.executescript(autoquote.SCHEMA)
                return db
            mock.side_effect=temp
            progress=q.plan(inputs,cards,{},limits={'a':now+1,'b':now-1})
            self.assertEqual(progress['total'],1)
            key,task=next(iter(q.jobs.items()))
            with patch('autoquote.time.time',return_value=now+2), patch('autoquote.retail.lookup') as lookup:
                await q.process(key,task)
                lookup.assert_not_called()
            self.assertEqual(mock.call_count,1)
