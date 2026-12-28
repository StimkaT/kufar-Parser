import unittest
import autoquote
import retail
import time


class ModelCompletion(unittest.TestCase):
    short = 'Wortex SB7590'
    full = 'Wortex SB7590AE'

    def setUp(self):
        self.row = dict(title='Ленточная шлифмашина', text='Wortex SB 7590 AE 950 Вт',
                        retailQuery=self.short, pricing={}, identity='full', id='1')
        self.empty = dict(offers=[], at=time.time(), searchVersion=2)
        self.hit = dict(price=239, at=time.time(), offers=[dict(price=239, name='Wortex SB 7590 AE')])

    def plan(self, record, quotes):
        inputs = (None, quotes, {}, {}, dict(enabled=False, gpu=False))
        autoquote.Queue().plan(inputs, {'1':self.row}, {'1':record}, publish=False)
        return self.row['retailQuery']

    def test_literal_suffix(self):
        for short, text, expected in [
            (self.short,self.row['text'],self.full),
            ('Philips EP2231','Philips EP2231/40 LatteGo','Philips EP2231/40'),
            ('Bosch GST183','Bosch GST 183 - li','Bosch GST183-LI'),
            ('Makita DDF486','Makita DDF486Z','Makita DDF486Z')]:
            self.assertEqual(retail.complete_model(dict(text=text),short),expected)

    def test_reject_ambiguous(self):
        for text in ['Wortex SB 7590 950 Вт','Wortex SB7590 W','Bosch SB7590 AE',
                     'Wortex SB7590 AE / BE','Wortex SB7590 AE или BE',
                     'Wortex SB7590 AE, Wortex SB7590 BE', 'для Wortex SB7590 AE',
                     'Wortex SB7590 AE на запчасти','Wortex SB7590 AE Pro']:
            self.assertEqual(retail.complete_model(dict(text=text),self.short),self.short,text)
        self.assertFalse(retail.matches(self.short,'Wortex SB 7590 AE'))

    def test_manual_cache_fallback(self):
        record = dict(retailModel=self.short)
        quotes = {'q:wortex sb7590':self.empty,'q:wortex sb7590ae':self.hit}
        self.assertEqual(self.plan(record,quotes),self.full)
        self.assertEqual(self.row['valuation'],autoquote.STORE)
        self.assertEqual(record,dict(retailModel=self.short))

    def test_manual_no_evidence(self):
        self.assertEqual(self.plan(dict(retailModel=self.short),{}),self.short)

    def test_existing_price(self):
        self.assertEqual(self.plan({}, {'q:wortex sb7590':self.hit}),self.short)

    def test_incompatible_offer(self):
        self.hit['offers'][0]['name']='Wortex SB7590 BE'
        self.assertEqual(self.plan({}, {'q:wortex sb7590ae':self.hit}),self.short)

    def test_exclusions(self):
        for extra in [dict(productClass='replica'),dict(pricing={'kind':'part'}),
                      dict(pricing={'broken':True}),dict(ocr_confirmed={'Модель':'SB7590'})]:
            with self.subTest(extra=extra):
                self.setUp()
                self.row.update(extra)
                self.assertEqual(self.plan({},{}),self.short)
