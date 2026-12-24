import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import ml_core as ml
import test_lora_isolation as base
import gpu_runtime as gpu
from lora_session import Session, WaitingForGPU


class LoadControls(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        path=Path(self.temp.name)
        mock=patch.multiple(gpu,AI=path,CUDA=path/'cuda',BUSY=path/'busy',waiting=lambda:False)
        mock.start()
        self.addCleanup(mock.stop)

    def test_persistence(self):
        path=Path(self.temp.name)/'test.sqlite'
        db=sqlite3.connect(path)
        db.executescript(ml.SCHEMA)
        old={k:v for k,v in ml.DEFAULTS.items() if not k.startswith('lora')}
        with patch.object(ml,'metrics',return_value={}):
            ml.control(db,dict(op='settings',settings=old))
            self.assertEqual(ml.config(db),ml.DEFAULTS)
            for n in (1,2,4,6,8):
                ml.control(db,dict(op='settings',settings=dict(old,loraDevice='gpu',loraThreads=n)))
                self.assertEqual(ml.config(db)['loraThreads'],n)
            for bad in (dict(loraThreads=True),dict(loraThreads=3),dict(loraDevice='bad')):
                with self.assertRaises(ValueError):
                    ml.control(db,dict(op='settings',settings=dict(old,**bad)))
            ml.control(db,dict(op='settings',settings=old))
        db.commit()
        db.close()
        db=sqlite3.connect(path)
        self.assertEqual(ml.config(db)['loraDevice'],'gpu')
        db.close()

    def test_wait_and_resume(self):
        s=Session()
        s.configure(dict(ml.DEFAULTS,loraDevice='gpu'))
        with patch('lora_session.enabled',return_value=True),patch.object(s,'_run',return_value=['ok']) as run:
            with patch.object(gpu,'policy',side_effect=[(False,'занят'),(True,'')]):
                with self.assertRaisesRegex(WaitingForGPU,'занят'):s.predict('a',[{}],600)
                run.assert_not_called()
                self.assertEqual(s.predict('a',[{}],600),['ok'])
                self.assertEqual(run.call_args.args[-1],'GPU')
            s.configure(dict(ml.DEFAULTS,loraDevice='cpu',loraThreads=2))
            s.predict('a',[{}],600)
            self.assertEqual(run.call_args.args[-1],'CPU')
            self.assertEqual(s.threads,2)

    def test_cuda_error(self):
        s=Session()
        s.configure(dict(ml.DEFAULTS,loraDevice='gpu'))
        with patch.object(gpu,'policy',return_value=(True,'')),patch.object(s,'_run',side_effect=RuntimeError) as run:
            with self.assertRaisesRegex(WaitingForGPU,'Ошибка GPU'):s.predict('a',[{}],600)
            self.assertEqual(run.call_count,1)
            self.assertFalse(gpu.BUSY.exists())

    def test_change_between_groups(self):
        case=base.IsolationTest('test_timeout')
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.session=Session()
        def finish(*args):
            self.assertEqual(args[-1],'CPU')
            ml.put(case.db,'settings',dict(memory=12,loraDevice='gpu',loraThreads=2))
            case.db.commit()
            return [case.ok,case.ok]
        with patch.object(case.session,'_run',side_effect=finish) as run:
            with self.assertRaises(WaitingForGPU):case.process(case.entries)
            self.assertEqual(run.call_count,1)
            self.assertEqual(case.session.threads,2)
        self.assertEqual({x[0] for x in case.db.execute('select uid from passport_source')},{'a','b'})
        for table in ('parse_retry','lora_attempts'):
            self.assertEqual(case.db.execute('select count(*) from '+table).fetchone()[0],0)
