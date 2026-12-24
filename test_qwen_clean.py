import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from qwen_clean import Validator, invalid, parsed_ok
from train_passport import log_step


class CleanTests(unittest.TestCase):
    def setUp(self):
        self.v=Validator([dict(answer={'бренд':'Bosch','класс':'брендовый'})],[])

    def test_numeric(self):
        for k in ('мощность','объём','давление','озу','размер'):
            self.assertTrue(invalid(k,'Импакт','',{}))
            self.assertFalse(invalid(k,'12','',{}))
        self.assertFalse(parsed_ok('мощность','Импакт','Импакт','',{}))

    def test_model(self):
        for s in ('Дрель Bosch','дрель','BOSCH','a b c d e','a'*36):
            self.assertTrue(invalid('модель',s,'Дрель Bosch',{'тип':'дрель','бренд':'Bosch'}))

    def test_cleanup(self):
        row=dict(source='5k',title='Дрель BOSCH',description='',
                 answer={'тип':'Дрель','модель':'Bosch','мощность':'Импакт','артикул':'Дрель'})
        result,reason,_=self.v.clean(row)
        self.assertEqual(reason,'')
        self.assertEqual(result['answer'],{'тип':'Дрель','бренд':'BOSCH','класс':'брендовый'})
        self.assertFalse(self.v.brands('Патрон для Bosch'))
        self.assertFalse(self.v.brands('Boschman'))

    def test_signal(self):
        for text in ('18 В','Bosch','модель XYZ'):
            row=dict(source='5k',title='Дрель',description=text,answer={'тип':'Дрель'})
            self.assertEqual(self.v.clean(row)[1],'type_only_signal')

    def test_observability(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            model=Mock()
            model.save_pretrained.side_effect=lambda p,**kw:p.mkdir()
            tokenizer=Mock()
            losses=[]
            for step in range(1,504):
                losses.append(float(step))
                score=log_step(root,step,losses,lambda:0.25,model,tokenizer,500,25,step==503)
            rows=[json.loads(line) for line in (root/'loss.jsonl').read_text().splitlines()]
            self.assertEqual([r['step'] for r in rows],list(range(25,501,25))+[503])
            self.assertEqual((rows[0]['train_loss'],rows[-1]['train_loss'],score),(13,502,0.25))
            self.assertTrue((root/'checkpoint-500').is_dir())
            self.assertEqual(model.train.call_count,21)
            tokenizer.save_pretrained.assert_called_once()
