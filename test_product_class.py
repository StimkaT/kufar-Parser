import tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import radar, product_class as pc, training_data as td


class ProductClasses(unittest.TestCase):
    def test_labels(self):
        for title,expected in [('Нивелир 4D на 16 линий','generic'),('Bosch Professional, Китай','pro'),
                ('Нивелир Hilda','cn'),('Копия Makita','replica'),('Makita не копия','brand'),
                ('Насадка для Bosch','unknown'),('Нивелир PAOWAFOL 4D 16 линий','unknown')]:
            self.assertEqual(pc.classify(dict(title=title))[0],expected,title)
        self.assertEqual(pc.classify(dict(title='Дрель',specs={'Марка':'DEKO'}))[0],'cn')
        self.assertEqual(pc.classify(dict(title='Пила',text='без бренда'))[0],'generic')
        self.assertEqual(pc.country({'specs':{'Страна производства':'Китай'}}),'Китай')
        self.assertEqual(pc.country({'title':'Китайский бренд'}),'')

    def test_weights(self):
        for kind,model,expected in [('generic','xy12',1),('generic','',.85),('cn','',.4),('pro','',0),('replica','',0)]:
            self.assertEqual(pc.multiplier(('generic','xy12'),(kind,model)),expected)
        self.assertEqual(pc.multiplier(('brand',''),('generic','')),0)

    def test_duplicates_and_manual(self):
        tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(radar,'DB',tmp/'radar.sqlite3'))
        self.enterContext(patch.object(td,'RADAR',radar.DB))
        self.enterContext(patch.object(radar.market,'PATH',tmp/'market.sqlite3'))
        now=time.time()
        titles=['Нивелир 4D на 16 линий','Leica','Bosch Professional']+['HILDA 4D']*6+['NoName 4D']
        def collect(db):
            return {str(i):dict(id=str(i),title=t,category='level',price=255 if i in range(3,9) else 100,
                        status='active',posted=now,checked=now,sources=['mkt_test']) for i,t in enumerate(titles)},{}
        self.enterContext(patch.object(radar,'collect',collect))
        def enqueue(*args, batch_size=None):
            return {'0':dict(facts={},links=[(str(i),90,1,[]) for i in range(1,len(titles))])}
        self.enterContext(patch.object(radar.ml_core,'enqueue',enqueue))
        row=radar.dashboard()['cards'][0]
        self.assertEqual((row['count'],row['classExcluded'],row['classRepeats']),(2,2,5))
        self.assertFalse(row['estimate'])
        self.assertFalse(row['market'])
        request=SimpleNamespace(headers={'x-kufar':'2'})
        radar.set_product_class('0',{'key':'pro'},request)
        data=radar.dashboard()
        self.assertEqual(data['classMap']['0'],'pro')
        self.assertEqual(data['automaticClasses']['0'],'generic')
        self.assertEqual(pc.stats(td)['manual'],1)
        radar.set_product_class('0',{'key':''},request)
        self.assertEqual(radar.dashboard()['cards'][0]['productClass'],'generic')
        self.assertEqual(pc.stats(td)['manual'],0)
