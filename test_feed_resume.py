import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch

import app
import main
import market
import unread
import test_pagination


class FeedResume(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(market, "PATH", root / "stats.db"))
        async with market.connect() as db:
            await db.execute("CREATE TABLE membership(profile TEXT, fid INTEGER, disposition INTEGER)")
            await unread.init(db)
        self.enterContext(patch.object(main, "run", partial(
            main.run, feed_store=unread, on_batch=unread.record)))
        self.scan = test_pagination.PaginationTests().scan

    async def test_restart_after_read(self):
        state, first = await self.scan(100)
        pending = await unread.snapshot()
        await unread.viewed(unread.Viewed(ids=list(pending["phones"].values())))
        self.assertFalse(await unread.snapshot())
        cards = (await unread.restore(all_cards=True))["phones"]
        self.assertEqual(len(cards), 100)
        restart = dict(started_at=state["started_at"], ads=cards, found=len(cards))
        resumed, second = await self.scan(100, state=restart)
        self.assertEqual(len(first), 4)
        self.assertEqual(second, [0])
        self.assertEqual(resumed["found"], 100)
        self.assertFalse(await unread.snapshot())
        await unread.reset("phones")
        self.assertFalse(await unread.restore(all_cards=True))
        _, third = await self.scan(100)
        self.assertEqual(third, first)

    async def test_partial(self):
        state, _ = await self.scan(75, failures=4)
        self.assertEqual(len((await unread.restore(True))["phones"]), 30)
        recovered, pages = await self.scan(75, state=state)
        self.assertEqual(pages, [0,30,60])
        self.assertEqual(recovered["found"], 75)

    def test_progress(self):
        state = dict(running=True,progress=dict(started=100,rows=2300,pages=23))
        with patch.object(app,"states",{"a":state}), patch.object(app,"time_ns",return_value=174000000000):
            self.assertEqual(app.filter_timers()["a"], dict(
                phase="checking", seconds=0, elapsed=74, rows=2300, pages=23))
            state["next_check"] = 200
            self.assertEqual(app.filter_timers()["a"],dict(phase="waiting",seconds=26))
