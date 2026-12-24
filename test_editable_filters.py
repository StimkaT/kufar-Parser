import asyncio
import unittest
from unittest.mock import patch
from copy import deepcopy
import app,config,resale_zone as zone,purchase_rules as rules
from category_filter import search_scopes
import test_filter_transfer

class FilterEditing(unittest.TestCase):
    def test_roundtrip(self):
        fixture=test_filter_transfer.TransferTests("test_roundtrip")
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        name="mkt_personal_resale_1_5"
        q=dict(profile=name, name="Виброплиты",resale=True,spec="1_5",interval_seconds=300,
               period={"mode":"relative","minutes":86400},category="14180",category_params={"req":"3"})
        data=config.load_config()
        data["queries"].append(q)
        config.save_config(data)
        saved=config.load_config()["queries"][-1]
        async def scopes():
            return [x["category"] async for x in search_scopes(None,saved)]
        self.assertEqual(asyncio.run(scopes()),["v.or:14010,14180"])
        self.assertEqual(saved["max_price_byn"],2000)
        edited=deepcopy(saved)
        edited.update(max_price_byn=None,min_price_byn=410,text_words=["плита"],exclude_words=[])
        with patch.object(app.retention,"apply",side_effect=lambda profile,old,new,save: save()):
            r=fixture.client.post("/api/filters",json=edited)
            self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(config.load_config()["queries"][-1]["purchase"],edited["purchase"])
        export=fixture.export("filter",name)
        r=fixture.upload(export)
        self.assertEqual(r.status_code,200,r.text)
        copy=config.load_config()["queries"][-1]
        self.assertNotEqual(copy["profile"],name)
        self.assertEqual(copy["purchase"],edited["purchase"])
        self.assertEqual(copy["period"],edited["period"])
        self.assertIsNone(copy["max_price_byn"])

    def test_partial_bounds(self):
        q=zone.normalize(dict(profile="mkt_personal_resale_1_5",resale=True,spec="1_5"))
        crit=q
        crit.update(min_price_byn=None,max_price_byn=1200)
        def allowed(price):
            return rules.matches(zone.normalize(q),{}, {},{},price)
        self.assertTrue(allowed(100))
        self.assertFalse(allowed(1201))
        crit.update(min_price_byn=500,max_price_byn=None)
        self.assertTrue(allowed(9900))
        self.assertFalse(allowed(499))
        crit.update(min_price_byn=None)
        self.assertTrue(allowed(None))
        self.assertNotIn('criteria',q['purchase'])
