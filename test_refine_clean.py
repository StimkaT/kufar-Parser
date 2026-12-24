import unittest
from passport_rules import numeric_issue, suggest, BRANDS
from train_passport import validation_slice


class PassportTest(unittest.TestCase):
    def test_voltage(self):
        for v,t in [('2 в','аппарат 2 в 1'),('3000 В','3000 В'),('4 в','4 в высоту')]:
            self.assertTrue(numeric_issue('напряжение',v,t))
        for v,t in [('18В','18В 90Нм'),('380в','380в 50гц'),('24 В','24 В 2 кВт')]:
            self.assertFalse(numeric_issue('напряжение',v,t))

    def test_units(self):
        for k,v in [('мощность','90Nm'),('объём','150 г'),('мощность','24в')]:
            self.assertTrue(numeric_issue(k,v,v))
        self.assertFalse(numeric_issue('мощность','6.5 л.с.','6.5 л.с.'))

    def test_models(self):
        for title,brand,expected in [
                ('DeWALT DCD800P2 дрель dcd800n','DeWALT','DCD800P2'),
                ('DeWalt DCF620 с насадкой DCF6202','DeWalt','DCF620'),
                ('Пылесос BULL AS 3002','BULL','AS 3002'),
                ('Для Makita HS 6100','Makita',''),
                ('Makita 125 мм','Makita',''),
                ('DeWalt DCD800 DCD801','DeWalt','')]:
            self.assertEqual(suggest(title,{'бренд':brand},BRANDS)[0],expected)

    def test_validation(self):
        valid=list(range(500))
        sizes=[len(validation_slice(valid,s,500,s==4500)) for s in range(25,4501,25)]
        self.assertEqual((sizes.count(25),sizes.count(500),500+sum(sizes)),(171,9,9275))
        self.assertEqual(validation_slice(valid,503,500,True),valid)
        self.assertEqual(validation_slice(valid,25,500,False),valid[:25])
