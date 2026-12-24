import json,sqlite3,unittest,httpx
import parse_queue as q

class Queue(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('create table ml_items(uid text, fingerprint text,body text,parsed text,created real)')
        self.db.executemany("insert into ml_items values(?,'v','{}',null,?)",[('a',2),('b',1)])
        q.init(self.db)
        self.calls=[]
    def attempt(self,fail=3,enabled=True):
        def extract(row,name,params):
            self.calls.append((name,params['temperature']))
            if len(self.calls)<=fail:
                raise httpx.HTTPStatusError('abort',request=httpx.Request('POST','http://localhost'),
                    response=httpx.Response(500,text='token repeat limit reached'))
            return {'Размер':'10'}
        return q.attempt(self.db,'a','v',{},'qwen3:4b',{},['qwen3:1.7b'],extract,json.dumps,lambda:enabled)
    def test_skip(self):
        self.assertEqual(self.attempt(),'deferred')
        self.assertEqual([x[0] for x in q.pending(self.db,0,10)],['b'])
        self.assertIn('отложено 1',q.Progress().report(self.db,0))
        self.db.execute('update parse_retry set due=0')
        self.assertEqual(self.attempt(0),'qwen3:4b')
        self.assertEqual(self.db.execute('select count(*) from parse_retry').fetchone()[0],0)
    def test_fallback(self):
        self.assertEqual(self.attempt(2),'qwen3:1.7b')
        self.assertEqual(self.calls[:2],[('qwen3:4b',0),('qwen3:4b',.25)])
    def test_stale(self):
        self.db.execute("update ml_items set fingerprint='new'")
        self.assertEqual(self.attempt(0),'stale')
    def test_stop(self):
        self.assertEqual(self.attempt(0,False),'paused')
        self.assertFalse(self.calls)
