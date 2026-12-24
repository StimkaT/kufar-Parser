import asyncio
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import app
import search_session as session


class SearchResume(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.keys = ["mkt_a"]+[f"p{i}" for i in range(19)]
        self.config = {"queries":[dict(profile=k,period={"mode":"launch"}) for k in self.keys]}
        self.calls = []
        self.pending = {}
        async def fake(event,state,profile,**hooks):
            self.calls.append(profile)
            state["next_check"] = time.time()+120
            hooks["on_schedule"]()
            await event.wait()
        for module,name,value in [
            (app,"states",{}),(app,"workers",{}),(app,"run",fake),
            (app,"LAYOUT_PATH",Path(tmp)/"data/sidebar.json"),
            (app,"load_config",lambda:self.config),(app,"save_config",lambda data:None),
            (app.favorites,"read",AsyncMock()),(app.market,"PATH",Path(tmp)/"market.sqlite3"),
            (app.traffic,"start",AsyncMock()),(app.storage_api,"monitors",lambda core:[]),
            (app.unread,"restore",AsyncMock(return_value=self.pending)),
            (app.unread,"reset",AsyncMock())]:
            self.enterContext(patch.object(module,name,value))

    def saved(self):
        with session.database(app) as db:
            return dict(db.execute("SELECT profile,due FROM active"))

    def restart(self):
        app.states.clear()
        app.workers.clear()

    async def test_seven_of_twenty(self):
        async with app.lifespan(app.app):
            for key in self.keys:
                await app.start(key)
            await asyncio.sleep(0)
            for key in self.keys[7:]:
                await app.stop(key)
            self.assertEqual(set(self.saved()),set(self.keys[:7]))
            self.assertTrue(all(due>time.time() for due in self.saved().values()))
            timers = self.saved()
            started = app.states["p0"]["started_at"]
        self.restart()
        self.pending["p0"] = [dict(ad_id="17", list_time=started)]
        async with app.lifespan(app.app):
            active = {k for k,v in app.states.items() if v["running"]}
            self.assertEqual(active,set(self.keys[:7]))
            self.assertEqual(app.states["p0"]["started_at"],started)
            self.assertEqual(app.states["p0"]["found"],1)
            self.assertEqual(min(v["next_check"] for v in app.states.values()),min(timers.values()))
            self.assertTrue(all(v["phase"]=="waiting" for v in app.filter_timers().values()))
            await asyncio.sleep(0)
            await app.stop("mkt_a")
            self.assertNotIn("mkt_a",self.saved())
            self.assertEqual(len(self.calls),20)
        self.restart()
        async with app.lifespan(app.app):
            self.assertEqual(set(app.filter_timers()),set(self.keys[1:7]))

    async def test_abrupt_exit_stagger_and_delete(self):
        for key in self.keys[:3]:
            await app.start(key)
        tasks = [w["task"] for w in app.workers.values()]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        self.restart()
        async with app.lifespan(app.app):
            due = sorted(s["next_check"] for s in app.states.values())
            self.assertEqual(len(due),3)
            self.assertGreaterEqual(due[-1]-due[0],2)
            await asyncio.sleep(.02)
            self.assertEqual(len(self.calls),1)
            await app.delete_filter("p1")
            self.assertNotIn("p1",self.saved())

    async def test_expired_unknown_and_test(self):
        start = (datetime.now(timezone.utc)-timedelta(days=2)).isoformat()
        end = (datetime.now(timezone.utc)-timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        self.config["queries"][0]["period"]["end"] = end
        for key in ["mkt_a","test","deleted"]:
            app.ensure_profile(key)
            app.states[key]["started_at"] = start
            session.remember(app,key)
        self.restart()
        async with app.lifespan(app.app):
            self.assertFalse(self.saved())
            self.assertFalse(app.workers)

    async def test_natural_completion(self):
        async with app.lifespan(app.app):
            with patch.object(app,"run",AsyncMock()):
                await app.start("p1")
                await app.workers["p1"]["task"]
                self.assertFalse(self.saved())
                self.assertFalse(app.states["p1"]["running"])
