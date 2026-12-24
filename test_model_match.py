import unittest
import json
from unittest.mock import AsyncMock,Mock
import model_match as mm
import local_report
from ml_core import weighted


def identify(title,text='',**opts):
    return mm.identify(dict(title=title,text=text,**opts),dict(kind='automatic'),{})


class Matching(unittest.TestCase):
    def test_coffee(self):
        a=identify('DeLonghi Magnifica S Cappuccino')
        b=identify('Magnifica S ECAM 22.360.B')
        c=identify('Кофемашина', 'ECAM22.360.S')
        self.assertEqual(mm.compare(a,b)[1],1)
        self.assertEqual(mm.compare(b,c)[:2],(.95,2))
        self.assertEqual(mm.compare(b,identify('ECAM 22.366'))[:2],(.3,0))
        for title in ['Eletta','Autentica','Magnifica Start','Magnifica Evo ECAM290.61']:
            self.assertEqual(mm.compare(a,identify('Кофемашина',title))[0],0)
        self.assertEqual(mm.compare(a,identify('Кофемашина'))[1],0)

    def test_tools(self):
        a=identify('Makita HS 6100')
        b=identify('Пила',ocr_confirmed={'Модель':'HS6100'})
        self.assertEqual(mm.compare(a,b)[1],2)
        self.assertEqual(mm.compare(a,identify('Makita HS6101'))[1],0)

    def test_prices(self):
        rows=[(700,.7,1)]+[(1400,1,0)]*12
        self.assertAlmostEqual(mm.balance(rows)[0][1]/sum(w for _,w in mm.balance(rows)),.75)
        e=mm.estimate(rows,[],weighted)
        self.assertEqual((e['median'],e['confidence'],e['preliminary']),(700,'низкая',True))
        self.assertEqual(mm.estimate([(700,1,0)],[],weighted),{})


class Answers(unittest.IsolatedAsyncioTestCase):
    def test_portions(self):
        prefix = 'Данные: Кофемашина. '
        size = 'кружка большая(маленькая)'
        self.assertIn('размер порции', local_report.portion_sizes(prefix+'из функционала капучино, '+size))
        real = prefix+'В комплекте '+size
        self.assertEqual(local_report.portion_sizes(real), real)

    async def test_report(self):
        self.assertEqual(local_report.clean('<think>test</think>OK'),'OK')
        self.assertEqual(local_report.clean('<think>unfinished'),'')
        client=AsyncMock()
        def response(text,why):
            obj=Mock(status_code=200)
            obj.json.return_value=dict(response=text,done_reason=why)
            return obj
        report = dict.fromkeys(reversed(local_report.FIELDS), 'не указано')
        report['Модель'] = 'DeLonghi'
        reply = '<think>x</think>' + json.dumps(report)
        client.post.side_effect=[response('part','length'),response(reply,'stop')]
        result = await local_report.generate(client,{'options':{}})
        self.assertEqual(len(result.splitlines()),8)
        self.assertTrue(result.startswith('Модель — DeLonghi'))
        self.assertNotIn('think',result)
        self.assertEqual(client.post.await_count,2)
        schema = client.post.call_args.kwargs['json']['format']
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(set(schema['required']),set(local_report.FIELDS))

    def test_strict_report(self):
        report = dict.fromkeys(local_report.FIELDS, 'не указано')
        for bad in [None, ' ', 42, [], 'x'*201, '<think>']:
            with self.assertRaises(ValueError):
                local_report.render(json.dumps(dict(report, Модель=bad)))
        for text in ['{}', '[]', 'черновик', json.dumps(dict(report, extra='x')),
                     '{"Модель":"a",'+json.dumps(report)[1:]]:
            with self.assertRaises(ValueError):
                local_report.render(text)

    async def test_invalid_then_valid(self):
        client = AsyncMock()
        obj = Mock(status_code=200)
        report = json.dumps(dict.fromkeys(local_report.FIELDS, 'не указано'))
        obj.json.side_effect = [dict(response='{}'), dict(response=report)]
        client.post.return_value = obj
        result = await local_report.generate(client,{'options':{}})
        self.assertEqual(len(result.splitlines()),8)
        self.assertEqual(client.post.await_count,2)

    async def test_incomplete(self):
        client=AsyncMock()
        obj=Mock(status_code=200)
        obj.json.return_value=dict(response='part',done_reason='length')
        client.post.return_value=obj
        with self.assertRaises(ValueError):
            await local_report.generate(client,{'options':{}})
