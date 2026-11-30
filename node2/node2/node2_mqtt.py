import json
import threading
from datetime import datetime
import paho.mqtt.client as mqtt


class ParkingMQTT:

    def __init__(self, broker="localhost", port=1883):
        self.broker = broker
        self.port = port
        self.ready = threading.Event()
        self.response_event = threading.Event()
        self.response = None
        self.pending = False
        self.lock = threading.Lock()

        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2
        )

        self.client.on_connect = self.on_connect
        self.client.on_subscribe = self.on_subscribe
        self.client.on_message = self.on_message
        self.client.on_disconnect = self.on_disconnect

    def on_connect(self, client, userdata, flags,
                   reason_code, properties):
        if reason_code == 0:
            client.subscribe("parking/gate/control", qos=1)
        else:
            print("MQTT connection failed:", reason_code)

    def on_subscribe(self, client, userdata, mid,
                     reason_codes, properties):
        if reason_codes and not any(
            code.is_failure for code in reason_codes
        ):
            self.ready.set()
            print("MQTT connected and subscribed.")

    def on_disconnect(self, client, userdata, flags,
                      reason_code, properties):
        self.ready.clear()

    def on_message(self, client, userdata, message):
        if message.retain:
            return

        try:
            data = json.loads(
                message.payload.decode("utf-8")
            )

            if not isinstance(data, dict):
                return

            if data.get("cmd") not in ("OPEN", "DENY"):
                return

            if data.get("reason") == "EMERGENCY":
                if data.get("cmd") == "OPEN":
                    print("EMERGENCY OPEN RECEIVED!", flush=True)
                return

            with self.lock:
                if not self.pending:
                    return

                self.response = data
                self.pending = False
                self.response_event.set()

        except (ValueError, UnicodeError) as e:
            print("MQTT message error:", e)

    def connect(self):
        self.client.connect(self.broker, self.port, 60)
        self.client.loop_start()

        if not self.ready.wait(5):
            self.close()
            raise RuntimeError("MQTT connection timeout")

    def request(self, plate, mode="entry"):
        if not self.ready.is_set():
            print("MQTT not connected.")
            return None

        if mode not in ("entry", "exit"):
            raise ValueError("Invalid gate mode")

        topic = f"parking/gate/{mode}"

        payload = {
            "car_num": plate,
            "timestamp": datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            )
        }

        with self.lock:
            if self.pending:
                return None

            self.response = None
            self.response_event.clear()
            self.pending = True

        try:
            info = self.client.publish(
                topic,
                json.dumps(payload, ensure_ascii=False),
                qos=1
            )

            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                print("MQTT publish failed.")
                return None

            print("MQTT SENT:", payload)
            print("Waiting for Node1 response...")

            if not self.response_event.wait(15):
                print("SERVER TIMEOUT")
                return None

            print("MQTT RESPONSE:", self.response)
            return self.response

        finally:
            with self.lock:
                self.pending = False

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()
