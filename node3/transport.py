"""MQTT adapter for Node 3. Topics are provisional until agreed with Node 1."""
from __future__ import annotations

import json
import os
import threading
import time


class MQTTTransport:
    def __init__(self, config: dict, on_command):
        import paho.mqtt.client as mqtt

        self.config = config
        self._connected = threading.Event()
        self._node = config["node_id"]
        self._prefix = f"{config['mqtt_topic_prefix'].rstrip('/')}/{self._node}"
        self._command_handler = on_command
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self._node)
        username = os.environ.get("MQTT_USERNAME")
        password = os.environ.get("MQTT_PASSWORD")
        if username:
            self.client.username_pw_set(username, password)
        self.client.will_set(self._topic("status"),
                             json.dumps(self._status("offline")),
                             qos=1, retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self._started = False

    def _topic(self, suffix: str) -> str:
        return f"{self._prefix}/{suffix}"

    def _status(self, state: str) -> dict:
        return {"node": self._node, "status": state,
                "timestamp": int(time.time())}

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            print(f"[mqtt] Connection rejected: {reason_code}", flush=True)
            self._connected.clear()
            return
        self._connected.set()
        client.subscribe(self._topic("command"), qos=1)
        client.publish(self._topic("status"),
                       json.dumps(self._status("online")), qos=1, retain=True)
        print("[mqtt] Connected", flush=True)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        self._connected.clear()
        print(f"[mqtt] Disconnected: {reason_code}", flush=True)

    def _on_message(self, client, userdata, msg):
        if msg.topic != self._topic("command"):
            return
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            print("[mqtt] Ignoring invalid JSON command", flush=True)
            return
        if not self._command_handler(payload):
            print("[mqtt] Ignoring invalid control command", flush=True)

    def start(self) -> None:
        self.client.connect_async(self.config["mqtt_host"],
                                  self.config["mqtt_port"], keepalive=60)
        self.client.loop_start()
        self._started = True

    def publish(self, payload: dict, events: list[dict]) -> None:
        if not self._connected.is_set():
            return
        self.client.publish(self._topic("telemetry"),
                            json.dumps(payload, ensure_ascii=False), qos=1)
        for event in events:
            self.client.publish(self._topic("event"),
                                json.dumps(event, ensure_ascii=False), qos=1)

    def stop(self) -> None:
        if not self._started:
            return
        if self._connected.is_set():
            info = self.client.publish(
                self._topic("status"),
                json.dumps(self._status("offline")), qos=1, retain=True)
            info.wait_for_publish(timeout=2)
        self.client.disconnect()
        self.client.loop_stop()
        self._connected.clear()
        self._started = False
