import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import gpu_runtime as gpu
import device_stats as stats
from lora_session import Session
from lora_int8 import ADAPTER

class DeviceTests(unittest.TestCase):
    def test_photo_batch_priority_and_release(self):
        import autoquote
        queue=autoquote.Queue()
        queue.jobs={'v:'+str(i):(i,None,str(i),None,{},False) for i in range(6)}
        (gpu.AI/'lora-active').touch()
        seen=[]
        async def process(k,task):
            self.assertTrue(gpu.waiting())
            seen.append(k)
        async def pause(seconds):
            if seconds==120:
                self.assertFalse(gpu.waiting())
                raise asyncio.CancelledError
            if seconds!=4:await asyncio.Event().wait()
        queue.process=process
        with patch.object(asyncio,'sleep',side_effect=pause):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(asyncio.wait_for(queue.run(),2))
        self.assertEqual(seen,['v:5','v:4','v:3','v:2'])
        self.assertEqual(len(queue.jobs),2)


    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root/'cuda/torch').mkdir(parents=True)
        runtime = patch.multiple(gpu, AI=root, CUDA=root/'cuda', BUSY=root/'busy',
                                 sample=Mock(return_value={'free':4500, 'gpu':0}))
        runtime.start()
        self.addCleanup(runtime.stop)

    def test_thresholds(self):
        for free,load,active,expected in [(4096,0,False,True),(4095,0,False,False),
                                          (900,99,True,True),(419,0,True,False),
                                          (4900,90,False,False)]:
            gpu.sample.return_value=dict(free=free,gpu=load)
            self.assertEqual(gpu.policy(active,True,0)[0],expected)
        gpu.sample.return_value={}
        self.assertFalse(gpu.policy(False,True,0)[0])

    def test_cpu_rollback(self):
        self.assertFalse(gpu.policy(False,False,0)[0])
        (gpu.AI/'cpu-only.flag').touch()
        self.assertFalse(gpu.policy(True,True,0)[0])

    def test_cuda_failure_replays_same_input(self):
        session=Session()
        rows=[{'title':'test','text':'one'}]
        mem=Mock()
        mem.virtual_memory.return_value.available=12*2**30
        with patch.dict('sys.modules',psutil=mem), patch.object(session,'_run',
                side_effect=[RuntimeError('CUDA OOM'),['{}'],['{}']]) as run:
            self.assertEqual(session.predict(ADAPTER,rows,600),['{}'])
            session.predict(ADAPTER,rows,600)
            self.assertEqual([x.args[-1] for x in run.call_args_list],['GPU','CPU','CPU'])
            self.assertTrue(all(x.args[1] is rows for x in run.call_args_list))
            self.assertFalse(gpu.BUSY.exists())

    def test_guard_does_not_restart_cpu(self):
        with patch.object(Session,'_run',side_effect=MemoryError) as run:
            with self.assertRaises(MemoryError):
                Session().predict(ADAPTER,[{}],600)
            self.assertEqual(run.call_count,1)
            self.assertFalse(gpu.BUSY.exists())

    def test_photo_tokens(self):
        async def check():
            async with gpu.request():
                async with gpu.request():
                    self.assertFalse(gpu.policy(False,True,0)[0])
                self.assertTrue(gpu.waiting())
            self.assertFalse(gpu.waiting())
        asyncio.run(check())

    def test_distinct_saves(self):
        with patch.object(stats,'events',stats.collections.deque()),patch.object(stats.time,'monotonic',return_value=4000):
            stats.events.extend([(0,'old'),(1000,'a'),(3100,'b')])
            stats.saved('c')
            stats.saved('c')
            self.assertEqual(stats.report()['counts'],{'15':1,'60':3})
