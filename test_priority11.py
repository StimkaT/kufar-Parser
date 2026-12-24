import unittest
from unittest.mock import Mock,patch
import test_lora_isolation as base
import device_stats as stats
import gpu_runtime as gpu
import tempfile
from pathlib import Path


class PriorityTests(unittest.TestCase):
    def setUp(self):
        base.IsolationTest.setUp(self)
        for ctx in (patch('training_data.available',return_value=True),
                    patch.object(self.w,'usage',return_value=1),
                    patch.object(self.w.psutil,'virtual_memory',return_value=Mock(available=14*2**30))):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.session.predict.side_effect=lambda name,rows,*a,**kw:['bad']*len(rows)

    def batch(self,entries,flush=False):
        return self.w.scheduled_batch(self.db,self.session,'a',entries,12,lambda:True,[],flush)

    def ready(self):
        return self.w.reserve_group(self.db,0,'a')

    def test_batch_across_turns(self):
        with patch.object(self.w,'call',return_value={'response':self.ok}) as api:
            self.assertEqual(self.batch(self.entries[:2]),(0,True))
            self.assertFalse(self.ready())
            self.batch(self.entries[2:])
            api.assert_not_called()
            self.session.predict.reset_mock()
            self.assertEqual(self.batch(self.ready(),True),(3,True))
            self.session.predict.assert_not_called()
            self.assertEqual([x.kwargs['keep_alive'] for x in api.call_args_list],['10s']*3+[0])
            self.assertFalse(self.ready())

    def test_due_error_and_unload(self):
        self.batch(self.entries[:1])
        self.assertFalse(self.ready())
        self.db.execute('update parse_retry set due=0')
        self.db.commit()
        with patch.object(self.w,'reserve',side_effect=ValueError),patch.object(self.w,'call') as api:
            self.assertEqual(self.batch(self.ready(),True),(0,True))
            api.assert_called_once_with('generate',model='qwen3:4b',stream=False,keep_alive=0)
        self.assertFalse(self.ready())

    def test_changed_input(self):
        self.batch(self.entries[:1])
        self.db.execute('update parse_retry set due=0')
        self.db.execute("update ml_items set fingerprint='new'")
        self.assertFalse(self.ready())

    def test_device_timing(self):
        with patch.dict(stats.timings):
            before=stats.report()['timings']
            stats.generation('CPU',3,dict(generation=33,load=2,stopped=[1]))
            now=stats.report()['timings']
            self.assertEqual(before['GPU'],now['GPU'])
            self.assertEqual(now['CPU']['seconds']-before['CPU']['seconds'],33)
            self.assertEqual(now['CPU']['stopped']-before['CPU']['stopped'],1)

    def test_cpu_cutoff(self):
        from training_jobs import group_timeout
        self.assertFalse(group_timeout(90,93))
        self.assertFalse(group_timeout(74,110))
        self.assertTrue(group_timeout(75,96))
        self.assertTrue(group_timeout(120,50))

    def test_ready_reserve_without_lora_startup(self):
        self.batch(self.entries)
        self.session.ready.reset_mock()
        with patch.object(self.w.psutil,'virtual_memory',return_value=Mock(available=6*2**30)),patch.object(self.w,'call',return_value={'response':self.ok}):
            self.assertEqual(self.batch(self.ready(),True),(3,True))
        self.session.ready.assert_not_called()

    def test_emergency_batch_unloads_once(self):
        with patch.object(self.w,'extract',return_value={}) as infer,patch.object(self.w,'call') as api,patch.object(self.w,'check_unloaded') as verify:
            with self.w.text_batch('a') as run:
                for _ in range(3):run({},'qwen3:4b',{})
                api.assert_not_called()
            self.assertEqual(infer.call_count,3)
            api.assert_called_once_with('generate',model='qwen3:4b',stream=False,keep_alive=0)
            verify.assert_called_once_with()

    def test_saved_device_only_after_commit(self):
        self.session.previous='GPU'
        self.session.predict.side_effect=lambda n,rows,*a,**kw:[self.ok]*len(rows)
        with patch.object(stats,'saved') as notify:
            self.assertEqual(self.batch(self.entries[:1]),(1,False))
            notify.assert_called_once_with('a','GPU')

    def test_reserve_survives_restart(self):
        import sqlite3
        self.batch(self.entries[:1])
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'restart.db'
            dest=sqlite3.connect(path)
            self.db.backup(dest)
            dest.close()
            reopened=sqlite3.connect(path)
            try:
                with patch.object(self.w.time,'time',return_value=10**11):
                    self.assertEqual(self.w.reserve_group(reopened,0,'a'),self.entries[:1])
            finally:
                reopened.close()

    def test_slow_sibling_alone(self):
        self.session.predict.side_effect=[[self.ok,''],[self.ok],[self.ok]]
        self.assertEqual(self.batch(self.entries),(3,False))
        self.assertEqual([len(c.args[1]) for c in self.session.predict.call_args_list],[2,1,1])
        self.assertEqual(self.session.predict.call_args.args[2],600)
        self.assertEqual(self.session.predict.call_args.args[1][0]['text'],'описание '*2)

    def test_second_check(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)
            (p/'torch').mkdir()
            ok=dict(free=4500,gpu=4)
            with patch.multiple(gpu,AI=p,CUDA=p,waiting=lambda:False,
                                sample=Mock(side_effect=[ok,{},ok,ok])):
                self.assertFalse(gpu.policy(False,True,1)[0])
                self.assertTrue(gpu.policy(False,True,1)[0])


class Coordination(unittest.IsolatedAsyncioTestCase):
    async def test_reserve_excludes_photo(self):
        import asyncio
        with tempfile.TemporaryDirectory() as root:
            p=Path(root)
            with patch.multiple(gpu,AI=p,CUDA=p,BUSY=p/'busy'):
                with gpu.reserve_lock():
                    self.assertTrue(gpu.reserve_busy())
                    with patch.object(gpu,'WAIT_SECONDS',-1),self.assertRaises(TimeoutError):
                        async with gpu.request(True,'vision'):
                            self.fail('simultaneous GPU use')
                self.assertFalse(gpu.reserve_busy())
                async with gpu.request(True,'vision'):
                    self.assertTrue(gpu.waiting())
                self.assertFalse(gpu.waiting())

