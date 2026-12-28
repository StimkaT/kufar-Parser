from contextlib import closing
import asyncio
import unittest
from unittest.mock import patch
import time,sqlite3,json,tempfile
from pathlib import Path
import autoquote as aq,retail,label_scan,historical_prices as history

class Coverage(unittest.TestCase):
    def test_exact(self):
        for q in ['Bosch GBH 4-32 DFR','Metabo PowerMaxx BS 12 BL','Bosch EasyImpact.550',
                  'Forsage F-Z1C-DH02-26','Metabo W 18 7-125','GARLYN Barista Compact']:
            result=retail.identify(dict(title=q),{})
            self.assertTrue(retail.valid_query(result),q)
            self.assertTrue(retail.matches(result,q),q)
            self.assertFalse(retail.matches(result,q+' Pro'),q)
        self.assertTrue(retail.matches('Bosch GBH 4-32 DFR','Бош GBH4-32DFR'))
        self.assertFalse(retail.matches('Bosch GBH 4-32 DFR','Bosch GBH4-32DRE'))
        self.assertFalse(retail.matches('Makita C3VA-2L-C','Выключатель Makita C3VA-2L-C'))
        self.assertFalse(retail.matches('Milwaukee M12','Milwaukee M12 FUEL'))
        self.assertIn('Bosch GBH2-26DRE',retail.variants('Bosch GBH 2-26 DRE'))
        self.assertIsNone(retail.identify(dict(title='Bosch',ai={'facts':{'бренд':'Bosch','модель':'GBH 4-32 DFR'}}),{}))

    def test_scan(self):
        line=dict(score=.96,text='Bosch GBH 4-32 DFR')
        self.assertEqual(label_scan.confirm({'title':'Перфоратор Бош'},[line])['model'],'GBH 4-32 DFR')
        self.assertFalse(label_scan.confirm({'title':'Перфоратор Makita'},[line]))
        self.assertFalse(label_scan.confirm({'title':'Перфоратор Bosch'},[dict(line,score=.4)]))

    def test_archive(self):
        now=time.time()
        rows={str(i):dict(title='Перфоратор Bosch GBH 4-32 DFR, лот '+str(i),category='123',attrs={'condition':1},
              text='SDS plus 800 Вт 2.5 Дж',seller=str(i),checked=now-i*86400,
              price=v,pricing={'query':'Bosch GBH 4-32 DFR'},status='removed') for i,v in enumerate([20,99,110,120,9999,45])}
        rows['5']['seller']='1'
        history.enrich(rows,{'0'},set(),now)
        self.assertEqual(rows['0']['estimate']['median'],110)
        self.assertNotIn('estimate',rows['1'])
        rows['0'].pop('estimate')
        rows['0']['pricing']={}
        history.enrich(rows,{'0'},set(),now)
        self.assertEqual(rows['0']['indicative']['count'],3)
        rows['0'].pop('indicative')
        rows['2']['attrs']['condition']=2
        history.enrich(rows,{'0'},{'4'},now)
        self.assertNotIn('indicative',rows['0'])

    def test_one_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.sqlite3'
            q=aq.Queue()
            row=dict(title='Дрель Bosch',photos=['a'],vision={'model':'','brand':'Bosch'},indicative={'low':80})
            with closing(sqlite3.connect(path)) as db,db:
                db.executescript(aq.SCHEMA)
                db.execute("INSERT INTO vision VALUES(?,?,?)",('1',aq.revision(row),json.dumps(row['vision'])))
            def plan():
                return q.plan((path,{},{},{},{'enabled':True,'gpu':False}),{'1':row},{})
            stats=plan()
            self.assertEqual((stats['done'],stats['preliminary'],stats['unpriced'],stats['left']),(0,1,0,0))
            with patch.object(label_scan,'detect',return_value={}):
                self.assertEqual(asyncio.run(q.process(*next(iter(q.jobs.items())))),'ok')
            with closing(sqlite3.connect(path)) as db,db:
                row['vision']=json.loads(db.execute('SELECT body FROM vision').fetchone()[0])
            q=aq.Queue()
            plan()
            self.assertFalse(q.jobs)
