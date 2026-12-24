import re
import unittest
from unittest.mock import patch
from collections import deque

import app


class SpeechEventsTest(unittest.IsolatedAsyncioTestCase):
    async def test_batches_across_filters(self):
        with patch.object(app, "speech_events", deque()), patch.object(app, "states", {}):
            app.record_new_ads("a", "Авто", 20)
            html = await app.home()
            after = int(re.search(r'data-after="(\d+)"', html)[1])
            app.record_new_ads("b", "Телефоны", 3)
            app.record_new_ads("a", "Авто", 2)
            app.record_new_ads("a", "Авто", 1)
            app.record_new_ads("test", "Тест", 99)
            app.record_new_ads("b", "Телефоны", 0)
            response = await app.status("test", limit=0, speech_after=after)
            events = response["speech"]
            self.assertEqual([(e["name"], e["count"]) for e in events],
                             [("Телефоны", 3), ("Авто", 2), ("Авто", 1)])
            again = await app.status("test", limit=0, speech_after=events[-1]["id"])
            self.assertEqual(again["speech"], [])
