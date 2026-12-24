import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
import app


class FolderFeedTest(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app.app)
        self.layout = {"groups": [["a", "b"], [], ["c"]], "selected": 0}
        self.states = {}
        self.enterContext(patch.object(app, "states", self.states))
        for key, ids in [("a", range(1, 52)), ("b", [51, 52]), ("c", [70])]:
            self.states[key] = dict(running=True, found=len(ids), ads=[
                {"ad_id": str(i), "list_time": 1700000000 + i} for i in ids])

    def page(self, **params):
        response = self.client.post("/api/status", params=params, json=self.layout)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_pages(self):
        first = self.page()
        self.assertEqual(first["folder_counts"], [52, 0, 1])
        self.assertEqual(first["ads"][1]["sources"], ["a", "b"])
        self.assertNotIn("sources", self.states["a"]["ads"][-1])
        second = self.page(offset=40, known=52, generation=first["generation"])
        self.assertEqual([int(a["ad_id"]) for a in first["ads"] + second["ads"]],
                         list(range(52, 0, -1)))
        self.assertEqual(len(second["ads"]), 12)

    def test_duplicate_arrives(self):
        first = self.page()
        query = dict(offset=52, limit=0, known=52, generation=first["generation"])
        self.assertEqual(self.page(**query)["ads"], [])
        self.states["b"]["ads"].append(self.states["a"]["ads"][-2])
        result = self.page(**query)
        self.assertEqual(len(result["ads"]), 52)
        self.assertEqual(result["ads"][2]["sources"], ["a", "b"])

    def test_switch(self):
        self.layout["selected"] = 1
        self.assertEqual(self.page()["found"], 0)
        self.layout["selected"] = -1
        self.assertEqual(self.page(profile="a")["found"], 51)
        self.assertTrue(all(state["running"] for state in self.states.values()))

