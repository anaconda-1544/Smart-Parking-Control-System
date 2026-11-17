"""Check the Pi GPIO and MQTT adapters without requiring physical devices."""
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hardware import RealHardware
from main import load_config
from transport import MQTTTransport


class FakePin:
    def __init__(self, pin, *args, **kwargs):
        self.pin = pin
        self.kwargs = kwargs
        self.value = False
        self.closed = False

    def on(self):
        self.value = True

    def off(self):
        self.value = False

    def blink(self, **kwargs):
        self.value = True

    def close(self):
        self.closed = True


class FakeDistance(FakePin):
    def __init__(self, *args, **kwargs):
        super().__init__(kwargs["echo"])
        self.distance = 0.35
        self.kwargs = kwargs


class FakeDHT:
    def __init__(self, pin, use_pulseio=True):
        self.pin = pin
        self.use_pulseio = use_pulseio
        self.temperature = 30.5
        self.humidity = 61.2
        self.exited = False

    def exit(self):
        self.exited = True


class GPIOAdapterTests(unittest.TestCase):
    def test_real_gpio_reads_and_safely_closes(self):
        config = load_config()
        gpiozero = types.ModuleType("gpiozero")
        gpiozero.DistanceSensor = FakeDistance
        gpiozero.LED = FakePin
        gpiozero.OutputDevice = FakePin
        gpiozero.PWMOutputDevice = FakePin
        board = types.ModuleType("board")
        board.D4 = "BCM4"
        dht = types.ModuleType("adafruit_dht")
        dht.DHT22 = FakeDHT
        with patch.dict(sys.modules, {
            "gpiozero": gpiozero, "board": board, "adafruit_dht": dht
        }):
            hardware = RealHardware(config)
            self.assertEqual(hardware.read_distance_cm("A1"), 35.0)
            self.assertEqual(hardware.sensors["A1"].kwargs["trigger"], 23)
            self.assertEqual(hardware.sensors["A1"].kwargs["echo"], 24)
            self.assertEqual(hardware.read_environment(), (30.5, 61.2))
            self.assertFalse(hardware.dht.use_pulseio)
            hardware.set_spot_led("A1", True)
            hardware.set_fan(True)
            self.assertTrue(hardware.fan.value)
            self.assertTrue(hardware.leds["A1"].value)
            hardware.close()
            self.assertFalse(hardware.fan.value)
            self.assertTrue(hardware.fan.closed)
            self.assertTrue(hardware.sensors["A1"].closed)
            self.assertTrue(hardware.dht.exited)


class FakePublishResult:
    def wait_for_publish(self, timeout=None):
        return None


class FakeMQTTClient:
    def __init__(self, api_version, client_id):
        self.client_id = client_id
        self.messages = []
        self.subscriptions = []
        self.running = False
        self.will = None

    def will_set(self, topic, payload, qos, retain):
        self.will = topic, payload, qos, retain

    def connect_async(self, host, port, keepalive):
        self.host = host
        self.port = port

    def loop_start(self):
        self.running = True

    def subscribe(self, topic, qos):
        self.subscriptions.append((topic, qos))

    def publish(self, topic, payload, qos=0, retain=False):
        self.messages.append((topic, payload, qos, retain))
        return FakePublishResult()

    def disconnect(self):
        self.running = False

    def loop_stop(self):
        self.running = False


class FakeVersion:
    VERSION2 = 2


class MQTTAdapterTests(unittest.TestCase):
    def test_mqtt_connect_publish_commands_and_disconnect(self):
        paho = types.ModuleType("paho")
        mqtt = types.ModuleType("paho.mqtt")
        client_module = types.ModuleType("paho.mqtt.client")
        client_module.Client = FakeMQTTClient
        client_module.CallbackAPIVersion = FakeVersion
        mqtt.client = client_module
        paho.mqtt = mqtt
        cfg = load_config()
        received = []
        with patch.dict(sys.modules, {
            "paho": paho,
            "paho.mqtt": mqtt,
            "paho.mqtt.client": client_module
        }):
            transport = MQTTTransport(cfg, lambda payload: received.append(payload) or True)
            self.assertEqual(transport.client.will[0], "parking/node3/status")
            self.assertTrue(transport.client.will[3])
            transport.start()
            transport._on_connect(
                transport.client, None, None,
                types.SimpleNamespace(is_failure=False), None)
            self.assertEqual(transport.client.subscriptions,
                             [("parking/env/control", 1), ("parking/slot/guide", 1)])
            transport.publish({"spots": {"A1": {"occupied": True, "distance_cm": 10, "sensor_ok": True}}, "temperature_c": 31, "humidity_percent": 55, "fan_on": True}, [])
            topics = [m[0] for m in transport.client.messages]
            self.assertIn("parking/slot/status", topics)
            self.assertIn("parking/env/warning", topics)
            msg = types.SimpleNamespace(
                topic="parking/env/control", payload=b'{"fan_cmd":"ON","mode":"MANUAL"}')
            transport._on_message(transport.client, None, msg)
            self.assertEqual(received, [{"fan_cmd": "ON", "mode": "MANUAL"}])
            msg.payload = b"{not-json}"
            transport._on_message(transport.client, None, msg)
            self.assertEqual(len(received), 1)
            transport.stop()
            self.assertFalse(transport.client.running)
            self.assertEqual(transport.client.messages[-1][0], "parking/node3/status")
            self.assertTrue(transport.client.messages[-1][3])


if __name__ == "__main__":
    unittest.main()
