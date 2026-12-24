import json
import sqlite3
import unittest
from unittest.mock import patch

import catalog_auto as a
import brand_registry as reg
import catalog_sources as src
import model_catalog as c
import ml_core


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.db=db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(a.SCHEMA+c.SCHEMA+ml_core.SCHEMA)
        for i,b in enumerate(['Example','Макита','Makita']):
            db.execute('INSERT INTO ml_items(uid,body,result) VALUES(?,?,?)',
                       (str(i),json.dumps(dict(title='Перфоратор '+b+' HR2470')),
                        json.dumps(dict(facts={'бренд':b,'модель':'HR2470'}))))
        db.commit()
        a.sync(db)
        with db:
            a.configure(db,{'enabled':True})
        self.cfg=dict(key='example',site='https://example.com/',verified=True,
                      feed='https://example.com/products',enabled=True,aliases=['Пример'])
        self.product={'@type':'Product','brand':'Example','model':'XA999','category':'Электроинструмент',
                      'additionalProperty':[dict(name='мощность',value=900,unitText='Вт'),
                                            dict(name='состояние',value='новое')]}

    def run_feed(self):
        with self.db:
            reg.edit(self.db,self.cfg)
            self.db.execute("UPDATE factory_brands SET due=9999999999 WHERE key!='example'")
            job,_=reg.reserve(self.db,a.options(self.db),a.time.time())
        with patch.object(src,'download',return_value=json.dumps([self.product]).encode()):
            return reg.process(self.db,job,a)

    def test_import(self):
        self.assertEqual(self.run_feed(),'added')
        self.run_feed()
        items=c.entries(self.db)
        self.assertEqual(len(items),251)
        self.assertEqual(items[-1]['facts'],{'мощность':'900 Вт'})
        self.assertTrue(self.db.execute("SELECT stamp FROM factory_proof").fetchone()[0])
        self.assertTrue(c.Directory(items,c.aliases(self.db)).match('пример xa999',{}))
        with self.assertRaises(ValueError):
            c.save(self.db,dict(items[-1],id=None,brand='Пример'))

    def test_safety(self):
        for changes in [dict(verified=False),dict(feed='https://example.com.fake.com/data'),
                        dict(aliases=['Бош']),dict(site='http://example.com/')]:
            with self.assertRaises(ValueError):
                reg.edit(self.db,{**self.cfg,**changes})
        self.product['additionalProperty'][0]['unitText']='бар'
        self.run_feed()
        self.assertEqual(len(c.entries(self.db)),250)

    def test_discovery(self):
        brands={x['key']:x for x in reg.records(self.db)}
        self.assertEqual(brands['makita']['hits'],2)
        self.assertEqual(brands['example']['unknown'],1)
        self.assertEqual(len(c.FIELDS),23)
        with patch.object(src,'download',side_effect=[
                b'{"search":[{"id":"Q123","label":"Example"}]}',
                b'{"entities":{"Q123":{"claims":{"P856":[{"mainsnak":{"datavalue":{"value":"https://example.com/"}}}]}}}}']):
            self.assertEqual(reg.discover('example'),'https://example.com/')
        self.assertFalse(brands['example']['site'])

    def test_disable(self):
        with self.db:
            reg.edit(self.db,self.cfg)
            job=dict(brand='example',token='old',source='feed',cfg=self.cfg)
            self.db.execute("UPDATE factory_brands SET token='old' WHERE key='example'")
            reg.edit(self.db,dict(self.cfg,enabled=False))
        with patch.object(src,'download',return_value=json.dumps([self.product]).encode()):
            self.assertIsNone(reg.process(self.db,job,a))
        self.assertEqual(len(c.entries(self.db)),250)
