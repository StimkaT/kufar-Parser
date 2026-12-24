import unittest,sqlite3
from ml_core import choose,DEFAULTS,weighted,control,SCHEMA,enqueue
from ml_match import compare,features

def passport(t='Lenovo IdeaPad Slim 3',d='',attrs=None):
    return features(dict(title=t,text=d,attrs=attrs or {},specs={}),{},{})

class Hybrid(unittest.TestCase):
    def test_extract(self):
        x=passport(d='Ryzen 5 5500U ОЗУ 16 ГБ SSD 512 ГБ, без трещин, не ремонтировался')
        self.assertEqual(x['facts']['ОЗУ'],'16')
        self.assertEqual(x['facts']['Накопитель'],'512гб')
        self.assertNotIn('Дефекты',x['facts'])
        self.assertGreaterEqual(compare(x,passport(d='Ryzen 5 5500U ОЗУ 8 ГБ SSD 512 ГБ'),1,None)[0],60)
        self.assertEqual(compare(x,passport(d='на запчасти'),1,.95)[0],0)
        self.assertEqual(compare(x,passport('Lenovo IdeaPad Slim 5'),.9,None)[0],0)
    def test_other(self):
        self.assertEqual(compare(passport('Apple iPhone 15'),passport('Apple iPhone 15 Pro'),.9,.98)[0],0)
        self.assertEqual(passport('Дрель Bosch 800 Вт')['facts']['Мощность'],'800вт')
        self.assertEqual(passport('Рама 22 велосипед')['facts']['Размер рамы'],'22')
        self.assertEqual(compare(passport('Фара',attrs={'auto_brand':'1'}),passport('Фара',attrs={'auto_brand':'2'}),1,1)[0],0)
    def test_auto(self):
        self.assertEqual(choose(DEFAULTS,16,10),'qwen3:1.7b')
        self.assertEqual(choose(DEFAULTS,32,14),'qwen3:4b')
        self.assertEqual(choose(DEFAULTS,32,4),'qwen3:1.7b')
        self.assertEqual(weighted([(100,1),(102,1),(150,.45),(180,.45)],[])['median'],102)
    def test_cache(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(SCHEMA)
        rows={'2':dict(title='ABC')}
        enqueue(db,rows,100)
        db.execute("""UPDATE ml_items SET result='{"ok":1}'""")
        self.assertEqual(enqueue(db,rows,102)['2']['ok'],1)
        rows['2']['text']='изменено'
        self.assertFalse(enqueue(db,rows,103))
        control(db,dict(op='vote',uid='2',kind='pair',other='1',value='no'))
        export=control(db,dict(op='export'))
        self.assertEqual(control(db,dict(op='reset'))['labels'],0)
        self.assertEqual(control(db,dict(op='import',**export))['labels'],1)
        with self.assertRaises(ValueError):
            control(db,dict(op='vote',uid='2',kind='pair',other='2',value='yes'))
