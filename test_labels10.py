import io
import unittest
from PIL import Image
import label_scan as scan
import photo_series as series


def page(text, box):
    return {'kind': 'Маркировка / другое',
            'lines': [{'text': text, 'box': box, 'score': .96}]}


class LabelTests(unittest.TestCase):
    def test_vertical(self):
        item = page('MODEL', [.2, .2, .04, .45])
        [(h, rect, vertical)] = scan.regions([('a', item)])
        self.assertTrue(vertical)
        buf = io.BytesIO()
        Image.new('RGB', (300, 600), 'white').save(buf, 'JPEG')
        with Image.open(io.BytesIO(scan.crop(buf.getvalue(), rect, vertical))) as im:
            self.assertGreater(im.width, im.height)
            self.assertLessEqual(max(im.size), 1600)

    def test_bound(self):
        item = page('CS 1916 L', [.2, .2, .45, .04])
        hits = scan.regions([(h, item) for h in 'aabc'])
        self.assertEqual(len(set(h for h, _, _ in hits)), 2)
        self.assertFalse(any(v for _, _, v in hits))

    def test_invalid(self):
        for text, box in [('S/N CS 1916 L', [.1]*4), ('MODEL', [float('nan')]*4)]:
            self.assertFalse(scan.regions([('a', page(text, box))]))

    def test_cached_marks(self):
        row = dict(title='Циркулярная пила', vision={'labelCodes': {
            'a': ['WORTEX', 'CS1916L'], 'b': ['CS1916L']}})
        item = page('WORTEX', [.1]*4)
        self.assertIsNone(series.recover(row, [('a', item)]*2))
        self.assertIsNone(series.recover(row, [('a', item), ('c', item)]))
        self.assertEqual(series.recover(row, [('a', item), ('b', item)])[0], 'Wortex CS1916L')

    def test_logo_fallback(self):
        item = page('BOSCH', [.1, .2, .15, .05])
        [(h, rect, _)] = scan.regions([('a', item)])
        self.assertGreater(rect[2], .70)
        self.assertGreater(rect[3], .60)

    def test_separate_plate(self):
        def label(*words):
            return dict(kind='Маркировка / другое',
                        lines=[dict(text=t, score=.96) for t in words])
        row = dict(title='Болгарка', vision=dict(brand='Bosch'))
        front = ('a', label('BOSCH', 'GWS1000'))
        plate = label('Robert Bosch GmbH', '3 601 ABC 123', '1000W')
        self.assertIsNone(series.recover(row, [front]))
        self.assertIsNone(series.recover(row, [front, ('a', plate)]))
        photos = [front, ('b', plate)]
        self.assertEqual(series.recover(row, photos)[0], 'Bosch GWS 1000')
        for text in ['GWS 1000-125', 'GWS 1400', 'Makita', 'без АКБ']:
            self.assertIsNone(series.recover(dict(row, text=text), photos))
        plate['lines'][-1]['text'] = '1400W'
        self.assertIsNone(series.recover(row, photos))
