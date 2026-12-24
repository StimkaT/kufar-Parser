import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock

from fastapi.testclient import TestClient
import app
import favorites


class FavoriteTests(unittest.TestCase):
    def setUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "saved.sqlite3"
        self.enterContext(patch.object(favorites, "PATH", path))
        self.enterContext(patch.dict(app.states, clear=True))
        self.enterContext(patch.object(favorites, "download", AsyncMock(return_value=(b"photo", "image/jpeg"))))
        self.card = dict(ad_id="42", subject="Лот", price_byn=50, area_name="Минск",
                         image_url="https://rms.kufar.by/item", list_time="2026-12-01")
        for key in ["a","b"]:
            app.ensure_profile(key)
            app.states[key].update(ads=[self.card.copy()],found=1)
        self.client = TestClient(app.app)

    def save(self):
        response = self.client.put("/api/favorites/42",json={"source":"Каталог → Фильтр"})
        self.assertEqual(response.status_code,200)
        return response.json()["version"]

    def test_photo_redirect_hosts(self):
        import asyncio
        import httpx
        for url in ("https://rms.kufar.by/a", "https://rms3.kufar.by/b"):
            asyncio.run(favorites.check_photo_host(httpx.Request("GET", url)))
        for url in ("http://rms.kufar.by/a", "https://rms3.kufar.by.example.org/",
                    "https://rms3.kufar.by:8080/", "https://127.0.0.1/"):
            with self.assertRaises(httpx.InvalidURL):
                asyncio.run(favorites.check_photo_host(httpx.Request("GET", url)))

    def feed(self):
        return self.client.post("/api/status",json={"favorites":True,"groups":[]}).json()

    def test_persistent_snapshot(self):
        first = self.save()
        self.assertEqual(self.save(),first)
        app.states.clear()
        self.client = TestClient(app.app)
        feed = self.feed()
        self.assertEqual(feed["found"],1)
        card = feed["ads"][0]
        self.assertEqual(card["saved_source"],"Каталог → Фильтр")
        self.assertEqual(card["price_byn"],50)
        self.assertEqual(self.client.get(card["image_url"]).content,b"photo")
        self.assertEqual(feed["favorite_versions"],{"42":first})

    def test_remove_and_stale_request(self):
        v = self.save()
        url = "/api/favorites/42?version=" + v
        self.assertTrue(self.client.delete(url).is_success)
        self.assertEqual(self.feed()["found"],0)
        self.assertEqual(app.states["a"]["ads"][0],self.card)
        self.assertNotEqual(v,self.save())
        self.client.delete(url)
        self.assertEqual(self.feed()["found"],1)

    def test_unavailable_card(self):
        self.assertEqual(self.client.put("/api/favorites/99",json={}).status_code,404)
        self.assertEqual(self.feed()["found"],0)

