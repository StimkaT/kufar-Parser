import unittest
import retail,price_catalog
from tool_series import identify_title

class SeriesTest(unittest.TestCase):
    def test_title(self):
        for title,q in [
            ('Штроборез Фиолент Б 1-30','Фиолент Б1-30'),
            ('УШМ Metabo W 9–125','Metabo W 9-125'),
            ('Перфоратор сетевой KRH1200-30 DCK','DCK KRH1200-30'),
            ('Циркулярная пила Hitachi C 9U3 Japan','Hitachi C 9U3'),
            ('Шуруповерт Интерскол ДА - 10/18ЭР 35. Новый','Интерскол ДА-10/18ЭР 35'),
            ('Реноватор Milwaukee M12 2526-20 M12 FUEL','Milwaukee M12 2526-20')]:
            with self.subTest(title=title):
                self.assertEqual(identify_title(title,''),q)
                self.assertTrue(retail.valid_query(q))
                self.assertTrue(retail.matches(q,q))

    def test_exclusions(self):
        for t in ('Диск для штробореза Фиолент Б2-30','Штроборез Фиолент Б2-30 Pro',
                  'Штроборез Фиолент Б2-30/2','Пила Milwaukee M12','Перфоратор Bosch 36V',
                  'Мойка Karcher K4','Штроборез Bosch Фиолент Б2-30'):
            self.assertIsNone(identify_title(t,''),t)
        for body in ('Есть Фиолент Б3-40','Перегорела щетка'):
            self.assertIsNone(identify_title('Штроборез Фиолент Б2-30',body))

    def test_variants(self):
        for q,extra in [('Metabo W 9-125',' Quick [600374000]'),
                        ('Karcher K4 Power Control',' Flex Home 1.324-303.0'),
                        ('Фиолент Б3-40','А'),('Hitachi C 9U3',' 2')]:
            self.assertFalse(retail.matches(q,q+extra))
        self.assertTrue(retail.matches('Фиолент Б1-30','Фиолент Б 1-30'))

    def test_bundle(self):
        q='КВТ ПРОФИ HB-20-24'
        self.assertFalse(price_catalog.compatible({},q,dict(offers=[dict(name=q+' (без АКБ)')])))

    def test_power(self):
        q='Oasis GV-30 PRO'
        d=dict(offers=[dict(name=q+' 400')])
        self.assertFalse(price_catalog.compatible(dict(title=q+' 300 Вт'),q,d))
        self.assertTrue(price_catalog.compatible(dict(title=q+' 400 Вт'),q,d))

    def test_description(self):
        title='Осушитель воздуха'
        body='Компактный осушитель воздуха для дома Weissgauff WADS 1020 WH Compact'
        self.assertEqual(identify_title(title,body),'Weissgauff WADS 1020 WH COMPACT')
        self.assertIsNone(identify_title(title,body+' или WADS 1030 BL Compact'))
        self.assertIsNone(identify_title('Фильтр осушителя',body))
        self.assertIsNone(identify_title('Плиткорез','диск Hardy 2000-750500'))
