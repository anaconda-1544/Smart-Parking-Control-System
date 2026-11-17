import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch
NODE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(NODE))
from db_manager import DBManager

class Capture:
    def __init__(self): self.messages=[]
    def publish(self,topic,data,**kwargs): self.messages.append((topic,json.loads(data))); return types.SimpleNamespace(rc=0)

class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder=tempfile.TemporaryDirectory()
        with patch.dict(os.environ,{'PARKING_DB_PATH':str(Path(cls.folder.name)/'initial.json'),'PARKING_DISABLE_GPIO':'1'}):
            spec=importlib.util.spec_from_file_location('parking_server_test',NODE/'server.py')
            cls.server=importlib.util.module_from_spec(spec); spec.loader.exec_module(cls.server)
        cls.initial=cls.server.db
    @classmethod
    def tearDownClass(cls):
        cls.initial.close(); cls.folder.cleanup()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.db=DBManager(Path(self.temp.name)/'db.json'); self.addCleanup(self.db.close)
        self.server.db=self.db; self.capture=Capture()
        self.server.mqtt_client=self.capture
        for sid in self.db.slot_ids: self.db.update_slot_status(sid,'EMPTY',100)
    def send(self,topic,payload,retain=False):
        msg=types.SimpleNamespace(topic=topic,payload=json.dumps(payload).encode(),retain=retain)
        self.server.on_message(self.capture,None,msg)
    def test_entry_rejection_and_guidance(self):
        self.send('parking/gate/entry',{'car_num':'12가3456'})
        self.assertEqual(self.capture.messages[0],('parking/gate/control',{'cmd':'OPEN','reason':'ENTRY_OK'}))
        self.assertEqual(self.capture.messages[1][1]['slot_id'],'A1')
        self.send('parking/gate/entry',{'car_num':'12가3456'})
        self.assertEqual(self.capture.messages[-1][1]['cmd'],'DENY')
        self.assertEqual(len(self.db.sessions.all()),1)
    def test_complete_query_pay_exit(self):
        self.send('parking/gate/entry',{'car_num':'12가3456'})
        self.send('parking/pay/query',{'car_num':'12가3456'})
        quote=self.capture.messages[-1][1]
        self.assertEqual(set(quote)-{'session_id'},{'car_num','found','entry_time','duration_min','fee','paid'})
        self.send('parking/pay/done',{'car_num':'12가3456','paid_fee':quote['fee'],'session_id':quote['session_id']})
        self.send('parking/pay/query',{'car_num':'12가3456'})
        self.assertTrue(self.capture.messages[-1][1]['paid'])
        self.send('parking/gate/exit',{'car_num':'12가3456'})
        self.assertEqual(self.capture.messages[-1][1]['reason'],'EXIT_OK')
    def test_unpaid_exit_denied(self):
        self.send('parking/gate/entry',{'car_num':'12가3456'})
        self.send('parking/gate/exit',{'car_num':'12가3456'})
        self.assertEqual(self.capture.messages[-1][1],{'cmd':'DENY','reason':'UNPAID'})
    def test_malformed_and_retained_messages_are_ignored(self):
        for p in [[],None,1,{'car_num':[]},{'car_num':'<script>'}]:
            self.send('parking/gate/entry',p)
        self.send('parking/gate/entry',{'car_num':'12가3456'},retain=True)
        self.assertEqual(self.capture.messages,[]); self.assertEqual(self.db.sessions.all(),[])
    def test_api_capacity_and_auto_command(self):
        c=self.server.app.test_client()
        self.assertEqual(c.get('/api/status').json['capacity']['entry_available'],3)
        self.assertEqual(c.get('/').status_code,200)
        self.assertEqual(c.post('/api/fan_toggle',json={'mode':'AUTO'}).status_code,200)
        self.assertEqual(self.capture.messages[-1],('parking/env/control',{'fan_cmd':'AUTO','mode':'AUTO'}))
        self.assertEqual(c.post('/api/fan_toggle',json=[1]).status_code,400)
    def test_null_environment_values_are_not_fabricated(self):
        self.send('parking/env/warning',{'temp':None,'humi':None,'is_warning':False,'fan_on':False})
        self.assertFalse(self.server.env_state['sensor_ok'])
        self.assertIsNone(self.server.env_state['temp'])

if __name__=='__main__': unittest.main()
