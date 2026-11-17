"""Interactive Node 1 scenario client. Use only with an isolated demonstration DB.

Publishes synthetic slot reports. It does not reset or delete any server data.
For automatically isolated tests, run ../tools/test_integration.py instead.
"""
from __future__ import annotations
import argparse
import json
import threading
import time
from datetime import datetime
import paho.mqtt.client as mqtt


class ScenarioClient:
    def __init__(self, broker='localhost', port=1883, slots=('A1', 'A2', 'A3')):
        self.slots = tuple(slots)
        self.messages = []
        self.condition = threading.Condition()
        self.ready = threading.Event()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='parking-scenario-client')
        self.client.on_connect = self.on_connect
        self.client.on_subscribe = lambda *args: self.ready.set()
        self.client.on_message = self.on_message
        self.client.connect(broker, port, 60)
        self.client.loop_start()
        if not self.ready.wait(5):
            self.close()
            raise RuntimeError('MQTT subscription timed out')

    def on_connect(self, client, userdata, flags, reason, properties):
        if reason.is_failure:
            return
        client.subscribe([('parking/gate/control', 1), ('parking/slot/guide', 1),
                          ('parking/pay/response', 1), ('parking/env/control', 1)])

    def on_message(self, client, userdata, msg):
        if msg.retain:
            return
        try:
            data = json.loads(msg.payload.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            return
        with self.condition:
            self.messages.append((msg.topic, data))
            self.condition.notify_all()
        print(msg.topic, data, flush=True)

    def send(self, topic, payload):
        with self.condition:
            marker = len(self.messages)
        info = self.client.publish(topic, json.dumps(payload, ensure_ascii=False), qos=1, retain=False)
        info.wait_for_publish(timeout=5)
        if not info.is_published():
            raise RuntimeError('MQTT publish timed out')
        return marker

    def wait(self, marker, topic, predicate=lambda data: True):
        deadline = time.monotonic()+5
        with self.condition:
            while True:
                for received_topic, data in self.messages[marker:]:
                    if received_topic == topic and isinstance(data, dict) and predicate(data):
                        return data
                remaining = deadline-time.monotonic()
                if remaining <= 0:
                    raise RuntimeError('Server response timed out: '+topic)
                self.condition.wait(remaining)

    def slot(self, slot_id, status):
        self.send('parking/slot/status', {'slot_id': slot_id, 'status': status,
                                          'distance_cm': 8.5 if status=='OCCUPIED' else 150.0})

    def initialize_empty(self):
        for slot_id in self.slots:
            self.slot(slot_id, 'EMPTY')

    def gate(self, car, entering=True):
        marker = self.send('parking/gate/entry' if entering else 'parking/gate/exit',
                           {'car_num': car, 'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')})
        return marker, self.wait(marker, 'parking/gate/control')

    def query(self, car):
        marker = self.send('parking/pay/query', {'car_num': car})
        return self.wait(marker, 'parking/pay/response', lambda x:x.get('car_num')==car)

    def run_normal(self):
        car = '12가3456'
        self.initialize_empty()
        marker, reply = self.gate(car)
        if reply != {'cmd':'OPEN','reason':'ENTRY_OK'}:
            raise RuntimeError('Expected entry approval. Use an isolated empty demonstration DB.')
        guide = self.wait(marker,'parking/slot/guide',lambda x:x.get('car_num')==car)
        slot = guide['slot_id']
        self.slot(slot,'OCCUPIED')
        quote = self.query(car)
        if not quote.get('found') or quote.get('paid'):
            raise RuntimeError('Expected an unpaid vehicle quote')
        payment = {'car_num':car,'paid_fee':quote['fee'],
                   'timestamp':datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
        if quote.get('session_id') is not None:
            payment['session_id']=quote['session_id']
        self.send('parking/pay/done',payment)
        if not self.query(car).get('paid'):
            raise RuntimeError('Settlement was not confirmed by Node 1')
        _, reply = self.gate(car,entering=False)
        if reply != {'cmd':'OPEN','reason':'EXIT_OK'}:
            raise RuntimeError('Expected paid exit approval')
        self.slot(slot,'EMPTY')
        print('PASS: 정상 입차 → 안내 → 주차 → 조회 → 정산 → 출차')

    def run_unpaid(self):
        self.initialize_empty()
        _,reply=self.gate('34나5678')
        if reply['cmd']!='OPEN':
            raise RuntimeError('Unpaid scenario needs a fresh active session')
        _,reply=self.gate('34나5678',entering=False)
        if reply!={'cmd':'DENY','reason':'UNPAID'}:
            raise RuntimeError('Expected unpaid exit denial')
        print('PASS: 미정산 출차 거부. 이 차량은 DB에 활성 세션으로 남습니다.')

    def run_full(self):
        for slot_id in self.slots:
            self.slot(slot_id,'OCCUPIED')
        _,reply=self.gate('56다7890')
        if reply!={'cmd':'DENY','reason':'FULL'}:
            raise RuntimeError('Expected full-lot entry denial')
        print('PASS: 모든 구성 구역 점유 후 신규 입차 거부')

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()


def main():
    parser=argparse.ArgumentParser(description='Isolated demonstration server scenarios')
    parser.add_argument('--broker',default='localhost')
    parser.add_argument('--port',type=int,default=1883)
    parser.add_argument('--slots',default='A1,A2,A3')
    parser.add_argument('--preset',choices=('1','2','3','4'))
    args=parser.parse_args()
    print('주의: 가상 주차면 정보를 발행합니다. 실습용 빈 DB와 브로커에서만 실행하세요.')
    choice=args.preset or input('1 정상 / 2 미정산 / 3 만차 / 4 전체: ').strip()
    if choice not in ('1','2','3','4'):
        parser.error('Choose a preset from 1 to 4')
    simulation=ScenarioClient(args.broker,args.port,args.slots.split(','))
    try:
        if choice in ('1','4'): simulation.run_normal()
        if choice in ('2','4'): simulation.run_unpaid()
        if choice in ('3','4'): simulation.run_full()
    finally:
        simulation.close()

if __name__=='__main__':
    main()
