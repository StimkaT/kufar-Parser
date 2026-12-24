import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import catalog_auto as a
import catalog_sources as src
import model_catalog as c
import ml_core


class AutoTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'test.db'
        self.db=sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript(a.SCHEMA+c.SCHEMA+ml_core.SCHEMA)
        self.row(1)
        self.row(2)
        self.row(3,'HR4501C')
        self.row(4,'HR2470')
        a.sync(self.db)
        self.doc=src.evidence('https://makita.in/product/lh1201fl/',{'мощность':'1650 Вт'},True,'manufacturer')
        with self.db:a.configure(self.db,{'enabled':True})

    def row(self,i,model='LH1201FL',suffix=''):
        title=('Перфоратор ' if model.startswith('HR') else 'Торцовочная пила ')+'Makita '+model+suffix
        self.db.execute('INSERT INTO ml_items(uid,body,result) VALUES(?,?,?)',
                        (str(i),json.dumps(dict(title=title)),json.dumps(dict(facts={'бренд':'Makita','модель':model}))))
        self.db.commit()

    def take(self):
        job,opts=a.claim(self.db)
        self.assertEqual(job['model'],'lh1201fl')
        return job

    def test_priority_dedup_persistence(self):
        self.assertEqual(a.sync(self.db),2)
        job=self.take()
        with sqlite3.connect(self.path) as second:
            self.assertIsNone(a.claim(second))
            second.execute('UPDATE factory_config SET next_run=0')
            second.execute('UPDATE factory_queue SET due=0')
        second.close()
        new=self.take()
        self.assertNotEqual(job['token'],new['token'])
        self.assertIsNone(a.finish(self.db,job,[self.doc],[]))
        self.assertEqual(a.finish(self.db,new,[self.doc],[]),'added')
        self.assertEqual(a.sync(self.db),1)
        self.assertEqual(len(c.entries(self.db)),len(c.SEEDS)+1)
        item=c.entries(self.db)[-1]
        self.assertTrue(item['verifiedAt'])
        self.assertEqual(item['fieldUrls']['мощность'],self.doc['url'])
        rows={'1':dict(title='Торцовочная пила Makita LH1201FL')}
        c.enrich_cards(self.db,rows)
        self.assertEqual(rows['1']['catalogPassport']['facts']['мощность'],'1650 Вт')

    def test_conflict(self):
        self.assertEqual(a.finish(self.db,self.take(),[self.doc,dict(self.doc,facts={'мощность':'1600 Вт'})],[]),'conflict')
        self.assertEqual(len(c.entries(self.db)),len(c.SEEDS))
        self.assertEqual(a.status(self.db)['history'][0]['state'],'conflict')

    def test_review(self):
        self.assertEqual(a.finish(self.db,self.take(),[dict(self.doc,auto=False)],[]),'review')
        self.assertEqual(len(c.entries(self.db)),len(c.SEEDS))

    def test_errors(self):
        self.assertEqual(a.finish(self.db,self.take(),[self.doc],['TimeoutError']),'retry')
        self.assertGreater(a.status(self.db)['jobs'][0]['due'],0)
        self.assertEqual(len(c.entries(self.db)),len(c.SEEDS))

    def test_not_found(self):
        self.assertEqual(a.finish(self.db,self.take(),[],[]),'missing')
        self.assertEqual(len(c.entries(self.db)),len(c.SEEDS))

    def test_stop(self):
        job=self.take()
        with self.db:a.configure(self.db,{'enabled':False})
        self.assertIsNone(a.finish(self.db,job,[self.doc],[]))
        self.assertIsNone(a.claim(self.db))

    def test_manual(self):
        job=self.take()
        with self.db:
            item=c.save(self.db,dict(brand='Makita',model=job['model'],category=job['category'],
                                     facts={'мощность':'1500 Вт'},url=self.doc['url']))
            a.manual(self.db,item)
        self.assertIsNone(a.finish(self.db,job,[self.doc],[]))
        self.assertEqual(c.entries(self.db)[-1]['facts']['мощность'],'1500 Вт')

    def test_suffix(self):
        self.row(5,'HR1234','F')
        a.sync(self.db)
        self.assertEqual(next(x for x in a.status(self.db)['jobs'] if x['model']=='hr1234')['state'],'review')
        self.assertFalse(src.makita(self.take(),self.doc['url'],
                        b'<title>LH1201FLX - Welcome To Makita</title>Continuous rating input: 1700W'))

    def test_real_format(self):
        with patch.object(src,'download',return_value=b'<title>LH1201FL - Welcome To Makita</title> Continuous Rating Input: 1,650W '):
            self.assertEqual(a.step(self.db),'added')

    def test_dealer(self):
        job=self.take()
        with patch.object(src,'download',return_value=json.dumps({**job,'facts':{'мощность':'1650 Вт','комплект':'да'}},ensure_ascii=False).encode()):
            docs=src.extra(job,'https://example.org','dealer',src.DEFAULTS)
            self.assertEqual(docs[0]['facts'],{'мощность':'1650 Вт'})
            self.assertFalse(docs[0]['auto'])

    def test_pdf(self):
        with patch.object(src,'stihl_pages',return_value=['']*125+['FS 56 C-E 4144 200 0196 27.2 0.8 / 1.1','']):
            self.assertEqual(src.stihl(dict(model='fs56c-e',category='Техника для покоса'))[0]['facts'],{'мощность':'0,8 кВт'})

    def test_reject(self):
        for url in ('http://example.org/product','https://127.0.0.1/x','https://user@example.com/x'):
            with self.assertRaises(ValueError):src.validate_url(url)
        with self.assertRaises(ValueError):
            src.validate(dict(sources=[dict(brand='makita',kind='manuals',url='https://example.org/x')]))
        with self.assertRaises(ValueError):src.validate(dict(interval=0))

    def test_structured(self):
        job=self.take()
        data={'@type':'Product','brand':{'name':'Makita'},'model':'LH1201FL','additionalProperty':[
            {'name':'Мощность','value':1650,'unitText':'Вт'},
            {'name':'Состояние','value':'новый'},
            {'name':'Мощность','value':'30 кг'}]}
        def parse():
            return src.structured(job,self.doc['url'],'manufacturer',
                '<script type="application/ld+json">'+json.dumps(data)+'</script>')
        docs=parse()
        self.assertEqual(len(docs),1)
        self.assertEqual(docs[0]['facts'],{'мощность':'1650 Вт'})
        self.assertTrue(docs[0]['auto'])
        data['model']='LH1201FLX'
        self.assertFalse(parse())

    def test_all_templates(self):
        self.assertEqual(len(c.FIELDS),23)
        for k,fields in c.FIELDS.items():
            obj=dict(brand='Example',model='abc1',facts={fields[0]:'10 мм'})
            with patch.object(src,'download',return_value=json.dumps(obj,ensure_ascii=False).encode()):
                docs=src.extra(dict(brand='example',model='abc1',category=k),'https://example.org/doc','independent',src.DEFAULTS)
                self.assertEqual(docs[0]['facts'],obj['facts'])
                self.assertFalse(docs[0]['auto'])

    def test_api(self):
        import radar
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        app=FastAPI()
        app.include_router(radar.router)
        headers={'X-Kufar':'2'}
        with patch.object(radar,'DB',self.path),TestClient(app) as client:
            url='/api/factory-auto'
            self.assertEqual(client.put(url,json={'op':'scan'}).status_code,403)
            self.assertEqual(client.put(url,json={'op':'scan'},headers=headers).json()['count'],2)
            self.assertEqual(client.put(url,json=dict(op='settings',settings={'interval':-1}),headers=headers).status_code,400)
            self.assertEqual(client.put(url,json=dict(op='settings',settings={'enabled':False}),headers=headers).json()['enabled'],False)
            result=client.get('/api/factory-models').json()
            self.assertEqual(len(result['auto']['jobs']),2)
            row=result['auto']['jobs'][0]
            key=dict(brand=row['brand'],model=row['model'])
            for op in ('dismiss','retry'):
                self.assertEqual(client.put(url,json=dict(key,op=op),headers=headers).status_code,200)
            item=dict(key,category=row['category'],facts=self.doc['facts'],url=self.doc['url'])
            self.assertEqual(client.put('/api/factory-models',json=item,headers=headers).status_code,200)
            result=client.get('/api/factory-models').json()
            self.assertEqual(len(result['auto']['jobs']),1)
            self.assertEqual(result['auto']['history'][0]['state'],'manual')
