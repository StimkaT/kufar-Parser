import sqlite3,unittest
from unittest.mock import patch
import ml_core as ml,parse_queue,passport_versions as versions,passport_reserve as reserve
from lora_priority import LengthQueue

class ReserveTest(unittest.TestCase):
    def setUp(self):
        db=self.db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(ml.SCHEMA)
        parse_queue.init(db)
        ml.put(db,'training_adapter','a')
        ml.put(db,'settings',dict(enabled=True,backlog=True))
        self.row=dict(title='Пила',text='Bosch')
        self.facts={'тип':'Пила'}
        db.execute("INSERT INTO ml_items(uid,fingerprint,body,created) VALUES('u','h',?,1)",(ml.pack(self.row),))
        db.commit()

    def save(self):
        self.assertTrue(versions.save(self.db,'u','h','a',self.facts,fallback='qwen3:4b'))

    def check(self,n,adapter='a',since=0):
        self.assertEqual(len(LengthQueue().take(self.db,since,adapter)),n)
        self.assertEqual(len(versions.pending(self.db,since,adapter)),n)
        self.assertEqual(reserve.counts(self.db,since,adapter)['remaining'],n)

    def test_completed_and_version(self):
        self.save()
        with patch('time.time',return_value=1e10):
            parse_queue.init(self.db)
            self.check(0)
            self.assertEqual(ml.metrics(self.db)['queue'],dict(remaining=0,reserve=1))
        self.check(1,'b')
        with patch.object(reserve,'REVISION',2):self.check(1)
        self.assertEqual(self.db.execute("select version from passport_source").fetchone(),('qwen3:4b',))

    def test_manual(self):
        self.save()
        self.db.execute("insert into lora_attempts values('u','h','a',3)")
        ml.control(self.db,dict(op='reparse',uid='u'))
        self.db.commit()
        self.check(1,since=10)
        self.assertFalse(list(self.db.execute('select * from lora_attempts')))
        self.assertEqual(self.db.execute('select parsed from ml_items').fetchone()[0],ml.pack(self.facts))
        self.assertTrue(versions.save(self.db,'u','h','a',self.facts))
        self.check(0)

    def test_price_and_text(self):
        self.save()
        ml.refresh_inputs(self.db,[('u','h','p',ml.pack(dict(self.row,price=4)))],3)
        self.check(0)
        ml.refresh_inputs(self.db,[('u','p','new',ml.pack(dict(self.row,text='новый')))],4)
        self.check(1)

    def test_legacy(self):
        for raw,expected in [(ml.pack(self.facts),0),('{}',1),('bad',1),('{"класс":"Брендовый"}',1)]:
            self.db.execute('delete from passport_reserve')
            self.db.execute('update ml_items set parsed=?',(raw,))
            versions.record(self.db,'u','h','qwen3:4b')
            self.db.execute("insert or replace into parse_retry values('u','h',1,'lora_fallback',1e12)")
            parse_queue.init(self.db)
            parse_queue.init(self.db)
            self.check(expected)

    def test_pending_when_empty(self):
        self.assertFalse(versions.save(self.db,'u','h','a',{'тип':'чужой'},fallback='qwen3:4b'))
        self.check(1)

    def test_ollama_during_memory_wait(self):
        def run(result):
            return parse_queue.attempt(self.db,'u','h',self.row,'qwen3:4b',{},[],lambda *_:result,ml.pack,lambda:True,adapter='a')
        self.assertEqual(run({}),'deferred')
        self.assertEqual(run(self.facts),'qwen3:4b')
        self.check(0)
