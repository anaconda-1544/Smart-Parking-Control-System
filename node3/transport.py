"""MQTT adapter compatible with the team's Node 1 server topics and payloads."""
from __future__ import annotations

import json
import math
import os
import threading
import time


class MQTTTransport:
    def __init__(self, config: dict, on_command, on_guide=None):
        import paho.mqtt.client as mqtt

        self.config = config
        self._connected = threading.Event()
        self._node = config["node_id"]
        self._prefix = config["mqtt_topic_prefix"].rstrip("/")
        self._command_handler = on_command
        self._guide_handler = on_guide
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self._node)
        username = os.environ.get("MQTT_USERNAME")
        if username:
            self.client.username_pw_set(username, os.environ.get("MQTT_PASSWORD"))
        self.client.will_set(
            f"{self._prefix}/node3/status",
            json.dumps(self._status("offline")), qos=1, retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self._started = False

    def _status(self, state: str) -> dict:
        return {"node": self._node, "status": state, "timestamp": int(time.time())}

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self._connected.clear()
            print(f"[mqtt] Connection rejected: {reason_code}", flush=True)
            return
        self._connected.set()
        client.subscribe(f"{self._prefix}/env/control", qos=1)
        client.subscribe(f"{self._prefix}/slot/guide", qos=1)
        client.publish(f"{self._prefix}/node3/status",
                       json.dumps(self._status("online")), qos=1, retain=True)
        print("[mqtt] Connected to Node 1 broker", flush=True)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        self._connected.clear()
        print(f"[mqtt] Disconnected: {reason_code}", flush=True)

    def _on_message(self, client, userdata, msg):
        if getattr(msg, "retain", False):
            return  # Do not replay stale actuator commands after reconnecting.
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            print("[mqtt] Ignoring invalid JSON", flush=True)
            return
        if not isinstance(payload, dict):
            return
        if msg.topic == f"{self._prefix}/env/control":
            if not self._command_handler(payload):
                print("[mqtt] Invalid fan command", flush=True)
        elif msg.topic == f"{self._prefix}/slot/guide" and self._guide_handler is not None:
            if not self._guide_handler(payload):
                print("[mqtt] Invalid parking guide", flush=True)

    @staticmethod
    def slot_message(slot_id, spot):
        occupied, distance = spot.get("occupied"), spot.get("distance_cm")
        valid = (spot.get("sensor_ok") is True and type(occupied) is bool
                 and type(distance) in (float, int) and math.isfinite(distance))
        return {"slot_id": slot_id,
                "status": ("OCCUPIED" if occupied else "EMPTY") if valid else "UNKNOWN",
                "distance_cm": float(distance) if valid else None}

    @staticmethod
    def environment_message(payload):
        return {"temp": payload.get("temperature_c"), "humi": payload.get("humidity_percent"),
                "is_warning": bool(payload.get("is_warning", False)),
                "fan_on": bool(payload.get("fan_on", False))}

    def wait_ready(self, timeout=5):
        return self._connected.wait(timeout)

    def start(self):
        self.client.connect_async(self.config["mqtt_host"],
                                  self.config["mqtt_port"], keepalive=60)
        self.client.loop_start()
        self._started = True

    def publish(self, payload: dict, events: list[dict]) -> None:
        if not self._connected.is_set():
            return
        # Keep Node 1 slot DB synchronized after restarts/reconnections.
        for slot_id, spot in payload["spots"].items():
            message = self.slot_message(slot_id, spot)
            if message is not None:
                self.client.publish(
                    f"{self._prefix}/slot/status",
                    json.dumps(message, ensure_ascii=False), qos=1)
        env = self.environment_message(payload)
        if env is not None:
            self.client.publish(
                f"{self._prefix}/env/warning",
                json.dumps(env, ensure_ascii=False), qos=1)

    def stop(self):
        if not self._started:
            return
        if self._connected.is_set():
            info = self.client.publish(
                f"{self._prefix}/node3/status",
                json.dumps(self._status("offline")), qos=1, retain=True)
            info.wait_for_publish(timeout=2)
        self.client.disconnect()
        self.client.loop_stop()
        self._connected.clear()
        self._started = False
