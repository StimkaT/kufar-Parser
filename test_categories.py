import unittest
import httpx
from category_filter import CODES, SECTIONS, RESOLVED
from kufar_client import KufarClient


class CategoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = KufarClient()
        await self.client.close()
        self.requests = []

        def respond(request):
            self.requests.append(request.url)
            if request.url.host == "www.kufar.by":
                return httpx.Response(200, text='<script id="__NEXT_DATA__">{"query":{"rgn":"7","cat":"15010","katc":"45"}}</script>')
            return httpx.Response(200, json={"ads": []})

        self.client.client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        self.addAsyncCleanup(self.client.close)
        self.addCleanup(RESOLVED.clear)

    async def test_sections(self):
        self.assertEqual(len(SECTIONS), 22)
        for section in SECTIONS:
            name = section["name"]
            await self.client.search(dict(section=name, category="", subcategory=""))
            params = self.requests[-1].params
            self.assertNotIn("query", params)
            self.assertEqual(set(params["cat"].removeprefix("v.or:").split(",")), set(CODES[name].values()))
            labels = [i["name"] for i in section["subcategories"]]
            self.assertEqual(len(labels), len(set(labels)))

    async def test_auto(self):
        await self.client.search(dict(section="Авто и запчасти"))
        params = self.requests[-1].params
        self.assertTrue(params["cat"].startswith("v.or:"))
        self.assertIn("2010", params["cat"])
        self.assertIn("2040", params["cat"])
        self.assertNotIn("query", params)

    async def test_text_and_filters(self):
        await self.client.search(dict(section="Авто и запчасти", subcategory="Легковые авто",
                                      region="5", query_text=" Citroen ", min_price_byn=10))
        params = self.requests[-1].params
        self.assertEqual((params["cat"], params["query"], params["rgn"]), ("2010", "Citroen", "5"))
        self.assertTrue(params["prc"].startswith("r:1000,"))

    async def test_nested(self):
        q = dict(section="Бытовая техника", subcategory="Аэрогриль")
        await self.client.search(q)
        await self.client.search(q)
        self.assertEqual(len(self.requests), 3)
        params = self.requests[-1].params
        self.assertEqual((params["cat"], params["katc"]), ("15010", "45"))
        self.assertNotIn("rgn", params)
        self.assertNotIn("query", params)

    async def test_manual(self):
        await self.client.search(dict(section="Авто и запчасти", category="2040"))
        self.assertEqual(self.requests[-1].params["cat"], "2040")
        await self.client.search({})
        self.assertNotIn("cat", self.requests[-1].params)

    async def test_unknown(self):
        with self.assertRaises(ValueError):
            await self.client.search(dict(section="Авто и запчасти", subcategory="unknown"))
