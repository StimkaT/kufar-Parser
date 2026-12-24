import unittest,time,sqlite3
from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory
from contextlib import closing
from types import SimpleNamespace
import radar, rating_policy as rp,lot_tracking

class RatingTests(unittest.TestCase):
    def setUp(self):
        path=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(radar,'DB',path/'test.sqlite3'))
        self.enterContext(patch.object(radar.market,'PATH',path/'empty'))
    def test_seller(self):
        d={}
        lot_tracking.archive(d,dict(account_id=0))
        self.assertNotIn('seller_ref',d)
        lot_tracking.archive(d,dict(account_id='abc',seller_count=15))
        self.assertEqual(d,dict(seller_ref='abc',seller_count=15))
    def test_identity(self):
        def check(title,kind='unknown',**kw):
            return rp.identity(dict(title=title,productClass=kind,**kw),{})
        self.assertEqual(check('Пила'),'unknown')
        self.assertEqual(check('Пила для Makita'),'unknown')
        self.assertEqual(check('Пила Makita'),'brand')
        self.assertEqual(check('Пила DDF482'),'model')
        self.assertEqual(check('Пила Makita DDF482'),'full')
        self.assertEqual(check('Виброплита',ocr_confirmed={'Бренд':'Skiper','Модель':'C80L-WM'}),'full')
        self.assertEqual(check('Пила','generic'),'unknown')
        self.assertEqual(check('Пила','generic',specs={'мощность':'1 кВт'}),'generic')
    def test_no_market(self):
        now=time.time()
        def collect(db):
            return {str(i):dict(id=str(i),title='Бензопила',price=50+i,posted=now,
                checked=now,status='active',sources=['mkt_test'],category='chain') for i in range(5)},{}
        with patch.object(radar,'collect',collect):
            for r in radar.dashboard()['cards']:
                self.assertFalse(r['market'])
                self.assertFalse(r['estimate'])
                self.assertEqual(r['count'],0)
            with closing(radar.database()) as db,db:
                db.execute("INSERT INTO journal(uid,body) VALUES(?,?)",('0','{"brand":"STIHL","model":"MS 180"}'))
            self.assertEqual(radar.dashboard()['cards'][0]['identity'],'full')
    def test_history(self):
        now=time.time()
        def card(state='active',seller='a',days=1):
            return dict(title='Bosch GSR 18',posted=now-days*86400,status=state,seller=seller)
        with closing(radar.database()) as db,db:
            rows={'a':card('removed',days=22),'b':card(),'c':card(seller='b')}
            rp.prepare(db,rows,{},dict.fromkeys(rows,420045667),now)
            self.assertEqual(rows['b']['ratingEvidence']['observed'],1)
            self.assertEqual(rows['b']['ratingEvidence']['first'],rows['a']['posted'])
            self.assertEqual(rows['c']['ratingEvidence']['first'],rows['c']['posted'])
            rows['b']['posted']=now
            rp.prepare(db,rows,{},dict.fromkeys(rows,420045667),now)
            self.assertEqual(rows['b']['ratingEvidence']['first'],rows['a']['posted'])
    def test_policy(self):
        request=SimpleNamespace(headers={'x-kufar':'2'})
        radar.save_rating(dict(categories={'42':[1,3,7,10,20]}),request)
        self.assertEqual(radar.get_rating()['categories']['42'][2],7)
        for settings in [dict(age=[1,1,2,3,4]),dict(caps=[100]*6),dict(sellerLoss=[0,5,4,10,12])]:
            with self.assertRaises(ValueError):rp.validate(settings)
