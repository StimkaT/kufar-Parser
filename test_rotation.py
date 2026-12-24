import asyncio
import unittest
from unittest.mock import AsyncMock, patch

import lot_queue
import market
import traffic


class Rotation(unittest.IsolatedAsyncioTestCase):
    def test_busy_favorites_and_retries(self):
        lots = lot_queue.Inventory()
        lots.periods['favorite'] = 1
        lots['favorite'] = [(False,1,1)]
        lots['retry'] = [(True,2,1)]
        lots['old'] = [(True,3,1)]
        for fid,category in [(4,'a'),(5,'a'),(6,'b'),(7,'c')]:
            lots[str(fid)] = [(True,fid,None)]
            lots.categories[fid] = category
        schedule = lot_queue.Schedule()
        schedule.retry['retry'] = 1
        seen = []
        for i in range(32):
            uid = schedule.choose(lots,9000+i*10,2)
            seen.append(uid)
            if uid and uid.isdigit():
                del lots[uid]
        self.assertEqual([u for u in seen if u and u.isdigit()],['4','6','7','5'])
        self.assertIn('favorite',seen)
        self.assertIn('retry',seen)
        self.assertIn('old',seen)

    async def test_backoff(self):
        schedule = lot_queue.Schedule()
        with patch.object(lot_queue.tracking,'fetch',AsyncMock(return_value=('error',{}))), patch.object(lot_queue.tracking,'check',AsyncMock()),patch.object(lot_queue.time,'time',return_value=100):
            for expected in [300,600,1200,1800,1800]:
                await schedule.process(None,'17',[(True,1,None)])
                self.assertEqual(schedule.retry['17'],100+expected)

    def test_status(self):
        for known,status,live,withdrawn in [
            ('active','active',True,False),('active','error',False,False),
            ('active','missing',False,False),('absent','error',False,True),
            ('sold','sold',False,True),('expired','expired',False,True),
            ('removed','removed',False,True),('unknown','saved',False,False)]:
            m=market.measure({'published_ts':1},dict(known=known,status=status))
            self.assertEqual((m['live'],m['withdrawn'],m['verified']),(live,withdrawn,live or withdrawn))
