import os
import unittest
from unittest.mock import patch, Mock
import lora_int8
from lora_session import Session


class TestInt8(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, KUFAR_LORA_FP32="0")
        env.start()
        self.addCleanup(env.stop)

    def test_limit(self):
        s = Session()
        a = lora_int8.ADAPTER
        self.assertFalse(s.ready(a, 12, 7.99, 1))
        self.assertTrue(s.ready(a, 12, 8, 1))
        self.assertFalse(s.ready(a, 12, 8, 12))
        self.assertFalse(s.ready("other", 12, 8, 1))
        self.assertTrue(s.ready("other", 12, 11, 1))

    def test_rollback(self):
        with patch.dict(os.environ, KUFAR_LORA_FP32="1"):
            self.assertFalse(Session().ready(lora_int8.ADAPTER, 12, 8, 1))
            self.assertTrue(Session().ready(lora_int8.ADAPTER, 12, 11, 1))

    def test_command(self):
        for name, mode in [(lora_int8.ADAPTER,"int8"), ("other","fp32")]:
            with patch("lora_session.subprocess.Popen") as popen:
                child = popen.return_value
                child.stdout.readline.return_value = b'{"outputs":["{}"]}'
                self.assertEqual(Session().predict(name,[{}],600),["{}"])
                self.assertEqual(popen.call_args.args[0][-3:],["serve",name,mode])
