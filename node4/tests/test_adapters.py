"""Mock Pi GPIO/LCD and paho MQTT clients; no external libraries or hardware."""
import json
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hardware import MatrixKeypad, RaspberryPiKiosk
from main import load_config
from transport import MQTTBackend


class FakeRow:
    all_rows = []

    def __init__(self, bcm, active_high, initial_value):
        self.bcm = bcm
        self.high = initial_value
        self.closed = False
        FakeRow.all_rows.append(self)

    def off(self):
        self.high = False

    def on(self):
        self.high = True

    def close(self):
        self.closed = True


class FakeCol:
    pressed_bcm = None
    pressed_row_index = None
    rows_pin_bcm = ()

    def __init__(self, bcm, pull_up):
        self.bcm = bcm
        self.closed = False

    @property
    def is_active(self):
        for idx, row in enumerate(FakeRow.all_rows):
            if not row.high and idx == FakeCol.pressed_row_index and self.bcm == FakeCol.pressed_bcm:
                return True
        return False

    def close(self):
        self.closed = True


class FakeLCD:
    def __init__(self, **kwargs):
        self.params = kwargs
        self.text = ""
        self.cursor_pos = None
        self.closed = False

    def clear(self):
        self.text = ""

    def write_string(self, text):
        self.text += text

    def close(self, clear=True):
        self.closed = True


class KioskAdapterTests(unittest.TestCase):
    def test_matrix_scans_key_and_safe_closes(self):
        cfg = load_config()
        FakeRow.all_rows = []
        FakeCol.pressed_row_index = 1
        FakeCol.pressed_bcm = cfg["keypad"]["cols_bcm"][2]
        gpio = types.ModuleType("gpiozero")
        gpio.OutputDevice = FakeRow
        gpio.DigitalInputDevice = FakeCol
        with patch.dict(sys.modules, {"gpiozero": gpio}):
            matrix = MatrixKeypad(cfg["keypad"]["rows_bcm"], cfg["keypad"]["cols_bcm"])
            self.assertEqual(matrix.scan_once(), "6")
            self.assertTrue(all(row.high for row in matrix.rows))
            matrix.close()
            self.assertTrue(all(row.closed for row in matrix.rows))
            self.assertTrue(all(col.closed for col in matrix.cols))
        FakeCol.pressed_bcm = None
        FakeCol.pressed_row_index = None

    def test_lcd_initialization_and_display(self):
        cfg = load_config()
        FakeRow.all_rows = []
        FakeCol.pressed_row_index = None
        FakeCol.pressed_bcm = None
        gpio = types.ModuleType("gpiozero")
        gpio.OutputDevice = FakeRow
        gpio.DigitalInputDevice = FakeCol
        rplcd = types.ModuleType("RPLCD")
        rplcd_i2c = types.ModuleType("RPLCD.i2c")
        rplcd_i2c.CharLCD = FakeLCD
        with patch.dict(sys.modules, {
            "RPLCD": rplcd, "RPLCD.i2c": rplcd_i2c, "gpiozero": gpio
        }):
            ui = RaspberryPiKiosk(cfg)
            self.assertEqual(ui.lcd.params["address"], 0x27)
            ui.show("HELLO", "FEE 1500")
            self.assertIn("HELLO", ui.lcd.text)
            self.assertIn("FEE 1500", ui.lcd.text)
            lcd = ui.lcd
            ui.close()
            self.assertTrue(lcd.closed)


class FakePublishResult:
    rc = 0
    def wait_for_publish(self, timeout=None): pass
    def is_published(self): return True


class FakeClient:
    def __init__(self, api, client_id):
        self.messages, self.subscriptions = [], []
        self.running, self.paid, self.accept_payment = False, False, True
    def username_pw_set(self, user, password): pass
    def connect_async(self, host, port, keepalive): pass
    def loop_start(self): self.running = True
    def subscribe(self, topic, qos):
        self.subscriptions.append((topic, qos))
        return 0, 7
    def publish(self, topic, data, qos, retain=False):
        data = json.loads(data)
        self.messages.append((topic, data, qos))
        if topic.endswith('/done') and self.accept_payment:
            self.paid = True
        if topic.endswith('/query'):
            response = {'car_num': data['car_num'], 'found': True, 'paid': self.paid,
                        'fee': 1100, 'entry_time': '10:00', 'duration_min': 1}
            self.on_message(self, None, types.SimpleNamespace(
                topic='parking/pay/response', payload=json.dumps(response).encode(), retain=False))
        return FakePublishResult()
    def disconnect(self): self.running = False
    def loop_stop(self): self.running = False


