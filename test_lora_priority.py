import unittest, sqlite3, json, time
from lora_priority import sync, LengthQueue
from training_jobs import looping

class PriorityTest(unittest.TestCase):
    def setUp(self):
        self.db=db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript("""
        CREATE TABLE ml_items(uid TEXT PRIMARY KEY,body,created,fingerprint,parsed);
        CREATE TABLE passport_source(uid TEXT PRIMARY KEY,fingerprint,version);
        CREATE TABLE parse_retry(uid TEXT PRIMARY KEY,fingerprint,failures,reason,due);
        """)
        db.executemany("INSERT INTO ml_items VALUES(?,?,?,'a',NULL)",
            [(str(i),json.dumps(dict(title=str(i),text='x'*i)),i) for i in range(120)])
        self.q=LengthQueue()

    def take(self):
        return [r[0] for r in self.q.take(self.db,0,'adapter')]

    def test_priority_and_filter_change(self):
        cards={'1':dict(canBuy=True,sources=['test'],price=100,estimate=dict(median=150),
                        peers=[('3',),('4',)],count=1),
               '2':dict(canBuy=True,sources=['test'],price=10),
               '5':dict(canBuy=True,sources=['test'],status='sold'),
               '6':dict(canBuy=False,sources=['test'])}
        self.db.execute("UPDATE ml_items SET created=? WHERE uid in ('2','6')",(time.time(),))
        sync(self.db,cards,{},dict(profit=30,roi=15),{})
        self.assertEqual(self.take()[:3],['2','1','3'])
        self.assertEqual(dict(self.db.execute("SELECT * FROM lora_priority")),{'1':1,'2':1,'3':2})
        sync(self.db,cards,{'1':dict(repair=80)},dict(profit=30),{'2':True})
        self.assertEqual(list(self.db.execute("SELECT * FROM lora_priority")),[('1',1)])
        self.db.execute("INSERT INTO passport_source VALUES('1','a','adapter')")
        self.db.execute("UPDATE ml_items SET parsed='{}' WHERE uid='1'")
        self.assertNotIn('1',self.take())

    def test_retry_and_oldest(self):
        sync(self.db,{str(i):dict(canBuy=True,sources=['test']) for i in range(40,120)},{},{},{})
        self.db.execute("INSERT INTO parse_retry VALUES('3','a',1,'lora_timeout',0)")
        self.db.execute("INSERT INTO parse_retry VALUES('119','a',1,'lora_timeout',?)",(time.time()+500,))
        for i in range(4):
            batch=self.take()
            self.assertIn('3',batch)
            self.assertNotIn('119',batch)
            self.assertEqual(len(set(batch)),8)
        self.assertIn('0',batch)

    def test_loop(self):
        self.assertTrue(looping([1,2,3]*10))
        self.assertFalse(looping(list(range(48))))
