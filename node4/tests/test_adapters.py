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
    def value(self):
        for idx, row in enumerate(FakeRow.all_rows):
            if not row.high and idx == FakeCol.pressed_row_index and self.bcm == FakeCol.pressed_bcm:
                return 0
        return 1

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


class FakeClient:
    def __init__(self, api, client_id):
        self.messages = []
        self.subscriptions = []
        self.running = False

    def username_pw_set(self, user, password):
        pass

    def connect_async(self, host, port, keepalive):
        self.host = host
        self.port = port

    def loop_start(self):
        self.running = True

    def subscribe(self, topic, qos):
        self.subscriptions.append((topic, qos))

    def publish(self, topic, data, qos):
        self.messages.append((topic, json.loads(data), qos))
        return FakePublishResult()

    def disconnect(self):
        self.running = False

    def loop_stop(self):
        self.running = False


class MQTTAdapterTests(unittest.TestCase):
    def test_publish_and_correlated_reply(self):
        cfg = load_config()
        cfg["request_timeout_seconds"] = 0.1
        fake_module = types.ModuleType("paho.mqtt.client")
        fake_module.Client = FakeClient
        fake_module.CallbackAPIVersion = types.SimpleNamespace(VERSION2=2)
        fake_module.MQTT_ERR_SUCCESS = 0
        mqtt_parent = types.ModuleType("paho.mqtt")
        mqtt_parent.client = fake_module
        paho = types.ModuleType("paho")
        paho.mqtt = mqtt_parent
        with patch.dict(sys.modules, {
            "paho": paho, "paho.mqtt": mqtt_parent,
            "paho.mqtt.client": fake_module
        }):
            backend = MQTTBackend(cfg)
            backend.start()
            self.assertTrue(backend._client.running)
            backend._on_connect(
                backend._client, None, None, types.SimpleNamespace(is_failure=False), None)
            self.assertIn(("parking/node4/payment/response", 1), backend._client.subscriptions)
            self.assertIn(("parking/node4/payment/result", 1), backend._client.subscriptions)

            def send_response(topic, rid, status, fee=None):
                message = {"request_id": rid, "status": status}
                if fee is not None:
                    message["fee"] = fee
                backend._on_message(
                    backend._client, None,
                    types.SimpleNamespace(topic=f"parking/node4/payment/{topic}",
                                          payload=json.dumps(message).encode()))

            send_response("response", "wrong", "pending", 1)
            send_response("response", "a1", "pending", 3000)
            self.assertEqual(backend.quote({"request_id": "a1", "plate": "1234"})["fee"], 3000)
            self.assertEqual(backend._client.messages[-1][0], "parking/node4/payment/request")
            send_response("result", "a1", "paid")
            self.assertEqual(backend.confirm({"request_id": "a1"})["status"], "paid")
            self.assertEqual(backend._client.messages[-1][0], "parking/node4/payment/confirm")
            self.assertIsNone(backend.quote({"request_id": "other", "plate": "1234"}))
            backend.stop()
            self.assertFalse(backend._client.running)


if __name__ == "__main__":
    unittest.main()
