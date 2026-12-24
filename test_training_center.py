import json, sqlite3, tempfile, unittest
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
import training_center as tc
import training_data as td
import training_jobs as jobs
import ml_core as ml

class TrainingCenter(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for key in ['AI','CENTER','RADAR','MARKET']:
            stack.enter_context(patch.object(td,key,root if key=='AI' else root/key))
        stack.enter_context(patch.object(tc.httpx,'get',side_effect=tc.httpx.ConnectError('offline')))
        with closing(sqlite3.connect(td.MARKET)) as db,db:
            db.executescript("""CREATE TABLE favorites(id INTEGER,ad_id TEXT,snapshot TEXT,disposition INTEGER);
                CREATE TABLE membership(fid INTEGER,profile TEXT);""")
            for i,b in enumerate(['Пила 25 Вт','ПИЛА 25 ВТ!','','Мойка высокого давления']):
                db.execute('INSERT INTO favorites VALUES(?,?,?,0)',(i,str(i),json.dumps(dict(subject='Товар',description=b))))
                db.execute("INSERT INTO membership VALUES(?,'mkt_personal_test')",(i,))
        with closing(sqlite3.connect(td.RADAR)) as db:
            db.executescript(ml.SCHEMA)
        app=FastAPI()
        app.include_router(tc.router)
        self.client=TestClient(app)

    def send(self,op,**kw):
        return self.client.post('/api/training',headers={'X-Kufar':'2'},json=dict(op=op,**kw))

    def test_stats_and_labels(self):
        self.assertEqual(tc.overview()['counts'],dict(pending=2,duplicate=1,empty=1))
        self.assertEqual(self.send('label',uid='3',answer={'тип':'Мойка'}).status_code,200)
        self.assertEqual(tc.overview()['counts']['ready'],1)
        self.assertEqual(tc.items(status='ready')['rows'][0]['answer'],{'тип':'Мойка'})
        self.assertEqual(self.send('label',uid='3',answer={'диаметр':16}).status_code,200)
        self.assertEqual(tc.get_label('3')['answer'],{'диаметр':'16'})
        self.assertEqual(self.send('label',uid='2',answer={'тип':'x'}).status_code,400)
        self.assertEqual(self.send('label',uid='3',answer={'пароль':'x'}).status_code,400)

    def test_json_measurements(self):
        data={'размер_шин':'205/55 R16','диск':'7J x 16 5x120 ET46','мощность':'1200 - 2400 Вт','габариты':'1200 x 2400 x 1500 мм','центр':72.6}
        self.assertEqual(self.send('label',uid='3',answer=data).status_code,200)
        expected=dict(data,центр='72.6')
        self.assertEqual(tc.get_label('3')['answer'],expected)
        for v in ['+375 (29) 123-45-67','you@example.org','123456789','@somebody','https://example.org',' ','z'*101,False,None,[],{}]:
            resp=self.send('label',uid='3',answer={'тип':'Диск','размер':v})
            self.assertEqual(resp.status_code,400)
            self.assertIn('размер',resp.json()['detail'])
        self.assertEqual(tc.get_label('3')['answer'],expected)

    def test_radar_annotation(self):
        with closing(sqlite3.connect(td.MARKET)) as db,db:
            db.execute("UPDATE membership SET profile='mkt_other' WHERE fid=3")
        self.assertNotIn('3',[r['uid'] for r in tc.items()['rows']])
        url='/api/training/label?uid=3'
        self.assertEqual(self.client.get(url).json()['answer'],{})
        data={'тип':'Мойка','модель':'K5'}
        self.assertEqual(self.send('label',uid='3',answer=data,expected={}).status_code,200)
        self.assertEqual(self.client.get(url).json()['answer'],data)
        self.assertEqual(tc.items(status='ready')['rows'][0]['answer'],data)
        self.assertEqual(self.send('label',uid='3',answer={'тип':'x'},expected={}).status_code,400)
        self.assertEqual(self.send('label',uid='2',answer={'тип':'Дрель'},expected={}).status_code,200)
        self.assertEqual(self.client.get('/api/training/label?uid=2').json()['answer'],{'тип':'Дрель'})
        for uid in ('0','404'):
            self.assertEqual(self.client.get('/api/training/label?uid='+uid).status_code,400)

    def test_settings_and_rollback(self):
        self.assertEqual(self.client.post('/api/training',json={'op':'settings'}).status_code,400)
        p=dict(td.DEFAULT,threads=2)
        self.assertEqual(self.send('settings',settings=p).status_code,200)
        self.assertEqual(tc.overview()['settings'],p)
        self.assertEqual(self.send('settings',settings=dict(p,threads=48)).status_code,400)
        for op in ('start','switch','rollback'):
            self.assertEqual(self.send(op).status_code,400)
        self.assertEqual(self.send('start',confirmed=True).status_code,400)
        params=dict(config=dict(ml.DEFAULTS,mode='eco'),confirmed=True)
        self.assertEqual(self.send('switch',adapter='../x',**params).status_code,400)
        self.assertEqual(self.send('switch',adapter='',**params).status_code,200)
        self.assertEqual(tc.runtime()['config']['mode'],'eco')
        self.assertEqual(self.send('rollback',confirmed=True).status_code,200)
        self.assertEqual(tc.runtime()['config'],ml.DEFAULTS)

    def test_snapshot(self):
        rows=[dict(status='ready',origin='manual',uid=str(i),title=str(i),body='text',answer={'тип':'x'}) for i in range(100)]
        tests={i:(str(i),'test','text','{}') for i in range(100,120)}
        (td.AI/'qwen17-pilot').mkdir()
        (td.AI/'qwen17-pilot/model.safetensors.index.json').touch()
        with patch.object(tc,'python',td.AI),patch.object(td,'dataset',return_value=(rows,tests,[],[])),patch.object(tc.threading,'Thread') as thread,td.center() as db:
            ml.put(db,'training',dict(td.DEFAULT,target=100))
            tc.launch(db)
            thread.return_value.start.assert_called_once()
            self.assertEqual(dict(db.execute('SELECT split,count(*) FROM samples GROUP BY split')),dict(pool=100,test=20))
            with self.assertRaises(tc.HTTPException):
                tc.launch(db)

    def test_interruption(self):
        with td.center() as db:
            db.execute("INSERT INTO runs VALUES('run-123456abcdef',0,'Запуск','{}','{}')")
            tc.reconcile(db)
            self.assertEqual(db.execute('SELECT state FROM runs').fetchone()[0],'Прервано')

    def test_scoring(self):
        gold=[('1','t','b','{"a":"X"}'),('2','t','b','{"b":"Y"}')]
        with patch.object(jobs,'infer',return_value=['{"a":"x"}','broken']):
            self.assertEqual(jobs.compare('demo',gold,1),dict(scores=[1,1,1],control=2,gold=2))
