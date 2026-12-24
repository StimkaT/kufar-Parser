import asyncio
import logging
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import main
from kufar_client import KufarClient


class PaginationTests(unittest.IsolatedAsyncioTestCase):
    async def scan(self, count, profile="phones", failures=0, state=None, times=None, period=None, total=None):
        state = state or dict(started_at=1000000000, ads=[], found=0)
        stop = asyncio.Event()
        requests = []
        rows = [dict(ad_id=str(i), subject="Test listing", list_time=1000000001)
                for i in range(count)]
        if times is not None:
            rows = [dict(ad_id=str(i), subject="Test listing", list_time=t)
                    for i, t in enumerate(times)]
        rows += [rows[0], dict(ad_id="old", list_time=999992799),
                 dict(ad_id="skip", subject="blocked", list_time=1000000001)]

        def response(request):
            nonlocal failures
            offset = int(request.url.params.get("cursor", 0))
            requests.append(offset)
            if offset == 30 and failures:
                failures -= 1
                return httpx.Response(503)
            pages = []
            if offset + 30 < len(rows):
                pages.append(dict(label="next", token=str(offset + 30)))
            return httpx.Response(200, json=dict(total=total, ads=rows[offset:offset+30],
                                                 pagination=dict(pages=pages)))

        client = KufarClient()
        await client.close()
        client.client = httpx.AsyncClient(transport=httpx.MockTransport(response))
        client.card_title = AsyncMock(return_value="Test listing")
        db = AsyncMock()
        db.has_seen.return_value = True
        config = dict(queries=[dict(profile=profile, period=period or {}, exclude_words=["blocked"])])
        async def end_cycle(waiter, **kwargs):
            waiter.close()
            stop.set()

        with (patch.object(main, "Settings", MagicMock()),
              patch.object(main, "Database", return_value=db),
              patch.object(main, "KufarClient", return_value=client),
              patch.object(main, "AIFilter"), patch.object(main, "TelegramNotifier"),
              patch.object(main, "load_config", return_value=config),
              patch.object(asyncio, "sleep", new_callable=AsyncMock),
              patch.object(asyncio, "wait_for", end_cycle),
              self.assertLogs(level=logging.INFO) as logs):
            await main.run(stop, state, profile)
        self.assertTrue(any(profile in line and "страниц" in line for line in logs.output))
        self.assertEqual(len(state["ads"]), state["found"])
        self.assertEqual(len({a["ad_id"] for a in state["ads"]}), state["found"])
        return state, requests

    async def test_minsk_history_inclusive(self):
        period = dict(mode="date", start="2026-12-10T10:00", end="2026-12-11T11:00")
        launch = "2026-12-12T00:00:00Z"
        times = ["2026-12-11T08:01:00Z"] * 30 + [
            "2026-12-11T08:00:59.999Z", "2026-12-10T07:00:00Z", "2026-12-10T06:59:59Z"]
        with patch.object(asyncio, "sleep", new_callable=AsyncMock):
            state, requests = await self.scan(len(times), times=times, period=period,
                                              state=dict(ads=[], found=0, started_at=launch))
        self.assertEqual(requests, [0, 30])
        self.assertEqual([a["ad_id"] for a in state["ads"]], ["30", "31"])
        self.assertFalse(state["running"])
        self.assertEqual(state["progress"]["rows"], 36)

    async def test_launch_and_relative(self):
        times = [1000000000, 999999999, 999999100, 999999099]
        for period, count in [(dict(mode="launch"), 1), (dict(minutes=15), 3),
                              (dict(minutes=43200), 5)]:
            state, _ = await self.scan(4, times=times, period=period)
            self.assertEqual(state["found"], count)

    async def test_incomplete_pages(self):
        state, _ = await self.scan(5, total=1000)
        self.assertIn("Неполная выдача", state["error"])

    def test_bad_periods(self):
        launch = main.parse_timestamp("2026-12-12T00:00:00Z")
        for period in (dict(minutes=0), dict(mode="date", start="bad"),
                       dict(mode="date", start="2026-12-10T10:00", end="2026-12-10T09:59")):
            with self.assertRaises(ValueError):
                main.bounds(period, launch)

    async def test_two_hours_and_followup(self):
        start = 1000000000
        times = [start - 1] * 30 + [start - 7200, start - 7201]
        state, requests = await self.scan(32, times=times)
        self.assertEqual(requests, [0, 30])
        self.assertEqual(state["found"], 31)
        self.assertEqual(state["ads"][-1]["ad_id"], "30")
        state, _ = await self.scan(33, state=state, times=times + [start + 10])
        self.assertEqual(state["found"], 32)
        self.assertEqual(state["ads"][0]["ad_id"], "32")
        restart = dict(started_at=start + 1, ads=[], found=0)
        state, _ = await self.scan(32, state=restart, times=times)
        self.assertEqual(state["found"], 30)

    async def test_manual_clear_does_not_reload_history(self):
        state = dict(started_at=1000000000, reset_at=1000000010, ads=[], found=0)
        state, _ = await self.scan(3, state=state, times=[1000000011, 1000000010, 1000000009])
        self.assertEqual([a["ad_id"] for a in state["ads"]], ["0"])

    async def test_sizes(self):
        for count in (31, 100, 500, 1001):
            with self.subTest(count=count):
                state, requests = await self.scan(count)
                self.assertEqual(state["error"], "")
                self.assertEqual(state["found"], count)
                self.assertEqual(requests, list(range(0, count+3, 30)))

    async def test_retry(self):
        state, requests = await self.scan(75, failures=1)
        self.assertEqual(requests, [0, 30, 30, 60])
        self.assertEqual(state["found"], 75)

    async def test_partial_and_recovery(self):
        state, _ = await self.scan(75, failures=4)
        self.assertTrue(state["error"])
        self.assertEqual(state["found"], 30)
        state, _ = await self.scan(75, state=state)
        self.assertEqual(state["found"], 75)
        self.assertFalse(state["error"])

    async def test_profiles(self):
        first, _ = await self.scan(31)
        second, _ = await self.scan(100, "homes")
        self.assertEqual((first["found"], second["found"]), (31, 100))
