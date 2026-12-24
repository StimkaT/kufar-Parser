import unittest
from passport_numbers import complete
from lora_class import verified

class Numbers(unittest.TestCase):
    def get(self,title,**extra):
        f={'тип':'товар',**extra}
        complete(dict(title=title,text=''),f)
        f.pop('тип')
        return f

    def test_units(self):
        self.assertEqual(self.get('Дрель 18 V 5 А·ч 72 Нм'),{'напряжение':'18 V','ёмкость аккумулятора':'5 А·ч','момент':'72 Нм'})
        self.assertEqual(self.get('Мойка 150 бар, 1800 Вт'),{'давление':'150 бар','мощность':'1800 Вт'})
        self.assertEqual(self.get('Пылесос 20 литров'),{'объём':'20 литров'})
        self.assertEqual(self.get('Мотоблок 18 л.с.'),{'мощность':'18 л.с.'})

    def test_disks(self):
        self.assertEqual(self.get('Диск литой R17 5×112 ET35 DIA 66,1мм',бренд='Диск',модель='R17'),
            {'диаметр':'R17','разболтовка':'5×112','вылет':'ET35','ступица':'66,1мм'})
        self.assertEqual(self.get('Колёса 275/40 R20 5x130')['размер'],'275/40 R20')
        self.assertEqual(self.get('Плиткорез диаметр диска 125 мм'),{'диаметр':'125 мм'})
        self.assertEqual(self.get('Плиткорез длина 125 мм'),{})

    def test_conflicts(self):
        for text in ['2 в 1','2 В 1','-10 кг','12–18 V','5 л/мин','20 л в час','1 800 Вт','0 кг','12 V и 18 V','подходит для 18 В','до 100 бар','продам 2 в комплекте','Пила R17 5x112']:
            with self.subTest(text=text):self.assertEqual(self.get(text),{})
        self.assertEqual(self.get('Бак 20 л',объем='30 л'),{'объем':'30 л'})

    def test_worker(self):
        r=dict(title='Пылесос Denzel 20 литров',text='x'*600+' 1200 Вт')
        self.assertEqual(verified(r,'{}',{}),{})
        f=verified(r,'{"бренд":"Denzel","мощность":"20 л"}',{},300)
        self.assertEqual(f['объём'],'20 литров')
        self.assertNotIn('мощность',f)
