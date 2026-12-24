import json,sqlite3,unittest
from unittest.mock import Mock,patch
import ml_core as ml
import sys
import parse_queue
from lora_retry import strict_object,recover
from lora_class import verified,load_brands

class RetryTest(unittest.TestCase):
    def test_strict(self):
        for v in ['{"тип":"A","Тип":"B"}','[]','{"тип":null}','{"тип":{}}','{"тип":42}','{"тип":"a"']:
            self.assertFalse(strict_object(v))
        self.assertTrue(strict_object('{"тип":"дрель"}'))

    def test_evidence(self):
        for t,b,c in [('Гайковерт Bosch GDS 18','', 'Профессиональный'),
                      ('Газонокосилка','Марка: ASILAK','Брендовый'),
                      ('Колеса на Audi','С оригинальными колпаками','Не определено'),
                      ('Пила для Parkside','','Не определено'),
                      ('Копия Bosch GSR 18','','Реплика'),
                      ('Пила','', 'Не определено')]:
            self.assertEqual(verified(dict(title=t,text=b),json.dumps({'тип':t.split()[0]}),
                load_brands('test'))['класс'],c)

    def test_pause(self):
        session=Mock()
        session.predict.return_value=['broken']
        with self.assertRaises(MemoryError):recover(session,'a',[dict(text='x')],lambda:False)
        self.assertEqual(session.predict.call_count,1)

    def test_mixed(self):
        # The web runtime does not include the separate ML worker dependencies.
        with patch.dict(sys.modules,{k:Mock() for k in ('numpy','psutil','threadpoolctl')}):
            import ml_worker as worker
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(ml.SCHEMA)
        parse_queue.init(db)
        ml.put(db,'settings',dict(memory=12))
        ml.put(db,'training_adapter','a')
        entries=[(u,ml.pack(dict(title='Пила',text='описание '*180)),'h') for u in 'abcd']
        db.executemany("INSERT INTO ml_items(uid,body,fingerprint,created) VALUES(?,?,?,1)",entries)
        db.commit()
        s=Mock()
        ok='{"тип":"Пила"}'
        s.predict.side_effect=[[ok],['bad'],['bad'],['bad'],[ok],['bad'],['bad'],['bad'],['bad']]
        with patch('training_data.available',return_value=True),patch.object(worker,'usage',return_value=1),patch.object(
                worker.psutil,'virtual_memory',return_value=Mock(available=14*2**30)),patch.object(
                worker,'call',side_effect=[dict(response='{}'),dict(response=ok),dict(response='{}'),dict(response='{}')]):
            self.assertEqual(worker.lora_batch(db,s,'a',entries,12,lambda:True),3)
        second=s.predict.call_args.args
        self.assertEqual(s.predict.call_count,9)
        self.assertTrue(all(len(c.args[1])==1 for c in s.predict.call_args_list))
        self.assertEqual(len(second[1]),1)
        self.assertLessEqual(len(second[1][0]['text']),600)
        self.assertEqual(dict(db.execute('select uid,version from passport_source')),dict(a='a',b='a',c='qwen3:4b'))
        self.assertEqual(dict(db.execute('select uid,reason from parse_retry')),dict(d='invalid_json'))
        self.assertFalse(worker.versions.pending(db,0,'a'))
