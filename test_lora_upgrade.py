import json,sqlite3,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
from contextlib import closing
import ml_core as ml
import parse_queue as q
import passport_versions as versions
from passport_validation import validated
from lora_session import Session
from train_passport import prompt

class Upgrade(unittest.TestCase):
    def test_units(self):
        for k,v,bad in [('напряжение','380 В','мощность'),('вес','47 кг','размер'),
            ('мощность','1800 Вт','напряжение'),('объём','50 л','вес'),
            ('давление','150 бар','мощность'),('мощность','5,5 л.с.','объём'),
            ('мощность','8кВт','размер'),('диаметр','R20','вес')]:
            self.assertEqual(validated(v,json.dumps({k:v,bad:v})),{k:v})
        self.assertEqual(validated('380 Вт','{"напряжение":"380 В"}'),{})
        self.assertEqual(validated('47 кг','{"размер":"47"}'),{})
        self.assertEqual(validated('1800 Вт','{"мощность":"800 Вт"}'),{})

    def test_class(self):
        self.assertEqual(validated('дрель',json.dumps({'класс':'брендовый','модель':'нет',
            'адрес':'дрель'})),{'класс':'Брендовый'})
        self.assertEqual(validated('чужой','{"класс":"чужой"}'),{})
        self.assertEqual(validated('','invalid'),{})

    def test_verified_segment(self):
        from lora_class import verified
        for title,expected in [('Нивелир Hilti','Профессиональный'),('Копия Bosch','Реплика'),
                ('DEKO дрель','Китайский бренд'),('Дрель без марки','NoName'),
                ('Дрель','Не определено'),('Генератор Vento','Брендовый'),
                ('Чехол для Vento','Не определено'),('Насадка для Bosch','Не определено')]:
            row=dict(title=title,text='1800 Вт')
            result=verified(row,'{"класс":"Брендовый","мощность":"1800 Вт"}',{'vento':'brand'})
            self.assertEqual(result,{'класс':expected,'мощность':'1800 Вт'},title)
        row=dict(title='Нивелир',text=' '*900+'Hilti'+' '*700+' 1800 Вт')
        self.assertEqual(verified(row,'{"класс":"Брендовый","мощность":"1800 Вт"}',{}),
                         {'класс':'Профессиональный'})
        self.assertEqual(verified(row,'{}',{}),{})

    def test_reference_only_from_pool(self):
        import lora_class as lc
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE samples(uid,run,split,answer)')
            def add(i,brand,group,split='pool',run='a'):
                db.execute('INSERT INTO samples VALUES(?,?,?,?)',(i,run,split,ml.pack({'бренд':brand,'класс':group})))
            for i in range(3):
                add(i,'Vento','Брендовый')
                add(5+i,'Lite','Китайский бренд')
                add(10+i,'Test','Брендовый','test')
                add(15+i,'Other','Брендовый',run='b')
                add(20,'Dup','Брендовый')
            add(30,'Lite','Брендовый')
            self.assertEqual(lc.brand_index(db,'a'),{'vento':'brand'})

    def test_radar_segment(self):
        import lora_class as lc
        import product_class as pc
        with closing(sqlite3.connect(':memory:')) as db,patch.object(lc,'load_brands',return_value={'vento':'brand'}):
            db.executescript(ml.SCHEMA+pc.SCHEMA)
            versions.init(db)
            cards={'a':dict(title='Генератор Vento')}
            db.execute("INSERT INTO ml_items VALUES('a','v',?,1,?,NULL,NULL)",
                       (ml.pack(cards['a']),ml.pack({'класс':'Брендовый'})))
            versions.record(db,'a','v','adapter')
            self.assertEqual(lc.radar_classes(db),{})
            ml.put(db,'training_adapter','adapter')
            def current():
                return pc.refresh(db,cards,{},lc.radar_classes(db))['a'][0]
            self.assertEqual(current(),'brand')
            db.execute("UPDATE product_classes SET manual='replica'")
            self.assertEqual(current(),'replica')
            db.execute("UPDATE product_classes SET manual=NULL")
            versions.record(db,'a','v','qwen3:4b')
            self.assertEqual(current(),'unknown')
            versions.record(db,'a','other','adapter')
            self.assertEqual(current(),'unknown')

    def test_limits(self):
        r=dict(title='a',text='x'*3000)
        for n in (600,1500,2500):self.assertEqual(prompt(r,n).count('x'),n)
        self.assertEqual(prompt(r),prompt(r,600))

    def test_resident_budget(self):
        s=Session()
        self.assertFalse(s.ready('a',6,18,1))
        self.assertFalse(s.ready('a',12,10,1))
        self.assertTrue(s.ready('a',12,11,1))
        s.name='a'
        proc=s.child=Mock()
        proc.poll.return_value=None
        self.assertTrue(s.ready('a',12,6,8))
        self.assertFalse(s.ready('a',12,3,8))
        proc.kill.assert_called_once()
        self.assertIsNone(s.child)

    def test_legacy_rollback_without_snapshot(self):
        with closing(sqlite3.connect(':memory:')) as db,db:
            db.executescript(ml.SCHEMA)
            db.execute("INSERT INTO ml_items VALUES('a','v','{}',1,'{}',NULL,'old')")
            versions.switch(db,True)
            self.assertEqual(db.execute('SELECT version FROM passport_source').fetchone()[0],'legacy')
            self.assertEqual(db.execute('SELECT result FROM ml_items').fetchone()[0],'old')

    def test_interrupt(self):
        s=Session()
        proc=s.child=Mock()
        proc.poll.return_value=None
        s.name='a'
        with self.assertRaises(MemoryError):
            s.predict('a',[{}],600,guard=lambda:False)
        proc.kill.assert_called_once()
        self.assertIsNone(s.child)


    def test_migration(self):
        import training_center as tc
        import training_data as td
        with tempfile.TemporaryDirectory() as folder,patch.object(td,'RADAR',Path(folder)/'copy.db'),patch.object(
                td,'available',return_value=True),patch.object(tc,'python',Path(folder)),closing(sqlite3.connect(td.RADAR)) as db:
            db.executescript(ml.SCHEMA)
            q.init(db)
            name='run-ac2af1480cd3'
            with db:
                db.executemany("INSERT INTO ml_items VALUES(?,'v','{}',1,'{}',NULL,'old')",[('a',),('b',)])
                db.execute("INSERT INTO ml_items VALUES('c','v','{}',2,NULL,NULL,NULL)")
                versions.record(db,'a','v','qwen3:4b')
            tc.switch(dict(op='switch',adapter=name,config=dict(ml.DEFAULTS,memory=12)))
            self.assertEqual([x[0] for x in versions.pending(db,0,name)],['c','a','b'])
            self.assertFalse(versions.pending(db,3,name))
            self.assertEqual(q.attempt(db,'c','v',{},'qwen3:4b',{},set(),lambda *args:{},ml.pack,lambda:True),'qwen3:4b')
            self.assertEqual(len(versions.pending(db,0,name)),3)
            for uid in 'abc':self.assertTrue(versions.save(db,uid,'v',name,{'тип':'новый'}))
            self.assertFalse(versions.pending(db,0,name))
            with db:db.execute("INSERT OR REPLACE INTO ml_items VALUES('b','new','{}',3,NULL,NULL,NULL)")
            self.assertFalse(versions.save(db,'b','v',name,{}))
            tc.switch(dict(op='switch',adapter=name,config=dict(ml.DEFAULTS,memory=11)))
            tc.switch(dict(op='rollback'))
            self.assertFalse(versions.save(db,'a','v',name,{}))
            self.assertEqual(ml.config(db),ml.DEFAULTS)
            self.assertEqual(db.execute('SELECT uid,parsed,result FROM ml_items ORDER BY uid').fetchall(),
                [('a','{}','old'),('b',None,None),('c',None,None)])
            self.assertEqual(db.execute('SELECT uid,version FROM passport_source').fetchall(),[('a','qwen3:4b')])
