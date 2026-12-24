import json, sqlite3, unittest
from unittest.mock import patch
import test_training_center as base
import training_data as td
import buyout as b

class Review(unittest.TestCase):
    setUp=base.TrainingCenter.setUp
    def post(self,path,**data):
        return self.client.post('/api/training/'+path,headers={'X-Kufar':'2'},json=data)

    def test_pager(self):
        for size in (0,501):
            self.assertEqual(self.client.get('/api/training/items?limit='+str(size)).status_code,400)
        result=self.client.get('/api/training/items?limit=1&anchor=3&offset=8').json()
        self.assertEqual((result['total'],result['offset'],result['rows'][0]['uid']),(4,0,'3'))
        with td.center() as db:
            db.execute("INSERT INTO samples VALUES('test','3','Other','other','{}','test')")
            self.assertEqual(td.dataset(db,compact=True)[0][0]['status'],'test')
        self.assertEqual(self.post('',op='label',uid='3',answer={'тип':'Пила'}).status_code,400)

    def test_feedback(self):
        card=dict(title='Пила',price=85,estimate=dict(low=220,median=250))
        with patch.object(b,'OFFERS',{'3':(card,'test')}):
            quote=self.client.get('/api/training/buy/3').json()['quote']
            self.assertEqual(quote['cap'],120)
            for price in (-1,'bad'):
                self.assertEqual(self.post('buy/3',cap=120,price=85,buy=price).status_code,400)
            for price in (0,65):
                self.assertEqual(self.post('buy/3',cap=120,price=85,buy=price,resale=110,expenses=15).status_code,200)
                self.assertEqual(b.accuracy()['overall']['denom'],int(price>0))
            card['estimate']['low']=240
            self.assertEqual(self.post('buy/3',cap=120,price=85,buy=20).status_code,400)
            self.assertEqual(b.read_buy('3')['previous']['cap'],120)
            with base.closing(sqlite3.connect(td.RADAR)) as db,db:
                db.execute("CREATE TABLE IF NOT EXISTS journal(uid TEXT PRIMARY KEY,body TEXT)")
                db.execute("INSERT INTO journal VALUES('3',?)",(json.dumps(dict(stage='Продано',purchase=65,sold=110,repair=15)),))
            report=b.accuracy()
            self.assertEqual(report['total'],1)
            self.assertEqual(report['overall']['mae'],55)
            self.assertEqual(report['overall']['median'],84.6)
            self.assertEqual(report['trades'][0][-1],30)
            self.assertEqual(report['sales']['mae'],110)
            self.assertEqual(self.post('personal',action='train',confirmed=True).status_code,400)

    def test_personal(self):
        with td.center() as db:
            b.init(db)
            for i in range(31):
                q=dict(title='Пила '+str(i),cap=100,category='test')
                db.execute("INSERT INTO buy_reviews VALUES(NULL,?,?,?,?)",(str(i),i,json.dumps(q),'{"buy":75}'))
            db.execute("INSERT INTO samples VALUES('trial','30','Other','other','{}','test')")
        self.assertEqual(self.post('personal',action='train').status_code,400)
        model=self.post('personal',action='train',confirmed=True).json()
        self.assertEqual((model['active'],model['control'],model['error'],model['baseline']),(False,6,0,25))
        self.assertTrue(self.post('personal',action='activate',confirmed=True).json()['active'])
        self.assertFalse(self.post('personal',action='disable',confirmed=True).json()['active'])
