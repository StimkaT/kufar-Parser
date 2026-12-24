import asyncio
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import app
import traffic


class FilterTimers(unittest.IsolatedAsyncioTestCase):
    def test_schedule(self):
        states = dict(a=dict(running=True, next_check=105),
                      b=dict(running=True, next_check=3800),
                      c=dict(running=True), d=dict(running=False, next_check=200))
        with patch.object(app, "states", states), patch.object(app,"time_ns",return_value=100_000_000_000), patch.object(traffic,"gates",{}):
            self.assertEqual(app.filter_timers(), {
                "a": dict(phase="waiting", seconds=5),
                "b": dict(phase="waiting", seconds=3700),
                "c": dict(phase="checking", seconds=0)})
            traffic.gates["search"] = SimpleNamespace(resume=160)
            self.assertEqual(app.filter_timers()["a"], dict(phase="limited",seconds=60))
            self.assertEqual(app.filter_timers()["b"]["seconds"],3700)
            states["a"].update(running=False)
            self.assertNotIn("a",app.filter_timers())

    async def test_cancelled_wait(self):
        state = dict(running=True)
        started = asyncio.Event()
        async def hold(*args):
            started.set()
            await asyncio.Event().wait()
        gate = SimpleNamespace(get=hold, resume=160)
        with patch.object(traffic,"gates",{"items":gate}), patch.object(app,"states",{"a":state,"b":dict(running=True)}), patch.object(app,"time_ns",return_value=100_000_000_000):
            token = traffic.filter_state.set(state)
            try:
                task = asyncio.create_task(traffic.get("items",None,"test"))
                await asyncio.wait_for(started.wait(),1)
                self.assertEqual(app.filter_timers()["a"],dict(phase="limited",seconds=60))
                self.assertEqual(app.filter_timers()["b"]["phase"],"checking")
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                self.assertNotIn("waiting_api",state)
            finally:
                traffic.filter_state.reset(token)
