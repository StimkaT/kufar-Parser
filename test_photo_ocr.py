import io, asyncio, sqlite3, unittest, tempfile, os
from pathlib import Path
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
import photo_ocr as p,ocr_traits as t,ml_core as ml,ml_match,market,favorites,radar
from contextlib import closing

class PhotoTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        for mod,key,name in [(p,'path','ocr'),(market,'PATH','market'),(favorites,'PATH','fav'),(radar,'DB','radar')]:
            self.enterContext(patch.object(mod,key,root/name))
        p.init()
        with closing(sqlite3.connect(market.PATH)) as db,db:
            db.execute("CREATE TABLE unread_lots(uid TEXT,card TEXT)")
            db.execute("INSERT INTO unread_lots VALUES('72',?)",(ml.pack(dict(gallery_urls=['https://rms.kufar.by/1','https://rms.kufar.by/2'])),))
        p.discover()
        app=FastAPI()
        app.include_router(p.router)
        self.client=self.enterContext(TestClient(app))
        self.headers={'x-kufar':'2'}
    def test_queue(self):
        cfg=p.defaults|dict(auto=False)
        self.assertEqual(p.info()['pending'],2)
        self.assertEqual(self.client.get('/photo-ocr.js').status_code,200)
        for i in [1,2]:p.store('https://rms.kufar.by/'+str(i),bytes([i]),'image/png')
        self.assertIsNone(p.next_task(cfg))
        self.assertEqual(p.next_task(p.defaults|dict(depth=1))[1],'https://rms.kufar.by/1')
        self.assertEqual(self.client.post('/api/ocr/72').status_code,403)
        self.assertEqual(self.client.post('/api/ocr/72',headers=self.headers).status_code,200)
        self.assertEqual(p.next_task(cfg)[0],'72')
        self.assertEqual(self.client.put('/api/ocr',headers=self.headers,json=cfg).status_code,200)
        p.init()
        self.assertFalse(p.info()['settings']['auto'])
    def test_evidence(self):
        h=p.store('https://rms.kufar.by/1',b'original','image/jpeg')
        report=t.extract([dict(text='NVIDIA RTX 3060 Ti',score=.94),dict(text='Купить 1500 BYN')])
        self.assertIn('Магазин',report['kind'])
        with p.db() as c:c.execute('UPDATE originals SET report=?',(ml.pack(report),))
        with closing(radar.database()) as db,db:
            cards={'72':dict(title='ПК RTX 3070',text='')}
            ml.enqueue(db,cards,1)
            db.commit()
            data=self.client.get('/api/ocr/72').json()
            self.assertTrue(data['pages'][0]['traits'][0]['conflict'])
            self.assertFalse(p.approvals())
            self.assertEqual(self.client.get('/api/ocr/photo/'+h).content,b'original')
            body=dict(key='Видеокарта',value='RTX 3060 Ti',hash=h,line=0)
            self.assertEqual(self.client.put('/api/ocr/72',headers=self.headers,json=body).status_code,200)
            p.init()
            cards['72']['ocr_confirmed']=p.approvals()['72']
            ml.enqueue(db,cards,2)
            db.commit()
            r=ml.json.loads(db.execute('SELECT body FROM ml_items').fetchone()[0])
            self.assertEqual(ml_match.features(r,{}, {})['facts']['Видеокарта'],'rtx 3060 ti')
            self.client.put('/api/ocr/72',headers=self.headers,json=body|dict(value=''))
            self.assertFalse(p.approvals())
    @unittest.skipUnless(os.getenv('CHECK_OCR'),'requires local OCR runtime')
    async def test_engine(self):
        from PIL import Image,ImageDraw,ImageFont
        im=Image.new('RGB',(800,240),'white')
        ImageDraw.Draw(im).multiline_text((20,30),'AMD Ryzen 5 5600X\nОЗУ 32 GB DDR4\nNVIDIA RTX 3060 Ti',font=ImageFont.truetype('C:/Windows/Fonts/arial.ttf',36),fill='black',spacing=14)
        buf=io.BytesIO()
        im.save(buf,'PNG')
        with p.db() as c:c.execute('INSERT INTO cfg VALUES(1,?)',(ml.pack(dict(cpu=100,free=1024,qwen=False)),))
        with patch.object(favorites,'download',return_value=(buf.getvalue(),'image/png')):
            task=asyncio.create_task(p.worker())
            try:
                for i in range(60):
                    await asyncio.sleep(1)
                    if p.info()['done'] and not p.info()['pending']:break
                self.assertEqual(p.info()['done'],1)
                pages=p.view('72')['pages']
                self.assertEqual(len(pages),1)
                found={x['key']:x['value'] for x in pages[0]['traits']}
                self.assertEqual(found,{'Видеокарта':'RTX 3060 Ti','ОЗУ':'32 GB','Тип памяти':'DDR4','Процессор':'Ryzen 5 5600X'})
                self.assertEqual(p.raw_photo(pages[0]['hash'])[0],buf.getvalue())
            finally:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
