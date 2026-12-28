import io
import unittest
from unittest.mock import patch,AsyncMock
from pathlib import Path
import tempfile
import sqlite3

import httpx
from PIL import Image
import app
import radar


class Pricing(unittest.TestCase):
    def test_filter_valuations(self):
        cards = {i: {'valuation': status} for i, status in enumerate((
            radar.autoquote.MARKET, radar.autoquote.STORE, 'Ручная оценка',
            radar.autoquote.WAIT, radar.autoquote.ERROR, radar.autoquote.NONE, None))}
        sources = {i: ['a'] for i in cards}
        sources[0] = ['a', 'a', 'b']
        self.assertEqual(radar.filter_valuations(cards, sources),
                         {'a':dict(total=6,done=2,processed=4,manual=1,unpriced=1,preliminary=0,left=2,errors=1,refreshing=0,recent=0),
                          'b':dict(total=1,done=1,processed=1,manual=0,unpriced=0,preliminary=0,left=0,errors=0,refreshing=0,recent=0)})

    def test_comparables(self):
        sig=radar.signature
        self.assertTrue(radar.match(sig('Дрель Bosch GSR 18'),sig('BOSCH GSR 18 дрель')))
        self.assertFalse(radar.match(sig('Дрель Bosch GSR 18'),sig('Дрель Bosch GSR 12')))
        self.assertFalse(radar.match(sig('Кофемашина'),sig('Кофемашина')))

    def test_insufficient(self):
        self.assertEqual(radar.estimate([100,110],[]),{})
        self.assertIsNone(radar.estimate([100,110,120],[2,4])['days'])

    def test_outliers(self):
        est=radar.estimate([80,100,120,2000],[2,3,7])
        self.assertEqual(est['median'],100)
        self.assertEqual(est['days'],3)
        self.assertEqual(est['low'],90)

    def test_hash(self):
        self.assertEqual(radar.fingerprint(b'bad data'),'')


