import asyncio
import unittest
from unittest.mock import patch
import httpx
import app
import radar


class SnapshotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        radar.invalidate()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app.app),base_url='http://test')

    async def asyncTearDown(self):
        await self.client.aclose()
        radar.invalidate()

    async def test_coalesce_and_etag(self):
        with patch.object(radar,'dashboard',return_value={'cards':[]}) as call:
            a,b = await asyncio.gather(*(self.client.get('/api/radar') for _ in range(2)))
            self.assertEqual(call.call_count,1)
            self.assertEqual(a.json(),b.json())
            hit = await self.client.get('/api/radar',headers={'If-None-Match':a.headers['etag']})
            self.assertEqual((hit.status_code,hit.content),(304,b''))
            call.return_value = {'cards':[{'id':'1'}]}
            fresh = await self.client.get('/api/radar',headers={'X-Radar-Fresh':'1'})
            self.assertNotEqual(a.headers['etag'],fresh.headers['etag'])
            self.assertEqual(call.call_count,2)

    async def test_invalidation_during_refresh(self):
        with patch.object(radar,'dashboard',side_effect=[{'n':1},{'n':2},{'n':3}]) as call:
            first = await radar.snapshot()
            with patch.object(radar,'_REFRESH',0):
                self.assertIs(await radar.snapshot(),first)
                radar.invalidate()
            second = await radar.snapshot()
            self.assertEqual(second[0],{'n':3})
            self.assertEqual(call.call_count,3)

    async def test_error_recovery(self):
        with patch.object(radar,'dashboard',side_effect=[ValueError(),{'cards':[]}] ):
            with self.assertLogs(level='ERROR'),self.assertRaises(ValueError):
                await radar.snapshot()
            self.assertEqual((await radar.snapshot())[0],{'cards':[]})

    async def test_summary_preserves_counts(self):
        feed=dict(ads=[{'ad_id':'42'}],found=1,market_stats={'purchase':1},reset_at='fresh')
        with patch.object(app,'states',{}):
            data=app.status_page('mkt_a',0,40,-1,'',None,feed,summary_only=True)
            self.assertEqual((data['ads'],data['found'],data['market_stats']['purchase']),([],1,1))
            self.assertEqual(app.status_page('mkt_a',0,40,-1,'',None,feed)['ads'],feed['ads'])
