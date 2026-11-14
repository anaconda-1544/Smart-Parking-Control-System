import argparse
import json
import re
import threading
import time
from datetime import datetime

import cv2
import numpy as np
import paho.mqtt.client as mqtt
import pytesseract
import serial

ENTRY_TOPIC = 'parking/gate/entry'
EXIT_TOPIC = 'parking/gate/exit'
CONTROL_TOPIC = 'parking/gate/control'
PLATE_PATTERN = re.compile(r'\d{2,3}[가-힣]\d{4}')


def normalize_plate(text):
    clean = re.sub(r'[^0-9가-힣]', '', text)
    match = PLATE_PATTERN.search(clean)
    return match.group(0) if match else None


class Node2:
    def __init__(self, args):
        self.args = args
        self.mode = 'entry'
        self.last_sent = {}
        self.pending = False
        self.pending_since = 0.0
        self.serial_port = None
        self.mqtt_client = None
        self.lock = threading.Lock()

    def display(self, first, second=''):
        print(f'[LCD] {first} | {second}')
        if self.serial_port:
            try:
                self.serial_port.write((first[:16] + '|' + second[:16] + '\n').encode('ascii', errors='replace'))
            except serial.SerialException as exc:
                print('LCD serial error:', exc)

    def on_connect(self, client, userdata, flags, reason_code, properties=None):
        if reason_code == 0:
            client.subscribe(CONTROL_TOPIC)
            print('MQTT connected; subscribed:', CONTROL_TOPIC)
        else:
            print('MQTT connection failed:', reason_code)

    def on_message(self, client, userdata, message):
        try:
            data = json.loads(message.payload.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            print('Invalid MQTT payload')
            return
        cmd = data.get('cmd')
        reason = data.get('reason', '')
        with self.lock:
            if not self.pending and reason != 'EMERGENCY':
                print('Ignoring unsolicited control:', data)
                return
            self.pending = False
        if cmd == 'OPEN':
            self.display('GATE APPROVED', reason)
        elif cmd == 'DENY':
            self.display('ACCESS DENIED', reason)
        else:
            print('Unknown control:', data)

    def connect(self):
        if self.args.serial:
            self.serial_port = serial.Serial(self.args.serial, 9600, timeout=1)
            time.sleep(2)  # UNO resets on serial open
        if not self.args.demo:
            self.mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            self.mqtt_client.on_connect = self.on_connect
            self.mqtt_client.on_message = self.on_message
            self.mqtt_client.connect(self.args.broker, self.args.port, 60)
            self.mqtt_client.loop_start()
        self.display('NODE2 READY', 'MODE: ENTRY')

    def recognize(self, frame):
        height, width = frame.shape[:2]
        # Fixed central ROI: adjust camera placement so the plate fills this area.
        x1, y1 = int(width * .15), int(height * .32)
        x2, y2 = int(width * .85), int(height * .68)
        roi = frame[y1:y2, x1:x2]
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        gray = cv2.bilateralFilter(gray, 7, 50, 50)
        enlarged = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        text = pytesseract.image_to_string(enlarged, lang='kor+eng', config='--psm 7')
        return normalize_plate(text), (x1, y1, x2, y2), text.strip()

    def submit(self, plate):
        now = time.monotonic()
        key = (self.mode, plate)
        with self.lock:
            if self.pending:
                print('Waiting for previous server response')
                return
            if now - self.last_sent.get(key, -1e9) < 5.0:
                print('5-second debounce active')
                return
            self.last_sent[key] = now
            self.pending = True
            self.pending_since = now
        self.display('PLATE DETECTED', plate)
        payload = {'car_num': plate, 'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
        topic = ENTRY_TOPIC if self.mode == 'entry' else EXIT_TOPIC
        print('Request:', topic, payload)
        if self.args.demo:
            # Demo approval is synthetic, not a real Node 1 decision.
            self.on_message(None, None, type('Message', (), {'payload': json.dumps({'cmd': 'OPEN', 'reason': 'ENTRY_OK' if self.mode == 'entry' else 'EXIT_OK'}).encode('utf-8')})())
        else:
            info = self.mqtt_client.publish(topic, json.dumps(payload, ensure_ascii=False), qos=1)
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                with self.lock:
                    self.pending = False
                self.display('NETWORK ERROR', 'TRY AGAIN')

    def run(self):
        self.connect()
        camera = cv2.VideoCapture(self.args.camera)
        if not camera.isOpened():
            raise RuntimeError('Cannot open USB webcam; check /dev/video*')
        try:
            while True:
                ok, frame = camera.read()
                if not ok:
                    print('Camera frame failed')
                    break
                with self.lock:
                    if self.pending and time.monotonic() - self.pending_since > 15:
                        self.pending = False
                        self.display('SERVER TIMEOUT', 'TRY AGAIN')
                h, w = frame.shape[:2]
                cv2.rectangle(frame, (int(w*.15), int(h*.32)), (int(w*.85), int(h*.68)), (0, 255, 0), 2)
                cv2.putText(frame, f'MODE: {self.mode.upper()} | SPACE: scan | M: switch | Q: quit', (10, 28), cv2.FONT_HERSHEY_SIMPLEX, .52, (255, 255, 255), 2)
                cv2.imshow('Node 2 - License Plate', frame)
                key = cv2.waitKey(1) & 0xff
                if key == ord('q'):
                    break
                if key == ord('m'):
                    with self.lock:
                        if self.pending:
                            print('Wait for server response before switching mode')
                            continue
                    self.mode = 'exit' if self.mode == 'entry' else 'entry'
                    self.display('MODE SELECTED', self.mode.upper())
                if key == 32:
                    plate, _, raw = self.recognize(frame)
                    print('OCR raw:', repr(raw), 'plate:', plate)
                    if plate:
                        self.submit(plate)
                    else:
                        self.display('SCAN FAILED', 'TRY AGAIN')
        finally:
            camera.release()
            cv2.destroyAllWindows()
            if self.mqtt_client:
                self.mqtt_client.loop_stop()
                self.mqtt_client.disconnect()
            if self.serial_port:
                self.serial_port.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--broker', default='127.0.0.1', help='Node 1 MQTT broker IP')
    parser.add_argument('--port', type=int, default=1883)
    parser.add_argument('--serial', default='', help='Arduino serial port e.g. /dev/ttyACM0')
    parser.add_argument('--camera', type=int, default=0)
    parser.add_argument('--demo', action='store_true', help='Simulate Node 1 approval; never use for real access control')
    args = parser.parse_args()
    Node2(args).run()


if __name__ == '__main__':
    main()
