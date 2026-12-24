import json
import sqlite3
import unittest

import ml_core as ml
import parse_queue
import passport_versions as versions


class PassportInputs(unittest.TestCase):
    def setUp(self):
        db=self.db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(ml.SCHEMA)
        parse_queue.init(db)
        ml.put(db,'training_adapter','run-test')
        self.card=dict(title='Телефон',price=100,text='a'*1600)
        self.update()
        self.h=self.item()[0]
        versions.record(db,'x',self.h,'run-test')
        db.execute("""UPDATE ml_items SET parsed='{"тип":"телефон"}',vector=X'FF',result='{"ok":1}'""")
        db.execute("INSERT INTO ml_labels VALUES('x','','fix','manual',1)")
        db.execute("INSERT INTO passport_backup SELECT uid,fingerprint,'legacy',parsed,result FROM ml_items")
        db.commit()

    def update(self,**changes):
        self.card.update(changes)
        with self.db:
            return ml.enqueue(self.db,{'x':self.card},100 if not changes else 200)

    def item(self):
        return self.db.execute('SELECT fingerprint,parsed,vector,result,created FROM ml_items').fetchone()

    def test_price(self):
        self.assertEqual(self.update()['x'],{'ok':1})
        original=self.item()
        rev=ml.setting(self.db,'revision')
        self.assertEqual(self.update(price=90),{})
        h,p,v,r,t=self.item()
        self.assertNotEqual(h,self.h)
        self.assertNotEqual(rev,ml.setting(self.db,'revision'))
        self.assertEqual((p,v,r,t),(original[1],original[2],None,100))
        self.assertEqual(self.db.execute('SELECT fingerprint,result FROM passport_backup').fetchone(),(h,None))
        self.assertEqual(self.db.execute('SELECT fingerprint FROM passport_source').fetchone(),(h,))
        self.assertFalse(list(versions.pending(self.db,0,'run-test')))
        self.assertEqual(json.loads(self.db.execute('SELECT body FROM ml_items').fetchone()[0])['price'],90)

    def test_specs_and_retry(self):
        self.db.execute("INSERT INTO parse_retry VALUES('x',?,1,'invalid_json',300)",(self.h,))
        orig=self.item()
        self.update(specs={'цвет':'белый'},ocr_confirmed={'объём':'64'},posted=111)
        h,p,v,r,t=self.item()
        self.assertEqual((p,v,r,t),(orig[1],orig[2],None,100))
        self.assertEqual(self.db.execute('SELECT fingerprint,due FROM parse_retry').fetchone(),(h,300))
        self.update(title='Компьютер')
        self.assertEqual(self.item()[1:],(None,None,None,200))
        self.assertFalse(list(self.db.execute('SELECT * FROM parse_retry')))
        self.assertEqual(self.db.execute('SELECT value FROM ml_labels').fetchone(),('manual',))
        self.assertEqual(len(list(versions.pending(self.db,0,'run-test'))),1)

    def test_text_limits(self):
        self.update(text='a'*1500+'b')
        self.assertTrue(self.item()[1])
        self.update(text='a'*600+'b')
        self.assertEqual(self.item()[1:3],(None,b'\xff'))
        self.update(text='a'*599+'b')
        self.assertIsNone(self.item()[2])

    def test_inflight(self):
        row=self.card.copy()
        self.db.execute('UPDATE ml_items SET parsed=NULL')
        self.db.execute('DELETE FROM passport_source')
        self.update(price=80)
        self.assertTrue(versions.save(self.db,'x',self.h,'run-test',{'ok':1},input_row=row))
        self.update(text='new')
        self.assertFalse(versions.save(self.db,'x',self.h,'run-test',{'ok':1},input_row=row))
        self.assertIsNone(self.item()[1])
