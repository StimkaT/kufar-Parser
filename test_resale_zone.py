import unittest
from unittest.mock import patch
import tempfile
from pathlib import Path
from contextlib import closing
from datetime import datetime,timezone
import app,market,radar,resale,unread
import resale_zone as z
from kufar_client import KufarClient

PROFILE='mkt_personal_resale_1_1'

class ZoneTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(radar,'DB',tmp/'radar.sqlite3'))
        self.enterContext(patch.object(market,'PATH',tmp/'market.sqlite3'))
        self.enterContext(patch.object(z,'settings',return_value=z.DEFAULT))

    def test_radius(self):
        for center in (z.FANIPOL,z.URUCHYE):
            direction=-1 if center==z.FANIPOL else 1
            for km,ok in [(29.99,True),(30.01,False)]:
                p=dict(lat=center[0]+direction*km*180/(6371*z.math.pi),lon=center[1])
                self.assertEqual(z.nearby(p,z.DEFAULT),ok)
                self.assertFalse(z.nearby(p,dict(z.DEFAULT,fanipol=0,uruchye=0)))
        self.assertTrue(z.nearby({'region_code':7},z.DEFAULT))
        self.assertTrue(z.nearby(dict(region_code=5,area_code=158),z.DEFAULT))
        self.assertFalse(z.nearby(dict(region_code=5,area_code=142),z.DEFAULT))
        self.assertFalse(z.nearby(dict(region_code=5,area_code=15),z.DEFAULT))
        self.assertFalse(z.nearby({},z.DEFAULT))
        self.assertTrue(z.applies('resale_2_1'))
        self.assertTrue(z.applies('mkt_personal_mow_work'))

    def test_sellers(self):
        for company,name,kind in [(True,'ИП Иванов','ip'),(True,'ООО Иванов','shop'),
                                  (True,'Продавец','company'),(False,'Продавец','private'),
                                  (None,'Продавец','unknown')]:
            ad=KufarClient._map(None,dict(ad_id=42,subject='Нивелир',company_ad=company,
                account_parameters=[dict(p='name',v=name)],ad_parameters=[dict(p='region',v=7)]))
            self.assertEqual(z.ad_kind(ad),kind)
            for profile in (PROFILE,'resale_1_1'):
                q=z.normalize(dict(profile=profile))
                self.assertEqual(resale.candidate(q,ad),kind=='private' or profile==PROFILE)
        self.assertEqual(z.metadata(dict(seller_type='ip'))['trade_kind'],'ip')

    def test_scopes_and_weights(self):
        for profile in ('mkt_personal_mow_work','mkt_personal_resale_1_1','mkt_8e037849b95342b2bffc'):
            q=z.normalize(dict(profile=profile,locations={'7':[]},only_private=True))
            self.assertEqual(q['locations'],{})
            self.assertTrue(q['only_private'])
            self.assertEqual(q['purchase'],z.default_purchase())
            far=dict(facts=dict(region_code='3',private_confirmed=True))
            self.assertFalse(z.visible(profile,far))
            self.assertFalse(z.purchasable(far))
            self.assertFalse(z.visible('mow_service',far))
        self.assertTrue(z.nearby(dict(lat=52,lon=26),dict(z.DEFAULT,fanLat=52,fanLon=26)))
        self.assertEqual(z.validate(dict(fanipol=30,uruchye=30,ipWeight=55)),z.DEFAULT)
        for key,value in [('ipWeight',101),('uruLat',1),('private',False),('minsk',1)]:
            with self.assertRaises(ValueError):
                z.validate({key:value})

    def test_filter_purchase(self):
        q=z.normalize(dict(profile=PROFILE))
        far=dict(region_code='3',area_code='42')
        self.assertFalse(z.accepts_purchase(q,far,'private'))
        for lat,lon in (z.FANIPOL,z.URUCHYE):
            self.assertTrue(z.accepts_purchase(q,dict(lat=lat,lon=lon),'private'))
        q['purchase']=dict(regions={'3':['42']},circles={'uruchye':1})
        self.assertTrue(z.accepts_purchase(q,far,'private'))
        self.assertFalse(z.accepts_purchase(q,dict(far,area_code='43'),'private'))
        self.assertFalse(z.accepts_purchase(q,dict(region_code='7'),'private'))
        self.assertFalse(z.accepts_purchase(q,far,'ip'))
        q.update(only_private=False,only_non_private=True)
        self.assertTrue(z.accepts_purchase(q,far,'ip'))
        self.assertFalse(z.accepts_purchase(q,far,'private'))

    def test_policy_storage(self):
        from types import SimpleNamespace
        request=SimpleNamespace(headers={'x-kufar':'2'})
        radar.save('options',{'profit':88},request)
        radar.save_trade(dict(z.DEFAULT,fanipol=22,localBoost=18),request)
        radar.save_trade({'ipWeight':58},request)
        with closing(radar.database()) as db:
            saved=z.json.loads(db.execute("SELECT body FROM journal WHERE uid='options'").fetchone()[0])
        self.assertEqual(saved['profit'],88)
        self.assertEqual(saved['trade'],dict(z.DEFAULT,fanipol=22,localBoost=18,ipWeight=58))

    async def test_history(self):
        await market.init()
        async with market.connect() as db:
            await unread.init(db)
        for i,k in enumerate(['private','ip','shop','unknown','outside']):
            facts=dict(region_code='7' if k!='outside' else '3',private_confirmed=k in ('private','outside'),trade_kind=k)
            card=dict(ad_id=str(i+1),subject='Нивелир',price_byn=120+i*10,facts=facts)
            await market.capture(PROFILE,card,datetime.now(timezone.utc))
        self.assertEqual((await market.counts())[PROFILE],1)
        result=await market.dashboard(PROFILE,0,{})
        self.assertEqual(result['found'],1)
        self.assertEqual(result['market_stats']['first'],140)
        self.assertEqual(len((await unread.snapshot())[PROFILE]),1)
        self.assertEqual((await market.counts(purchase=True))[PROFILE],1)
        self.assertEqual((await market.dashboard(PROFILE,8,{}))['found'],1)
        async with market.connect() as db:
            self.assertEqual((await db.execute_fetchall('SELECT count(*) FROM membership'))[0][0],5)

    def test_radar(self):
        def fake(db):
            return {str(i):dict(id=str(i),title='Bosch GSR 18',category='drill',price=p,
                posted=radar.time.time(),checked=radar.time.time(),status='active',sources=[PROFILE],
                tradeKind=k,marketSources=[PROFILE] if k!='unrelated' else [],
                purchaseSources=[PROFILE] if k=='private' else []) for i,(p,k) in enumerate([
                (30,'private'),(100,'private'),(110,'private'),(120,'private'),(140,'ip'),
                (150,'ip'),(175,'shop'),(160,'outside'),(999,'unrelated')])},{}
        with patch.object(radar,'collect',fake),patch.object(radar.ml_core,'enqueue',return_value={}):
            d=radar.dashboard()
            self.assertEqual(len(d['cards']),4)
            self.assertEqual(d['cards'][0]['count'],7)
            baseline=d['cards'][0]['estimate']
            with closing(radar.database()) as db,db:
                db.execute("INSERT INTO journal VALUES('options',?)",(z.json.dumps(dict(trade=dict(z.DEFAULT,ipWeight=0))),))
            self.assertEqual(radar.dashboard()['cards'][0]['estimate'],baseline)
