from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from copy import deepcopy

import app
from category_filter import search_scopes, CODES, ITEMS
from main import recent_ads
from resale import AREAS


async def expand(**kwargs):
    return [scope async for scope in search_scopes(None, kwargs)]


class MultiselectTest(IsolatedAsyncioTestCase):
    async def test_independent_regions(self):
        scopes = await expand(locations={"7": [], "5": ["94","144"], "1": ["10"]})
        self.assertEqual([(s["region"], s["area"]) for s in scopes],
                         [("7", []), ("5", ["v.or:94,144"]), ("1", ["10"])])
        self.assertEqual((await expand())[0]["area"], [])

    async def test_existing(self):
        choices = await expand(region="minsk_plus")
        self.assertEqual(choices[0]["region"], "7")
        self.assertEqual(choices[1]["area"], ["v.or:" + ",".join(sorted(AREAS))])
        single = await expand(region="5", area=["144"], category="1010")
        self.assertEqual(single[0]["category"], "1010")
        self.assertEqual(single[0]["area"], ["144"])

    async def test_category_params_stay_local(self):
        scopes = await expand(categories={"Недвижимость":["Квартиры в новых домах"],
                                          "Мебель":[]}, locations={"7":[],"5":["94"]})
        self.assertEqual(len(scopes), 4)
        for scope in scopes:
            if scope["category"] == "1010":
                self.assertEqual(scope["category_params"]["nwbl"], "1")
            else:
                self.assertEqual(scope["category_params"], {})
                self.assertEqual(set(scope["category"][5:].split(",")), set(CODES["Мебель"].values()))

    async def test_all_children(self):
        root = "Авто и запчасти"
        all_names = [name for section,name in ITEMS if section == root]
        one = await expand(categories={root:all_names})
        self.assertEqual(one[0]["category"], (await expand(categories={root:[]}))[0]["category"])

    async def test_no_duplicates(self):
        class Fake:
            async def pages(self, query, size):
                yield [SimpleNamespace(ad_id=k,list_time="1700000000") for k in ["42",query["region"]]]
        result = [ad.ad_id async for ad in recent_ads(Fake(), {"locations":{"7":[],"5":[]}},
                  10, datetime.fromtimestamp(100, timezone.utc), {"rows":0,"pages":0})]
        self.assertEqual(result, ["42","7","5"])

    async def test_save(self):
        data = {"queries":[]}
        with patch.object(app,"load_config",lambda:deepcopy(data)), patch.object(app,"save_config",data.update), patch.dict(app.states):
            model = app.FilterRequest(name="Проверка", locations={"7":[],"5":["144"]},
                                      categories={"Мебель":[],"Услуги":[]})
            await app.save_filter(model)
            query = (await app.list_filters())[0]
            self.assertEqual(query["locations"],{})
            self.assertEqual(query["purchase"],{"regions":{"7":[]},"circles":{"5:144":30,"uruchye":30}})
            self.assertTrue(query["only_private"])
            self.assertEqual(query["categories"],model.categories)