class MQTTAdapterTests(unittest.TestCase):
    def setUp(self):
        cfg = load_config()
        cfg['request_timeout_seconds'] = .05
        cfg['connection_timeout_seconds'] = .05
        self.cfg = cfg
        module = types.ModuleType('paho.mqtt.client')
        module.Client = FakeClient
        module.CallbackAPIVersion = types.SimpleNamespace(VERSION2=2)
        module.MQTT_ERR_SUCCESS = 0
        parent = types.ModuleType('paho.mqtt'); parent.client = module
        paho = types.ModuleType('paho'); paho.mqtt = parent
        self.patcher = patch.dict(sys.modules, {'paho': paho, 'paho.mqtt': parent, 'paho.mqtt.client': module})
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.backend = MQTTBackend(cfg)
        self.backend.start()
        self.addCleanup(self.backend.stop)
        self.backend._on_connect(self.backend._client, None, None, types.SimpleNamespace(is_failure=False), None)
        self.assertFalse(self.backend._online.is_set())
        self.backend._on_subscribe(self.backend._client, None, 7, [types.SimpleNamespace(is_failure=False)], None)

    def test_query_done_and_requery_use_team_topics(self):
        req = {'request_id': 'abc', 'plate': '12가3456'}
        self.assertEqual(self.backend.quote(req)['fee'], 1100)
        self.assertEqual(self.backend.confirm(req)['status'], 'paid')
        messages = self.backend._client.messages
        self.assertEqual([m[0] for m in messages], ['parking/pay/query', 'parking/pay/done', 'parking/pay/query'])
        self.assertEqual(messages[0][1], {'car_num': '12가3456'})
        self.assertEqual(messages[1][1]['paid_fee'], 1100)
        self.assertNotIn('request_id', messages[1][1])

    def test_puback_is_not_payment_success(self):
        req = {'request_id': 'abc', 'plate': '12가3456'}
        self.backend.quote(req)
        self.backend._client.accept_payment = False
        self.assertIsNone(self.backend.confirm(req))

    def test_confirm_without_quote_is_rejected(self):
        self.assertEqual(self.backend.confirm({'request_id': 'bad', 'plate': '12가3456'})['status'], 'failed')
        self.assertEqual(self.backend._client.messages, [])

    def test_connection_status_requires_mqtt_subscription_and_node1_status(self):
        with patch.object(self.backend, '_sessions', return_value=[]) as sessions:
            self.assertTrue(self.backend.is_connected_to_node1())
            sessions.assert_called_once_with(timeout=1)
        with patch.object(self.backend, '_sessions', side_effect=OSError):
            self.assertFalse(self.backend.is_connected_to_node1())
        self.backend._on_disconnect(None, None, None, None, None)
        with patch.object(self.backend, '_sessions') as sessions:
            self.assertFalse(self.backend.is_connected_to_node1())
            sessions.assert_not_called()

    def test_ignore_retained_foreign_and_malformed_replies(self):
        self.backend._pending_car = '12가3456'
        for payload, retained in [(b'[]', False), (b'bad', False),
            (json.dumps({'car_num':'other','found':True,'paid':True,'fee':1100,'entry_time':'x','duration_min':1}).encode(),False),
            (json.dumps({'car_num':'12가3456','found':True,'paid':True,'fee':1100,'entry_time':'x','duration_min':1}).encode(),True)]:
            self.backend._on_message(None, None, types.SimpleNamespace(topic='parking/pay/response', payload=payload, retain=retained))
        self.assertIsNone(self.backend._reply)

    def test_suffix_collision_never_pays_arbitrary_car(self):
        self.backend._sessions = lambda: [{'car_num':'12가3456','state':'PARKED'}, {'car_num':'34나3456','state':'PARKED'}]
        reply = self.backend.quote({'request_id':'abc','plate':'3456'})
        self.assertEqual(reply['status'], 'ambiguous')
        self.assertEqual(len(reply['candidates']), 2)
        self.assertEqual(self.backend._client.messages, [])

    def test_unique_suffix_is_resolved(self):
        self.backend._sessions = lambda: [{'car_num':'12가3456','state':'PARKED'}]
        reply = self.backend.quote({'request_id':'abc','plate':'3456'})
        self.assertEqual(reply['car_num'], '12가3456')


if __name__ == '__main__':
    unittest.main()
