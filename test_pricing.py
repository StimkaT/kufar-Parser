import unittest
from unittest.mock import patch
import pricing
import retail


class AssessmentTests(unittest.IsolatedAsyncioTestCase):
    def test_components(self):
        for title in ['Патрон Бош', 'Щетки угольные BOSCH', 'Сопло пара Krups', 'Корпус Makita HP1620']:
            item = pricing.profile(dict(title=title), {})
            self.assertEqual(item['kind'], 'part')
            self.assertIsNone(item['query'])

    def test_equipment(self):
        a = pricing.profile(dict(title='Шуруповерт Milwaukee M12 BDD-0', text='тушка без АКБ'), {})
        b = pricing.profile(dict(title='Шуруповерт Milwaukee M12 BDD-0', text='с зарядкой'), {})
        self.assertEqual(a['query'],'Milwaukee M12BDD-0')
        self.assertFalse(pricing.compatible(a,b))
        self.assertTrue(pricing.compatible(a,a))

    def test_review(self):
        lot=dict(title='Шуруповерт Milwaukee')
        review=dict(snapshot=lot, comment='Тушка без АКБ. Парсер сравнил с Milwaukee M18 FID3-0.')
        p=pricing.profile(lot,dict(offerReview=review))
        self.assertTrue(p['bare'])
        self.assertIsNone(p['query'])
        self.assertFalse(pricing.profile(dict(title='Дрель'),dict(offerReview=review))['bare'])

    def test_kinds(self):
        a,b,c=[pricing.profile(dict(title='Кофемашина',text=t),{}) for t in
               ['капсульная','рожковая','зерновая автоматическая']]
        self.assertFalse(pricing.compatible(a,b))
        self.assertFalse(pricing.compatible(b,c))
        self.assertTrue(pricing.profile(dict(title='Перфоратор',text='Слабый удар'),{})['broken'])

    async def test_refresh(self):
        with patch.object(retail,'_cache',{'makita hp1620':dict(offers=[],at=1000)}), patch.object(retail.time,'time',return_value=1100), patch.object(retail,'source',return_value=None) as source:
            await retail.lookup('Makita HP1620')
            source.assert_not_called()
            await retail.lookup('Makita HP1620',refresh=True)
            self.assertEqual(source.call_count,len(retail.SITES)*(1+len(retail.variants('Makita HP1620'))))
