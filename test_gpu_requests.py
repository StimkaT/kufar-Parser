import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import gpu_runtime as gpu


class Reservations(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/"torch").mkdir()
        env = patch.multiple(gpu, AI=self.root, CUDA=self.root, BUSY=self.root/"busy",
                             RENEW_SECONDS=.01, sample=lambda:dict(free=5000, gpu=8))
        env.start()
        self.addCleanup(env.stop)

    async def released(self):
        self.assertFalse(any(t.get_name()=="gpu-renew" for t in asyncio.all_tasks()))
        await asyncio.sleep(.035)
        self.assertEqual(list(self.root.glob("*.request")), [])
        self.assertTrue(gpu.policy(False, True, 0)[0])

    async def test_errors_and_batch(self):
        for error in [None, RuntimeError("HTTP 500"), ValueError("JSON"), TimeoutError()]:
            try:
                async with gpu.request(True, "vision"):
                    async with gpu.request():
                        await asyncio.sleep(.025)
                        owners = list(gpu.reservations())
                        self.assertEqual(len(owners), 1)
                        self.assertEqual(owners[0]["pid"], os.getpid())
                        self.assertEqual(owners[0]["model"], "vision")
                        self.assertFalse(gpu.policy(False, True, 0)[0])
                        if error:
                            raise error
                    self.assertTrue(gpu.waiting())
            except (RuntimeError, ValueError, TimeoutError) as exc:
                self.assertIs(exc, error)
            await self.released()

    async def test_timeout(self):
        gpu.BUSY.touch()
        with patch.object(gpu, "WAIT_SECONDS", -1), self.assertRaises(TimeoutError):
            async with gpu.request():
                self.fail()
        await self.released()

    async def test_cancel_and_independent_child(self):
        ready = asyncio.Event()
        async def child():
            async with gpu.request():
                ready.set()
                await asyncio.Event().wait()
        async with gpu.request():
            task = asyncio.create_task(child())
            await asyncio.wait_for(ready.wait(), 1)
            self.assertEqual(len(list(gpu.reservations())), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(len(list(gpu.reservations())), 1)
        await self.released()

    async def test_stale_and_legacy(self):
        legacy = self.root/"vision-old.request"
        legacy.touch()
        self.assertTrue(gpu.waiting())
        old = time.time()-421
        os.utime(legacy,(old,old))
        self.assertFalse(gpu.waiting())
        self.assertFalse(legacy.exists())

    async def test_no_recreation(self):
        async with gpu.request():
            next(self.root.glob("*.request")).unlink()
            await asyncio.sleep(.035)
            self.assertFalse(gpu.waiting())
        await self.released()

    async def test_dead_process(self):
        import subprocess, sys
        pid = subprocess.Popen([sys.executable, "-c", "pass"])
        pid.wait()
        token = self.root/"vision-dead.request"
        token.write_text(gpu.json.dumps(dict(pid=pid.pid,start=time.time())))
        try:
            import psutil
        except ImportError:
            self.assertTrue(gpu.waiting())
        else:
            self.assertFalse(gpu.waiting())
            self.assertFalse(token.exists())
