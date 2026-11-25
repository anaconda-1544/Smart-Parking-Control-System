"""Node 1 compatible pay/query, pay/response, pay/done transport.

The original protocol has no transaction ID. Serialize exchanges, reject retained
responses, and match the complete plate. Never infer payment from MQTT PUBACK.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from urllib.request import urlopen
from urllib.error import URLError

from domain import DIGITS, normalize_response, resolve_suffix, valid_server_response


class MQTTBackend:
    def __init__(self, settings):
        import paho.mqtt.client as mqtt
        self.settings = settings
        self.prefix = settings['mqtt_topic_prefix'].rstrip('/') + '/pay'
        self._mqtt = mqtt
        self._online = threading.Event()
        self._condition = threading.Condition()
        self._serial = threading.RLock()
        self._pending_car = None
        self._reply = None
        self._quotes = {}
        self._started = False
        self._subscription_mid = None
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                   client_id=settings['node_id'] + '-kiosk')
        username = os.environ.get('MQTT_USERNAME')
        if username:
            self._client.username_pw_set(username, os.environ.get('MQTT_PASSWORD'))
        self._client.on_connect = self._on_connect
        self._client.on_subscribe = self._on_subscribe
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        self._online.clear()
        if reason_code.is_failure:
            return
        result, mid = client.subscribe(self.prefix + '/response', qos=1)
        if result == self._mqtt.MQTT_ERR_SUCCESS:
            self._subscription_mid = mid

    def _on_subscribe(self, client, userdata, mid, reason_codes, properties):
        if mid == self._subscription_mid and not any(r.is_failure for r in reason_codes):
            self._online.set()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self._online.clear()
        with self._condition:
            self._condition.notify_all()

    def _on_message(self, client, userdata, msg):
        if msg.topic != self.prefix + '/response' or getattr(msg, 'retain', False):
            return
        try:
            data = json.loads(msg.payload.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            return
        with self._condition:
            if self._pending_car is not None and valid_server_response(data, self._pending_car):
                self._reply = data
                self._condition.notify_all()

    def start(self):
        self._client.connect_async(self.settings['mqtt_host'], self.settings['mqtt_port'], 60)
        self._client.loop_start()
        self._started = True

    def _publish(self, suffix, data, timeout):
        if not self._online.is_set():
            return False
        info = self._client.publish(self.prefix + '/' + suffix,
                                    json.dumps(data, ensure_ascii=False), qos=1, retain=False)
        if info.rc != self._mqtt.MQTT_ERR_SUCCESS:
            return False
        try:
            info.wait_for_publish(timeout=max(0.001, timeout))
            return info.is_published()
        except (RuntimeError, ValueError):
            return False

    def _exchange(self, car_num, timeout=None):
        timeout = self.settings['request_timeout_seconds'] if timeout is None else timeout
        if not self._online.wait(min(timeout, self.settings['connection_timeout_seconds'])):
            return None
        deadline = time.monotonic() + timeout
        with self._condition:
            self._pending_car, self._reply = car_num, None
        try:
            if not self._publish('query', {'car_num': car_num}, timeout):
                return None
            with self._condition:
                while self._reply is None and self._online.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self._condition.wait(remaining)
                return self._reply
        finally:
            with self._condition:
                self._pending_car, self._reply = None, None

    def _sessions(self, timeout=None):
        url = self.settings.get('node1_status_url')
        if not url:
            return None
        if timeout is None:
            timeout = self.settings['connection_timeout_seconds']
        with urlopen(url, timeout=timeout) as response:
            body = response.read(1024 * 1024 + 1)
        if len(body) > 1024 * 1024:
            raise ValueError('Node 1 status response is too large')
        data = json.loads(body.decode('utf-8'))
        if not isinstance(data, dict) or not isinstance(data.get('sessions'), list):
            raise ValueError('Invalid Node 1 status response')
        return data['sessions']

    def is_connected_to_node1(self):
        if not self._online.is_set():
            return False
        try:
            sessions = self._sessions(timeout=1)
        except (OSError, ValueError):
            return False
        return sessions is not None and self._online.is_set()

    def quote(self, request):
        with self._serial:
            now = time.monotonic()
            self._quotes = {k: v for k, v in self._quotes.items() if v['expires'] > now}
            if len(self._quotes) >= 32:
                return {'request_id': request['request_id'], 'status': 'error', 'message': 'Too many pending quotes'}
            car, rid = request['plate'], request['request_id']
            if DIGITS.fullmatch(car):
                try:
                    sessions = self._sessions()
                except (URLError, OSError, ValueError):
                    return {'request_id': rid, 'status': 'error', 'message': 'Cannot resolve vehicle number'}
                if sessions is not None:
                    resolved, status = resolve_suffix(car, sessions)
                    if status != 'ok':
                        candidates = sorted({s['car_num'] for s in sessions
                            if isinstance(s, dict) and s.get('state') == 'PARKED'
                            and isinstance(s.get('car_num'), str) and s['car_num'].endswith(car)})
                        return {'request_id': rid, 'status': status, 'candidates': candidates}
                    car = resolved
            reply = self._exchange(car)
            if reply is None:
                return None
            normalized = normalize_response(reply, rid)
            if normalized['status'] == 'pending':
                self._quotes[rid] = {'original': request['plate'], 'car': car, 'fee': reply['fee'],
                    'session_id': reply.get('session_id'),
                    'expires': now + self.settings.get('quote_ttl_seconds', 120)}
            return normalized

    def confirm(self, request):
        with self._serial:
            rid = request['request_id']
            quote = self._quotes.pop(rid, None)
            if (quote is None or quote['expires'] <= time.monotonic()
                    or quote['original'] != request['plate']):
                return {'request_id': rid, 'status': 'failed', 'message': 'Quote expired or mismatched'}
            if not self._online.wait(self.settings['connection_timeout_seconds']):
                return None
            payload = {'car_num': quote['car'], 'paid_fee': quote['fee'],
                       'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
            # Optional guard supported by the updated server, ignored by the original server.
            if quote['session_id'] is not None:
                payload['session_id'] = quote['session_id']
            deadline = time.monotonic() + self.settings['request_timeout_seconds']
            if not self._publish('done', payload, deadline - time.monotonic()):
                return None
            while time.monotonic() < deadline:
                reply = self._exchange(quote['car'], max(0.01, deadline - time.monotonic()))
                if reply is None:
                    return None
                if not reply['found']:
                    return {'request_id': rid, 'status': 'failed', 'message': 'Session no longer active'}
                if (quote['session_id'] is not None and reply.get('session_id') is not None
                        and quote['session_id'] != reply['session_id']):
                    return {'request_id': rid, 'status': 'failed', 'message': 'Session changed'}
                if reply['paid']:
                    return {'request_id': rid, 'status': 'paid'}
                time.sleep(min(0.1, max(0, deadline - time.monotonic())))
            return None

    def cancel_request(self, request_id):
        with self._serial:
            self._quotes.pop(request_id, None)

    def stop(self):
        if self._started:
            self._client.disconnect()
            self._client.loop_stop()
            self._online.clear()
            self._started = False
