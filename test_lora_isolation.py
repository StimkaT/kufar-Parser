import sqlite3,sys,unittest
from unittest.mock import Mock,patch
import ml_core as ml
import parse_queue
from lora_retry import groups

class IsolationTest(unittest.TestCase):
    def test_padding(self):
        rows=[dict(title='',text='x'*n) for n in (10,20,30,40,50,601,602,1500)]
        self.assertEqual(list(groups(rows,1500)),[[0,1,2],[3,4],[5],[6],[7]])
        self.assertEqual(list(groups(rows[:3],1500,{1})),[[0],[1],[2]])

    def test_padding_budget(self):
        for n,expected in [(400,[[0,1,2]]),(401,[[0,1],[2]]),
                           (600,[[0,1],[2]]),(601,[[0],[1],[2]])]:
            rows=[dict(title='x'*150,text='y'*(n-140)) for _ in range(3)]
            self.assertEqual(list(groups(rows,1500)),expected)

    def test_night_timeouts(self):
        for sizes in [(825,92),(313,494,507),(446,477,512),(684,739),(714,0),
                      (240,845),(128,770),(446,438,459),(614,726),(221,637),(69,714)]:
            rows=[dict(title='',text='x'*n) for n in sizes]
            batches=list(groups(rows,1500))
            self.assertGreater(len(batches),1)
            self.assertEqual(sum(batches,[]),list(range(len(rows))))

    def setUp(self):
        with patch.dict(sys.modules,{k:Mock() for k in ('numpy','psutil','threadpoolctl')}):
            import ml_worker as worker
        self.w=worker
        self.db=db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(ml.SCHEMA)
        parse_queue.init(db)
        ml.put(db,'settings',dict(memory=12))
        ml.put(db,'training_adapter','a')
        self.entries=[(u,ml.pack(dict(title='Пила',text='описание '*n)),'h') for u,n in zip('abc',[3,4,200])]
        db.executemany("INSERT INTO ml_items(uid,body,fingerprint,created) VALUES(?,?,?,1)",self.entries)
        db.commit()
        self.session=Mock()
        self.ok='{"тип":"Пила"}'

    def process(self,entries):
        with patch('training_data.available',return_value=True),patch.object(self.w,'usage',return_value=1),patch.object(
                self.w.psutil,'virtual_memory',return_value=Mock(available=14*2**30)):
            return self.w.lora_batch(self.db,self.session,'a',entries,12,lambda:True)

    def test_timeout(self):
        self.session.predict.side_effect=[[self.ok,self.ok],TimeoutError()]
        with self.assertRaises(TimeoutError):self.process(self.entries)
        self.assertEqual(dict(self.db.execute('select uid,version from passport_source')),{'a':'a','b':'a'})
        self.assertEqual(list(self.db.execute('select uid,reason from parse_retry')),[('c','lora_timeout')])
        self.assertFalse(self.w.versions.pending(self.db,0,'a'))
        self.db.execute('update parse_retry set due=0')
        self.db.commit()
        self.session.predict.side_effect=[[self.ok]]
        self.assertEqual(self.process(self.w.versions.pending(self.db,0,'a')),1)
        self.assertEqual(self.session.predict.call_args.args[2],600)
        self.assertFalse(list(self.db.execute('select * from parse_retry')))

    def test_bad_json_retry_timeout(self):
        self.session.predict.side_effect=[['bad',self.ok],[self.ok],TimeoutError()]
        with self.assertRaises(TimeoutError):self.process(self.entries)
        self.assertEqual(dict(self.db.execute('select uid,version from passport_source')),{'b':'a','c':'a'})
        self.assertEqual(list(self.db.execute('select uid from parse_retry')),[('a',)])

    def test_third_timeout_uses_reserve(self):
        self.db.execute("insert into parse_retry values('c','h',1,'lora_timeout',0)")
        self.db.commit()
        self.session.predict.side_effect=TimeoutError()
        with patch.object(self.w,'reserve',return_value=self.ok) as reserve:
            with self.assertRaises(TimeoutError):self.process(self.entries[2:])
            reserve.assert_not_called()
            self.assertEqual(self.db.execute("select attempts from lora_attempts").fetchone(),(2,))
            self.db.execute('update parse_retry set due=0')
            self.db.commit()
            self.assertEqual(self.process(self.entries[2:]),1)
        self.assertEqual(list(self.db.execute("select uid,version from passport_source")),[('c','qwen3:4b')])
        self.assertFalse(list(self.db.execute("select reason from parse_retry")))
        self.assertEqual(self.db.execute("select adapter,model from passport_reserve").fetchone(),('a','qwen3:4b'))
        self.assertEqual([x.args[2] for x in self.session.predict.call_args_list],[600,300])

    def test_restart_and_price(self):
        import tempfile
        from pathlib import Path
        from lora_priority import LengthQueue
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'retry.db'
            other=sqlite3.connect(path)
            self.db.backup(other)
            self.db=other
            entry=self.entries[2]
            self.session.predict.side_effect=[['bad'],TimeoutError(),['bad'],[self.ok]]
            try:
                with self.assertRaises(TimeoutError):self.process([entry])
            finally:
                other.close()
            self.db=db=sqlite3.connect(path)
            try:
                parse_queue.init(db)
                ml.refresh_inputs(db,[('c','h','price',entry[1])],2)
                db.execute('update parse_retry set due=0')
                db.commit()
                with patch.object(self.w,'reserve',side_effect=[ValueError(),self.ok]) as reserve:
                    self.assertEqual(self.process([('c',entry[1],'price')]),0)
                    db.execute('update parse_retry set due=0')
                    db.commit()
                    self.assertEqual(self.process([('c',entry[1],'price')]),1)
                    self.assertEqual(reserve.call_count,2)
                self.assertEqual([x.args[2] for x in self.session.predict.call_args_list],[1500,600,300])
                self.assertNotIn('c',[e[0] for e in LengthQueue().take(db,0,'a')])
                body=ml.pack(dict(title='Пила',text='Новое описание'))
                ml.refresh_inputs(db,[('c','price','text',body)],3)
                db.commit()
                self.assertFalse(list(db.execute('select * from lora_attempts')))
                self.assertEqual(self.process([('c',body,'text')]),1)
                self.assertEqual(self.session.predict.call_args.args[2],1500)
            finally:
                db.close()

    def test_interruption(self):
        self.session.predict.side_effect=[[self.ok,self.ok],MemoryError()]
        with self.assertRaises(MemoryError):self.process(self.entries)
        self.assertFalse(list(self.db.execute('select * from parse_retry')))
        self.assertEqual([x[0] for x in self.w.versions.pending(self.db,0,'a')],['c'])
