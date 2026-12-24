import unittest
import resale_zone as zone
import purchase_rules as rules

class PurchaseTests(unittest.TestCase):
    def test_legacy_price_only(self):
        q = zone.normalize(dict(profile='mkt_personal_resale_1_1', resale=True, spec='1_1',
            purchase=dict(regions={}, circles={}, criteria=dict(min_price_byn=120,max_price_byn=850,
                categories=['123'], text_words=['special'], exclude_words=['bosch'], unbranded=['laser']))))
        self.assertNotIn('criteria', q['purchase'])
        card=dict(subject='Bosch laser',price_byn=100,facts=dict(private_confirmed=True))
        self.assertFalse(zone.matches_purchase(q,card))
        for price in (120,850):
            self.assertTrue(zone.matches_purchase(q,card,summary={'price':price}))
        self.assertFalse(zone.matches_market(q,card,summary={'price':851}))
        q.update(min_price_byn=None,max_price_byn=None)
        self.assertTrue(zone.matches_purchase(zone.normalize(q),card))

    def test_market_ignores_only_area_and_seller(self):
        q = zone.normalize(dict(profile='mkt_personal_resale_1_1',only_private=True,
            text_words=['laser'],exclude_words=['parts'],max_price_byn=200,
            purchase=dict(regions={'7':[]},circles={})))
        card=dict(subject='Laser',price_byn=200,facts=dict(region_code='3',trade_kind='shop'))
        self.assertTrue(zone.matches_market(q,card))
        self.assertFalse(zone.matches_purchase(q,card))
        for change in (dict(subject='Drill'),dict(description='Parts'),dict(price_byn=201)):
            self.assertFalse(zone.matches_market(q,dict(card,**change)))
        q.update(only_private=False,only_non_private=True)
        card['facts']['region_code']='7'
        self.assertTrue(zone.matches_purchase(q,card))
        self.assertTrue(zone.matches_purchase(dict(q,only_non_private=False),card))
