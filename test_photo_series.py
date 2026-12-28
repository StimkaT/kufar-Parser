import unittest
import photo_series as p

def page(*lines):
    return {'kind':'Маркировка / другое','lines':[{'text':v,'score':.98} for v in lines]}

class TestSeries(unittest.TestCase):
    def setUp(self):
        self.row={'title':'Циркулярная пила','vision':{'brand':'Wortex'}}
        self.pic=page('WORTEX','CS 1916 L')
        self.pairs=[('a',self.pic),('b',self.pic)]

    def test_repeat(self):
        self.assertEqual(p.recover(self.row,self.pairs)[0],'Wortex CS1916L')
        self.assertIsNone(p.recover(self.row,[self.pairs[0]]*2))

    def test_variants(self):
        for v in ['CS 1916 LX','CS 1917 L','BOSCH']:
            self.assertIsNone(p.recover(self.row,self.pairs+[('c',page(v))]))

    def test_reject(self):
        for t in ['Циркулярная пила Bosch','Диск для циркулярной пилы','Ремонт циркулярных пил','Циркулярная пила на запчасти','Циркулярная пила без АКБ','Фрезер']:
            self.assertIsNone(p.recover(dict(self.row,title=t),self.pairs),t)

    def test_mixer(self):
        self.assertEqual(p.recover({'title':'Миксер строительный Вортекс'},[('a',page('WORTEX','MX 1416D'))])[0],'Wortex MX1416D')

    def test_power(self):
        for code in ['220V','1500 W','HONOR 400','1916','CS 1916']:
            self.assertIsNone(p.recover({'title':'Циркулярная пила Wortex'},[('a',page('WORTEX',code))]))

    def test_ads(self):
        self.pic['kind']='Магазин / реклама'
        self.assertIsNone(p.recover(self.row,self.pairs))

    def test_bad(self):
        self.pic['lines'][1]['score']=.78
        self.assertIsNone(p.recover(self.row,self.pairs))
        self.assertIsNone(p.recover(self.row,[('x',{'kind':'Маркировка / другое','lines':[{}]})]))

    def test_bosch(self):
        self.assertEqual(p.recover({'title':'Нивелир'},[('a',page('BOSCH','GLL 3-15 X')),('b',page('GLL3-15X 3601K63E00'))])[0],'Bosch GLL3-15X')

    def test_laser_package(self):
        offer={'name':'Bosch GCL 2-15 (0601066E00)'}
        self.assertFalse(p.kit_verified({'title':'3601K66E00'},'Bosch gcl 2-15',offer))
        self.assertTrue(p.kit_verified({'title':'Bosch 0601066E00'},'Bosch GCL2-15',offer))
