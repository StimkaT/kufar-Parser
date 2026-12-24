import json
import sqlite3
import unittest

import ml_core
import model_catalog as c


class DirectoryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript(ml_core.SCHEMA+c.SCHEMA)
        self.index = c.Directory(c.SEEDS)

    def test_templates(self):
        self.assertEqual(len(c.FIELDS),23)
        for i,(category,fields) in enumerate(c.FIELDS.items()):
            item = dict(c.SEEDS[0],id=None,category=category,brand='Example',model=f'ABC{i}',
                        aliases=[f'XYZ{i}'],facts={fields[0]:'10'})
            model = c.save(self.db,item)
            out = c.Directory([model]).apply({'title':f'Example XYZ{i}'},{},{})
            self.assertEqual(out['template']['name'],category)
            self.assertEqual(out['sources'][fields[0]],'catalog')
            with self.assertRaises(ValueError):
                c.save(self.db,dict(item,model='Other'))
        for x in c.SEEDS:
            self.assertEqual(c.save(self.db,x),x)

    def test_refuse(self):
        for k in ['состояние','неисправность','комплект','износ','пробег','наработка','количество']:
            with self.assertRaises(ValueError):
                c.save(self.db,dict(c.SEEDS[0],facts={k:'нет'}))
        with self.assertRaises(ValueError):
            c.save(self.db,dict(c.SEEDS[0],url='javascript:alert(1)'))

    def test_variants(self):
        for title in ['Makita HR2470F','Makita HR2470 T','Makita HR2470/2460','Makita HR2470-1',
                      'для Makita HR2470','Makita HR2470 и Bosch GBH 4-32 DFR','HR2470',
                      'Makita HR2470 и HR2470F','Makita HR2470 PRO','Makita HR2470, HR2460',
                      'Статор Makita HR2470','не Makita HR2470']:
            self.assertFalse(self.index.apply(dict(title=title),{},{})['url'],title)
        x=c.SEEDS[0]
        self.assertFalse(c.Directory([x,dict(x,id=333)]).apply(dict(title='Makita HR2470'),{},{})['url'])
        self.assertTrue(self.index.apply(dict(title='Продам Makita HR 2470'),{},{})['url'])

    def test_priority(self):
        row=dict(title='Makita HR2470 700 Вт',ocr_confirmed={'патрон':'SDS-plus'})
        raw={'мощность':'700 Вт','тип':'перфоратор'}
        out=self.index.apply(row,raw,{'Мощность':'750 Вт','вес':''})
        self.assertEqual(out['facts']['Мощность'],'750 Вт')
        self.assertEqual(out['sources']['Мощность'],'user')
        self.assertEqual(out['sources']['патрон'],'photo')
        self.assertEqual(out['sources']['тип'],'ai')
        self.assertNotIn('вес',out['facts'])
        self.assertTrue(out['warnings'])
        self.assertNotIn('патрон',raw)
        self.assertEqual(self.index.apply(row,raw,{})['sources']['мощность'],'seller')
        self.assertFalse(self.index.apply(row,raw,{'модель':''})['url'])
        self.assertFalse(self.index.apply(row,{'модель':'HR2470T'},{})['url'])

    def test_unknown(self):
        for uid in ('1','2'):
            self.db.execute('insert into ml_items(uid,result) values(?,?)',
                            (uid,json.dumps(dict(facts={'бренд':'ABC','модель':'xyz'}))))
        self.assertEqual(c.listing(self.db)['unknown'][0]['count'],2)
        x=c.save(self.db,dict(c.SEEDS[0],id=None,brand='ABC',model='XYZ'))
        self.assertFalse(c.listing(self.db)['unknown'])
        c.save(self.db,dict(x,facts={'вес':'1 кг'}))
        cards={'1':dict(title='ABC XYZ')}
        c.enrich_cards(self.db,cards)
        self.assertEqual(cards['1']['catalogPassport']['facts']['вес'],'1 кг')

    def test_seller_before_worker(self):
        out=self.index.apply(dict(title='Makita HR2470 700 Вт'),{},{})
        self.assertEqual(out['facts']['мощность'],'700 Вт')
        self.assertEqual(out['sources']['мощность'],'seller')
        self.assertTrue(out['warnings'])

    def test_seed_edit_before_insert(self):
        c.save(self.db,c.SEEDS[0])
        x=c.save(self.db,dict(c.SEEDS[0],id=None,model='ZZZ'))
        self.assertGreater(x['id'],0)
        self.assertEqual(len(c.entries(self.db)),len(c.SEEDS)+1)
