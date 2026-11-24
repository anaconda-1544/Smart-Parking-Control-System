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
    def test_payment_log_distinguishes_rejection_success_and_retry(self):
        car = '12가3456'
        self.send('parking/gate/entry', {'car_num': car})
        self.send('parking/pay/query', {'car_num': car})
        quote = self.capture.messages[-1][1]
        payment = {'car_num': car, 'paid_fee': quote['fee'], 'session_id': quote['session_id']}

        with self.assertLogs('node1', level='INFO') as captured:
            self.send('parking/pay/done', {**payment, 'paid_fee': quote['fee'] - 1})
            self.assertFalse(self.db.get_active_session(car)['paid'])
            self.send('parking/pay/done', payment)
            self.send('parking/pay/done', payment)

        self.assertEqual(
            [record.getMessage().split(':', 1)[0] for record in captured.records],
            ['정산 거부', '사전 정산 완료', '중복 정산 확인'],
        )
        self.assertTrue(self.db.get_active_session(car)['paid'])

    def test_malformed_and_retained_messages_are_ignored(self):
        topic = 'parking/gate/entry'
        with self.assertLogs('node1', level='WARNING') as captured:
            malformed = types.SimpleNamespace(topic=topic, payload=b'{', retain=False)
            self.server.on_message(self.capture, None, malformed)
            for payload in [[], None, 1, {'car_num': []}, {'car_num': '<script>'}]:
                self.send(topic, payload)
            self.send(topic, {'car_num': '12가3456'}, retain=True)
        self.assertIn('잘못된 JSON 수신', captured.output[0])
        self.assertIn('retained 메시지 무시', captured.output[-1])
        self.assertEqual(self.capture.messages, [])
        self.assertEqual(self.db.sessions.all(), [])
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

    def test_slot_reset_and_dashboard_stats_events(self):
        c=self.server.app.test_client()
        self.send('parking/gate/entry',{'car_num':'12가3456'})
        self.assertEqual(c.get('/api/status').json['capacity']['entry_available'],2)
        res=c.post('/api/slot_reset',json={'slot_id':'A1'})
        self.assertEqual(res.status_code,200)
        status=c.get('/api/status').json
        self.assertEqual(status['capacity']['entry_available'],3)
        self.assertIn('today_revenue',status['stats'])
        self.assertTrue(len(status['events'])>=1)

if __name__=='__main__': unittest.main()
