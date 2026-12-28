import json,sqlite3,time,unittest
import price_catalog as pc
import retail,autoquote

class CatalogChecks(unittest.TestCase):
    def test_purpose(self):
        for title in ('Шлифмашина для стен и потолков','Пила для распила древесины','Перфоратор для бетона'):
            self.assertFalse(retail.accessory(title))
        for title in ('Аккумулятор для дрели','Якорь для перфоратора','Диск для шлифмашины','Адаптер для пилы'):
            self.assertTrue(retail.accessory(title))

    def test_names(self):
        for t,q in [('Хускварна 545 rxt автотюн','Husqvarna 545RXT'),
                    ('Дисковая пила Makitta 5008 MG','Makita 5008MG'),
                    ('Гравер ELITECH МПШ 0170Э','ELITECH МПШ 0170Э'),
                    ('Шлифовальная машина для стен Wortex LX DG 2275','Wortex LX DG 2275'),
                    ('DeWalt DCF850 c акумулятором','DeWalt DCF850')]:
            self.assertEqual(retail.identify(dict(title=t),{}),q)
            self.assertTrue(retail.matches(q,q))

    def test_bundle(self):
        self.assertFalse(retail.matches('DeWalt DCF850','Набор DeWalt DCD805 + DCF850'))
        self.assertFalse(retail.matches('DeWalt DCF887','DeWALT DCD796 + Гайковерт DCF887 DCK266P2T'))
        self.assertFalse(retail.matches('Wortex DG2210','Шлифподошва Wortex DG 2210'))
        self.assertFalse(retail.matches('Wortex DG2275','Wortex LX DG 2275'))

    def test_photo(self):
        r=dict(title='PW5000CH Полировальная машина для камня',vision=dict(brand='Makita',model='PW5000CH'))
        c=pc.Catalog({}, {},0)
        self.assertEqual(c.recover(r)[0],'Makita PW5000CH')
        for t in ('Bosch PW5000CH','Диск для PW5000CH','PW5000CHZ','Новый инструмент'):
            self.assertIsNone(c.recover(dict(r,title=t)))

    def test_history(self):
        with sqlite3.connect(':memory:') as db:
            db.executescript(autoquote.SCHEMA)
            for price in (100,110,110,None):
                db.execute('insert or replace into quotes values(?,?)',('q:wortex dg2210',json.dumps(dict(at=price,price=price))))
            self.assertEqual(db.execute('select count(*) from product_history').fetchone()[0],2)

    def test_catalog(self):
        q='Wortex DG2210'
        hit=dict(query=q,at=100,price=430,offers=[dict(name='Wortex DG 2210',price=430)])
        quotes={'q:wortex dg2210':hit}
        records={'1':dict(retailModel=q)}
        c=pc.Catalog(quotes,records,110)
        r=dict(title='Шлифмашина Wortex DG 2210')
        self.assertEqual(c.recover(r)[0],q)
        self.assertIsNone(c.recover(dict(title='Wortex DG 2210 AE')))
        self.assertEqual(c.alternative(r,'Wortex DG 2210'),hit)
        self.assertIsNone(c.alternative(dict(r,pricing={'bare':True}),q))
        self.assertIsNone(pc.Catalog(quotes,records,100+31*86400).alternative(r,q))
        self.assertIsNone(c.alternative(r,'Wortex DG2210AE'))

    def test_partial(self):
        self.assertIn('shop.by',pc.reason(dict(retailQuery='Makita HP1630'),autoquote.NONE,['shop.by']))

    def test_color(self):
        hit=dict(query='Ballu BD30MN',at=100,price=932,variant='black',
                 offers=[dict(name='Ballu BD30MN Осушитель воздуха чёрный',price=932)])
        for label,price in [('black',932),('белый',None),('',None)]:
            self.assertEqual(pc.checked(dict(title='Ballu BD30MN '+label),hit['query'],hit)['price'],price)
