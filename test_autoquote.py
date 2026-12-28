import unittest, tempfile, sqlite3, time
from pathlib import Path
from unittest.mock import patch
import autoquote as a

class Valuation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'quote.db'
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript(a.ml_core.SCHEMA)
        self.q=a.Queue()
        self.rows={'1':dict(title='Сварка',identity='unknown',photos=['/1'],pricing=dict(kind='',query=None))}
        self.rec={}

    def prepare(self):
        x=self.q.inputs(self.db,self.path,self.rows,self.rec)
        for k,r in self.rows.items():
            self.q.apply(r,r['pricing'],self.rec.get(k,{}))
            r['retailQuery']=r['pricing']['query']
        return self.q.plan(x,self.rows,self.rec)

    async def test_detect_and_restart(self):
        self.prepare()
        k,t=next(iter(self.q.jobs.items()))
        with patch.object(a,'recognize',return_value=dict(brand='Solaris',model='TOPMIG-226',grade='Хорошее')):
            await self.q.process(k,t)
        self.q=a.Queue()
        self.prepare()
        self.assertEqual(self.rows['1']['retailQuery'],'Solaris TOPMIG-226')
        k,t=next(iter(self.q.jobs.items()))
        with patch.object(a.retail,'lookup',return_value=dict(price=864,offers=[],at=time.time())):
            await self.q.process(k,t)
        self.assertEqual(self.prepare()['left'],0)
        self.assertEqual(self.rows['1']['valuation'],a.STORE)
        self.assertFalse(self.q.jobs)

    async def test_free_manual_model(self):
        query = 'Lasertank 4-360 green'
        self.rec = {'1': dict(retailModel=query)}
        self.prepare()
        self.assertEqual(next(iter(self.q.jobs.values()))[3], query)
        self.q.remember(self.path, query, dict(offers=[], price=250, at=time.time()))
        self.prepare()
        self.assertEqual(self.rows['1']['valuation'], a.STORE)
        self.assertNotEqual(a.key(query), a.key('Lasertank 4-360green'))

    async def test_manual_retry(self):
        self.rec={'1':dict(retailModel='TOPMIG 226')}
        self.prepare()
        k,t=next(iter(self.q.jobs.items()))
        self.assertEqual(t[3],'TOPMIG 226')
        with patch.object(a.retail,'lookup',return_value=dict(error=True,offers=[])):
            await self.q.process(k,t)
        self.assertEqual(self.prepare()['errors'],1)
        self.assertFalse(self.q.jobs)
        self.q.remember(self.path,'TOPMIG 226',dict(offers=[],at=time.time()))
        self.assertEqual(self.prepare()['unpriced'],1)

    async def test_kufar_wins(self):
        self.rows['1'].update(identity='full',estimate=dict(low=300))
        self.assertEqual(self.prepare()['left'],0)
        self.assertEqual(self.rows['1']['valuation'],a.MARKET)
        self.assertFalse(self.q.jobs)

    async def test_new_priority_and_group(self):
        self.rows['2']=dict(self.rows['1'],pricing=dict(kind='',query=None))
        self.db.execute("INSERT INTO ml_items(uid,created) VALUES('2',?)",(time.time(),))
        self.rec={i:dict(retailModel='Makita 9404') for i in self.rows}
        self.prepare()
        self.assertEqual(len(self.q.jobs),1)
        self.assertEqual(next(iter(self.q.jobs.values()))[2],'2')

    async def test_persistent_refresh(self):
        query='Makita 9404'
        self.rec={'1':dict(retailModel=query)}
        for days,price in [(30,350),(7,None)]:
            now=1800000000
            saved=dict(price=price,offers=[],at=now-days*86400)
            self.q.remember(self.path,query,saved)
            self.q=a.Queue()
            with patch('autoquote.time.time',return_value=now-1):
                self.assertEqual(self.prepare()['refreshing'],0)
                self.assertFalse(self.q.jobs)
            with patch('autoquote.time.time',return_value=now):
                stats=self.prepare()
                self.assertEqual((stats['processed'],stats['done'],stats['left'],stats['refreshing']),
                                 (1,int(bool(price)),0,1))
                k,t=next(iter(self.q.jobs.items()))
                with patch.object(a.retail,'lookup',return_value=dict(error=True)):
                    await self.q.process(k,t)
                self.q=a.Queue()
                self.rows['1']['price']=999
                stats=self.prepare()
                self.assertEqual((stats['errors'],stats['processed'],stats['left']),(1,1,0))
                self.assertEqual(self.rows['1']['autoQuote'],saved)
                self.assertFalse(self.q.jobs)
            with patch('autoquote.time.time',return_value=now+200):
                self.prepare()
                with patch.object(a.retail,'lookup',return_value=dict(price=401,at=now+200,offers=[])):
                    await self.q.process(k,t)
                self.assertEqual(self.prepare()['refreshing'],0)
                self.assertEqual(self.rows['1']['autoQuote']['price'],401)

    async def test_priority_tiers(self):
        now=time.time()
        rows={str(i):dict(title='Drill', retailQuery='Makita HP163'+str(i)) for i in range(6)}
        for i in (4,5):
            self.q.remember(self.path,rows[str(i)]['retailQuery'],dict(price=350 if i==4 else None,at=0))
        limits={k:0 for k in rows}
        limits['3']=now+200
        self.q.plan(self.q.inputs(self.db,self.path,rows,{}),rows,{},limits=limits)
        rows['1']['title']='Updated drill'
        self.db.execute("INSERT INTO ml_items(uid,created) VALUES('0',?)",(now,))
        for _ in range(2):
            self.q=a.Queue()
            self.q.plan(self.q.inputs(self.db,self.path,rows,{}),rows,{},limits=limits)
            self.assertEqual([t[2] for t in sorted(self.q.jobs.values(),reverse=True)],list('012345'))


    async def test_network_failure(self):
        with patch.object(a.retail,'source',return_value={'failed':'example'}),patch.object(a.retail,'_cache',{}):
            result=await a.retail.lookup('Makita 9404')
            self.assertTrue(result['error'])
            self.assertFalse(a.retail._cache)
