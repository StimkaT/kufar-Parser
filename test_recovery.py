import asyncio, json, sqlite3, tempfile, time, unittest
from unittest.mock import patch
import httpx, autoquote, retail

class Recovery(unittest.IsolatedAsyncioTestCase):
    async def test_persistent_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=tmp+'/test.db'
            db=sqlite3.connect(path)
            db.executescript(autoquote.SCHEMA)
            q='Makita HP1630'
            k='q:'+q.lower()
            task=((),path,'100',q,{},True)
            async def fail(client,h,*args):
                if h=='shop.by':return dict(failed=h,reason='429')
            with patch.object(retail,'_cache',{}),patch.object(retail,'source',side_effect=fail):
                self.assertEqual(await autoquote.Queue().process(k,task),'error')
                self.assertEqual(db.execute('select count(*) from quotes').fetchone()[0],0)
                with patch.object(retail,'source',return_value=None) as get:
                    self.assertEqual(await autoquote.Queue().process(k,task),'ok')
                    self.assertEqual({a.args[1] for a in get.await_args_list},{'shop.by'})
                self.assertEqual(db.execute('select count(*) from partial_search').fetchone()[0],0)
                self.assertEqual(json.loads(db.execute('select body from quotes').fetchone()[0])['status'],'not_found')
            db.close()

    async def test_transient(self):
        url='https://shop.by/'
        reply=httpx.Response(200,text='Ничего не найдено',request=httpx.Request('GET',url))
        with patch.object(httpx.AsyncClient,'get',side_effect=[httpx.ReadTimeout('t'),reply]) as get, patch.object(asyncio,'sleep'):
            self.assertIsNone(await retail.source(httpx.AsyncClient(),'shop.by','Makita HP1630'))
            self.assertEqual(get.await_count,2)

    async def test_unknown_page(self):
        with patch.object(httpx.AsyncClient,'get',return_value=httpx.Response(200,text='<html>Oops</html>',request=httpx.Request('GET','https://shop.by/'))):
            self.assertEqual((await retail._fetch(httpx.AsyncClient(),'shop.by','Makita HP1630',None))['reason'],'parse')

    def test_shop(self):
        page='<div data-label="name"><a class="ModelList__NameBlock">Дрель <b>Makita</b> HP1630</a><a data-link="/x" class="ModelList__PriceBlock" data-price="265,5">'
        self.assertEqual(list(retail.parse('shop.by',httpx.Response(200,text=page))),[('Дрель Makita HP1630','/x','265.5')])
