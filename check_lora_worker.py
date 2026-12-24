"""Run with .ai/env. Exercise the real worker loop against a disposable database."""
import sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch,Mock
import ml_worker as w

class IsolatedWorker(unittest.TestCase):
    def test_worker(self):
        for free,limit,expected in [(9,12,'qwen3:4b'),(16,6,'qwen3:4b'),
                (5,12,'qwen3:1.7b'),(16,12,'run-ac2af1480cd3')]:
            with self.subTest(free=free,limit=limit),tempfile.TemporaryDirectory() as root:
                self.run_one(Path(root)/'temp.db',free,limit,expected)

    def run_one(self,path,free,limit,expected):
        adapter='run-ac2af1480cd3'
        with closing(sqlite3.connect(path)) as db,db:
            db.executescript(w.SCHEMA)
            w.put(db,'settings',dict(w.DEFAULTS,memory=limit))
            w.put(db,'training_adapter',adapter)
            db.execute("INSERT INTO ml_items VALUES('a','v',?,1,NULL,NULL,NULL)",
                (w.pack(dict(title='Дрель',text='1800 Вт')),))
        client=Mock()
        client.get.return_value.json.return_value=dict(models=[dict(name='qwen3:4b'),dict(name='qwen3:1.7b')])
        def running(*args):
            with closing(sqlite3.connect(path)) as db:
                return db.execute('SELECT parsed FROM ml_items').fetchone()[0] is None
        stats=Mock(total=32*2**30,available=free*2**30)
        with patch.multiple(w,DB=path,client=client,calculate=Mock(),launch=lambda:True,usage=lambda:1,
                extract=Mock(return_value={'мощность':'1800 Вт'})),patch('training_data.available',return_value=True),patch.object(
                w.psutil,'cpu_percent',return_value=0),patch.object(w.psutil,'virtual_memory',return_value=stats),patch.object(
                w.psutil,'pid_exists',side_effect=running),patch.object(w.psutil,'Process'),patch.object(
                w.Session,'predict',return_value=['{"мощность":"1800 Вт","класс":"Брендовый"}']) as predict,patch.object(
                w.time,'sleep',side_effect=lambda n:self.assertLess(n,1)):
            w.main(100)
            self.assertEqual(predict.called,adapter==expected)
            if predict.called:self.assertEqual(predict.call_args.args[2],1500)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(w.setting(db,'training_adapter'),adapter)
            self.assertEqual(db.execute('SELECT version FROM passport_source').fetchone()[0],expected)

if __name__=='__main__':unittest.main()
