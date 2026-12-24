import sqlite3,unittest
from unittest.mock import patch,MagicMock
import ml_core as ml
import model_desk as d
import gpu_runtime as gpu
import lora_int8

class Desk(unittest.TestCase):
    def setUp(self):
        db=self.db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(ml.SCHEMA)
        with db:
            ml.put(db,'settings',dict(ml.DEFAULTS,loraDevice='gpu',memory=12))
            ml.put(db,'training_adapter',lora_int8.ADAPTER)
            db.execute("INSERT INTO ml_items(uid,fingerprint,body) VALUES('123','h','{}')")

    def send(self,action,value=None,role=None):
        with self.db:d.change(self.db,dict(action=action,value=value,role=role))
        return d.policy(self.db)

    def test_profiles(self):
        self.assertEqual(d.policy(self.db)['mainDevice'],'gpu')
        for k in d.PROFILES:
            p=self.send('profile',k)
            self.assertEqual(d.mode(p),k)
        self.assertTrue(all(d.device(p,r)=='gpu' for r in d.ROLES))
        self.assertEqual(d.mode(self.send('settings',{'threads':1})),'custom')
        before=ml.config(self.db)
        for args in [('settings',{'memory':3}),('settings',{'threads':True}),('device','bad','main'),('profile','bad')]:
            with self.assertRaises(ValueError):self.send(*args)
        self.assertEqual(before,ml.config(self.db))

    def test_operations(self):
        for r in d.ROLES:
            self.assertFalse(d.allowed(self.send('device','off',r),r))
            self.assertTrue(d.allowed(self.send('start',None,r),r))
            self.assertFalse(d.allowed(self.send('stop',None,r),r))
            p=self.send('unload',None,r)
            self.assertFalse(d.allowed(p,r))
            self.assertTrue(d.allowed(self.send('restart',None,r),r))
        self.assertFalse(any(d.allowed(self.send('pause',True),r) for r in d.ROLES))
        self.assertTrue(self.send('pause',False)['enabled'])
        self.assertEqual(self.db.execute("SELECT uid FROM ml_items WHERE parsed IS NULL").fetchone(),('123',))

    def test_switch(self):
        name='run-111111111111'
        with patch.object(d,'inventory',return_value=({'main':[{'id':name}]},True)),patch.object(d.td,'available',return_value=True):
            with self.assertRaises(ValueError):self.send('version',name,'main')
            self.send('device','cpu','main')
            p=self.send('version',name,'main')
            self.assertEqual(p['main'],name)
            self.assertEqual(ml.setting(self.db,'training_previous')['adapter'],lora_int8.ADAPTER)
            self.assertEqual(self.db.execute('SELECT count(*) FROM ml_items').fetchone()[0],1)

    def test_strict_placement(self):
        with patch.object(gpu,'sample',return_value=dict(free=5000)),patch.object(d.httpx,'Client') as http:
            c=http.return_value.__enter__.return_value
            for r in ('backup','vision'):
                p=self.send('profile','gpu')
                opts=d.options(p,r,{})
                self.assertGreater(opts['num_gpu'],0)
                c.get.return_value.json.return_value=dict(models=[dict(name=p[r],size=8,size_vram=4)])
                with self.assertRaises(d.Wait):d.ensure(p,r,p[r],opts)
                self.assertTrue(all('prompt' not in x.kwargs['json'] for x in c.post.call_args_list))
                c.get.return_value.json.return_value=dict(models=[dict(name=p[r],size=8,size_vram=8)])
                self.assertEqual(d.ensure(p,r,p[r],opts),'GPU')
                p=self.send('device','cpu',r)
                self.assertEqual(d.options(p,r,{})['num_gpu'],0)
                with self.assertRaises(d.Wait):d.ensure(p,r,p[r],{})
