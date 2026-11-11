"""MQTT request/reply transport to Node 1; JSON protocol is provisional."""
from __future__ import annotations

import json
import os
import threading
import time


class MQTTBackend:
    def __init__(self, settings: dict):
        import paho.mqtt.client as mqtt

        self.settings = settings
        self.node_id = settings["node_id"]
        self.prefix = f"{settings['mqtt_topic_prefix'].rstrip('/')}/{self.node_id}/payment"
        self._online = threading.Event()
        self._condition = threading.Condition()
        self._responses: dict[tuple[str, str], dict] = {}
        self._mqtt = mqtt
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                   client_id=f"{self.node_id}-kiosk")
        username = os.environ.get("MQTT_USERNAME")
        if username:
            self._client.username_pw_set(username, os.environ.get("MQTT_PASSWORD"))
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._started = False

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            self._online.clear()
            print(f"[mqtt] Connection rejected: {reason_code}", flush=True)
            return
        client.subscribe(f"{self.prefix}/response", qos=1)
        client.subscribe(f"{self.prefix}/result", qos=1)
        self._online.set()
        print("[mqtt] Node 4 connected", flush=True)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        self._online.clear()
        with self._condition:
            self._condition.notify_all()
        print(f"[mqtt] Disconnected: {reason_code}", flush=True)

    def _on_message(self, client, userdata, msg):
        if msg.topic not in (f"{self.prefix}/response", f"{self.prefix}/result"):
            return
        try:
            data = json.loads(msg.payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return
        if not isinstance(data, dict) or not isinstance(data.get("request_id"), str):
            return
        kind = "result" if msg.topic.endswith("/result") else "response"
        with self._condition:
            self._responses[(kind, data["request_id"])] = data
            self._condition.notify_all()

    def start(self):
        self._client.connect_async(self.settings["mqtt_host"],
                                   self.settings["mqtt_port"], keepalive=60)
        self._client.loop_start()
        self._started = True

    def _wait(self, kind: str, request_id: str) -> dict | None:
        timeout = self.settings["request_timeout_seconds"]
        until = time.monotonic() + timeout
        with self._condition:
            while time.monotonic() < until:
                message = self._responses.pop((kind, request_id), None)
                if message is not None:
                    return message
                if not self._online.is_set():
                    return None
                self._condition.wait(timeout=max(0.01, until - time.monotonic()))
        return None

    def _publish(self, kind: str, data: dict) -> bool:
        if not self._online.wait(self.settings["connection_timeout_seconds"]):
            return False
        result = self._client.publish(
            f"{self.prefix}/{kind}", json.dumps(data, ensure_ascii=False), qos=1)
        return result.rc == self._mqtt.MQTT_ERR_SUCCESS

    def quote(self, request: dict) -> dict | None:
        if not self._publish("request", request):
            return None
        return self._wait("response", request["request_id"])

    def confirm(self, request: dict) -> dict | None:
        if not self._publish("confirm", request):
            return None
        return self._wait("result", request["request_id"])

    def stop(self):
        if self._started:
            self._client.disconnect()
            self._client.loop_stop()
            self._started = False
