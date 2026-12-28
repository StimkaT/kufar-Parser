import asyncio
import sqlite3
from contextlib import closing
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock
from types import SimpleNamespace
import autoquote as a
import radar


class Reprice(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'radar-valuation.sqlite3'
        self.q=a.Queue()
        self.row=dict(id='1',title='Makita HP1630',photos=[],text='',aiEligible=True,
                      identity='full',valuation=a.NONE,retailQuery='Makita HP1630')
        self.request=SimpleNamespace(headers={'x-kufar':'2'})
        self.state=dict(cards=[self.row],records={})
        for obj,name,value in [
            (a,'queue',self.q),(radar,'DB',self.path.with_name('radar.db')),
            (radar,'data',AsyncMock(return_value=self.state)),
            (radar,'_reprice_policy',lambda:dict(enabled=True,gpu=False)),
            (radar.ai_scope,'ready',lambda *_:True)]:
            p=patch.object(obj,name,value)
            p.start()
            self.addCleanup(p.stop)
        self.query=self.row['retailQuery']
        self.q.remember(self.path,self.query,dict(at=time.time(),offers=[]))

    def status(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript(a.ml_core.SCHEMA)
            cards={'1':self.row}
            inputs=self.q.inputs(db,self.path,cards,{})
            return self.q.plan(inputs,cards,{})

    async def test_force_cached_and_duplicate(self):
        self.assertEqual(self.status()['unpriced'],1)
        started=asyncio.Event()
        finish=asyncio.Event()
        async def lookup(query,refresh):
            self.assertTrue(refresh)
            started.set()
            await finish.wait()
            return dict(at=time.time(),price=100,offers=[])
        with patch.object(a.retail,'lookup',side_effect=lookup) as search:
            first=asyncio.create_task(radar.reprice('1',self.request))
            await asyncio.wait_for(started.wait(),3)
            self.assertEqual(await radar.reprice('1',self.request),dict(status='busy'))
            self.assertEqual(await self.q.urgent(self.path,self.row,self.query,True),'busy')
            finish.set()
            self.assertEqual(await first,dict(status='ok'))
            search.assert_awaited_once()
        self.assertEqual(self.status()['done'],1)
        with patch.object(a.retail,'lookup',return_value=dict(error=True)):
            self.assertEqual(await radar.reprice('1',self.request),dict(status='error'))
        self.assertEqual(self.status()['done'],1)
        self.assertTrue(self.row['refreshError'])
        self.assertEqual(self.row['autoQuote']['price'],100)

    async def test_scope_and_manual(self):
        with patch.object(a.retail,'lookup') as search:
            for field,value in [('aiEligible',False),('valuation','Ручная оценка')]:
                with patch.dict(self.row,{field:value}),self.assertRaises(radar.HTTPException) as ctx:
                    await radar.reprice('1',self.request)
                self.assertEqual(ctx.exception.status_code,409)
            self.q.limits={'1':time.time()-1}
            with self.assertRaises(radar.HTTPException):
                await radar.reprice('1',self.request)
            search.assert_not_called()

    async def test_recognize_then_search(self):
        self.row['retailQuery']=None
        async def recognize(row,cpu):
            self.row['retailQuery']=self.query
            return dict(brand='Makita',model='HP1630')
        with patch.object(a.desk,'current',return_value=None),patch.object(a,'recognize',side_effect=recognize), \
             patch.object(a.retail,'lookup',return_value=dict(at=time.time(),price=100,offers=[])) as search:
            self.assertEqual(await radar.reprice('1',self.request),dict(status='ok'))
            search.assert_awaited_once_with(self.query,refresh=True)
        self.assertEqual(self.status()['done'],1)

    async def test_part_never_uses_whole_product_price(self):
        self.row['pricing']={'kind':'part'}
        with patch.object(a.desk,'current',return_value=None),patch.object(a,'recognize',return_value={}), \
             patch.object(a.retail,'lookup') as search:
            self.assertEqual(await radar.reprice('1',self.request),dict(status='excluded'))
            search.assert_not_called()
        self.assertEqual(self.status()['unpriced'],1)

    async def test_store_failure_after_new_recognition(self):
        row=self.row
        row.update(title="Дрель",retailQuery=None,pricing=dict(kind="",query=None))
        with patch.object(a.desk,"current",return_value=None),patch.object(a,"recognize",return_value=dict(brand="Makita",model="HP1630")):
            await self.q.urgent(self.path,row,None,True)
        self.status()
        self.q.apply(row,row["pricing"],{})
        row["retailQuery"]=row["pricing"]["query"]
        self.assertEqual(row["retailQuery"],self.query)
        with patch.object(a.retail,"lookup",return_value=dict(error=True)):
            await self.q.urgent(self.path,row,self.query,True)
        self.assertEqual(self.status()["unpriced"],1)
        self.assertTrue(row["refreshError"])