class RadarData(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(radar,'DB',self.tmp/'radar.sqlite3'))
        self.client=await self.enterAsyncContext(httpx.AsyncClient(base_url='http://127.0.0.1:18766',
                   transport=httpx.ASGITransport(app=app.app),headers={'X-Kufar':'2'}))
        self.raw={}
        self.enterContext(patch.object(radar,'collect',lambda db:(self.raw,{})))

    def test_prices_survive_clear(self):
        for i,p in enumerate([20,100,110,120]):
            self.raw[str(i)]=dict(id=str(i),title='Bosch GSR 18',category='drill',price=p,
                posted=radar.time.time(),checked=0,status='active')
        self.assertEqual(radar.dashboard()['cards'][0]['estimate']['median'],110)
        self.raw['0']['price']=14
        self.assertEqual(radar.dashboard()['cards'][0]['previous'],20)
        self.raw.clear()
        result=radar.dashboard()
        self.assertEqual(result['history'],4)
        self.assertFalse(result['cards'])

    async def test_trade(self):
        result=await self.client.put('/api/radar/22',json={'purchase':120,'sold':170})
        self.assertEqual(result.status_code,200)
        self.assertEqual(radar.dashboard()['records']['22']['sold'],170)
        result=await self.client.put('/api/radar/22',json={},headers={'X-Kufar':'1'})
        self.assertEqual(result.status_code,400)

    async def test_photo(self):
        raw=io.BytesIO()
        Image.new('RGB',(16,20)).save(raw,'PNG')
        result=await self.client.post('/api/receipts/22',content=raw.getvalue())
        key=result.json()['key']
        self.assertEqual(radar.dashboard()['receipts']['22'],[key])
        image=await self.client.get('/api/receipts/'+key)
        self.assertEqual(image.headers['content-type'],'image/jpeg')
        self.assertEqual((await self.client.post('/api/receipts/22',content=b'test')).status_code,400)

    async def test_manual_requires_model_when_ai_disabled(self):
        snapshot={'options':{},'localAI':{'settings':{'enabled':False}},
                  'cards':[dict(id='44',text='',title='Дрель',photos=[])]}
        with patch.object(radar,'data',AsyncMock(return_value=snapshot)):
            result=await self.client.post('/api/radar-ai/44')
            self.assertEqual(result.status_code,400)
            self.assertIn('локальную модель',result.json()['detail'])

    async def test_ai_disabled(self):
        self.assertEqual((await self.client.post('/api/radar-ai/44')).status_code,400)

    async def test_vision_and_text_fallback(self):
        import local_report
        import json
        report=json.dumps(dict.fromkeys(local_report.FIELDS,'не указано'))
        for missing,expected,count in [(set(),'qwen3-vl:4b-instruct',3),
                ({'qwen3-vl:4b-instruct'},'qwen3:4b',0),
                ({'qwen3-vl:4b-instruct','qwen3:4b'},'qwen3:1.7b',0)]:
            calls=[]
            def handler(request):
                body=json.loads(request.content)
                name=body['model']
                calls.append(name)
                if request.url.path=='/api/show':
                    self.assertNotIn('images',body)
                    if name in missing:
                        return httpx.Response(404)
                    return httpx.Response(200,json={'capabilities':['vision'] if name=='qwen3-vl:4b-instruct' else []})
                self.assertEqual(len(body.get('images',[])),count)
                self.assertEqual(body['options']['num_gpu'],0)
                return httpx.Response(200,json={'response':report})
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler),base_url='http://localhost') as client:
                result=await local_report.analyse_lot(client,'Дрель',['a','b','c'],cpu=True)
            self.assertEqual(result['model'],expected)
            self.assertEqual(result['photos'],count)
            self.assertEqual(bool(result['warnings']),bool(missing))
            self.assertEqual(calls[0],'qwen3-vl:4b-instruct')

    async def test_adapter_not_sent_to_ollama(self):
        snapshot={'options':{},'localAI':{'settings':{'enabled':True},'status':{'model':'run-abc'}},
                  'cards':[dict(id='44',text='',title='Дрель',photos=[])]}
        with patch.object(radar,'data',AsyncMock(return_value=snapshot)),patch('httpx.AsyncClient') as client:
            mock=client.return_value.__aenter__.return_value
            mock.post.return_value=httpx.Response(404,request=httpx.Request('POST','http://localhost'))
            result=await self.client.post('/api/radar-ai/44')
            self.assertEqual(result.status_code,502)
            self.assertEqual([c.kwargs['json']['model'] for c in mock.post.call_args_list],['qwen3:4b','qwen3:1.7b'])
            self.assertIn('не установлена',result.json()['detail'])

    async def test_reject_remote_model(self):
        import local_report
        client=AsyncMock()
        client.post.return_value=httpx.Response(200,request=httpx.Request('POST','http://localhost'),
            json={'remote_host':'example.invalid'})
        with self.assertRaises(local_report.AnalysisError) as err:
            await local_report.analyse_lot(client,'Лот',['photo'])
        self.assertEqual(err.exception.status,400)
        self.assertEqual(client.post.await_count,1)

    async def test_local_analysis(self):
        snapshot={'options':{'localModel':'local'},'cards':[dict(id='44',text='',title='Дрель',photos=[])]}
        with patch.object(radar,'data',AsyncMock(return_value=snapshot)),patch('httpx.AsyncClient') as client:
            mock=client.return_value.__aenter__.return_value
            mock.post.side_effect=[httpx.Response(200,request=httpx.Request('POST','http://localhost'),json={}),
                httpx.Response(200,request=httpx.Request('POST','http://localhost'),json={
                    'response': '{"Модель":"Дрель","Комплектация":"кейс","Функции":"сверление",'
                                '"Состояние":"б/у","Дефекты":"нет","Риски":"нет",'
                                '"Вопросы":"есть гарантия?","Вердикт":"проверить"}'})]
            result=await self.client.post('/api/radar-ai/44')
            self.assertEqual(result.status_code,200)
            lines=result.json()['text'].splitlines()
            self.assertEqual(len(lines),8)
            self.assertEqual(lines[0],'Модель — Дрель')
            self.assertEqual(lines[-1],'Вердикт — проверить')
            self.assertEqual(mock.post.call_args.kwargs['json']['format']['type'],'object')
