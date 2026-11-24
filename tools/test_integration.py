"""Local TCP MQTT + real Node 1 process. No physical sensors or production DB.

Install requirements-test.txt. The broker binds loopback on temporary ports.
Each process/socket created here is closed in finally blocks.
"""
from __future__ import annotations
import argparse
import asyncio
import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]

def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0)); return s.getsockname()[1]

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec); sys.modules[name]=module
    spec.loader.exec_module(module); return module

def wait(check,timeout=6):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        try:
            value=check()
            if value: return value
        except (OSError,ValueError): pass
        time.sleep(.05)
    raise AssertionError('Condition timed out')

def stop_server(server):
    if server.poll() is not None:
        return
    if os.name == 'nt':
        # The Windows venv launcher can leave the server and its DB handle open.
        result = subprocess.run(['taskkill', '/PID', str(server.pid), '/T', '/F'],
                                capture_output=True, timeout=5)
        if server.poll() is None:
            result.check_returncode()
    else:
        server.terminate()
    try:
        server.wait(timeout=5)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait(timeout=5)

def exercise(args,mqtt_port,web_port,temp):
    import paho.mqtt.client as mqtt
    node3=Path(args.node3_dir); node4=Path(args.node4_dir)
    ctlmod=load('integration_controller',node3/'controller.py')
    hwmod=load('integration_hardware',node3/'hardware.py')
    transmod=load('integration_node3_transport',node3/'transport.py')
    load('domain',node4/'domain.py')
    paymod=load('integration_node4_transport',node4/'transport.py')
    cfg3=json.loads((node3/'config.example.json').read_text(encoding='utf-8'))
    cfg4=json.loads((node4/'config.example.json').read_text(encoding='utf-8'))
    for cfg in (cfg3,cfg4): cfg.update(mqtt_host='127.0.0.1',mqtt_port=mqtt_port)
    node1_url=f'http://127.0.0.1:{web_port}'
    cfg4['node1_status_url']=f'{node1_url}/api/status'
    cfg4['request_timeout_seconds']=3
    cfg4['connection_timeout_seconds']=3
    environment=dict(os.environ, PYTHONIOENCODING='utf-8', PARKING_DISABLE_GPIO='1',
        PARKING_DB_PATH=str(Path(temp)/'isolated-db.json'), MQTT_HOST='127.0.0.1',
        MQTT_PORT=str(mqtt_port), WEB_HOST='127.0.0.1',WEB_PORT=str(web_port),
        PARKING_SLOT_IDS='A1,A2,A3', PARKING_SENSOR_TIMEOUT='60')
    environment.pop('PYTHONUNBUFFERED', None)
    server=None; auxiliary=None; transport=None; backend=None
    results=[]
    log_path=Path(temp)/'node1.log'
    with log_path.open('w',encoding='utf-8') as log:
        try:
            server=subprocess.Popen([sys.executable,str(ROOT/'node1/server.py')],env=environment,
                cwd=temp,stdout=log,stderr=subprocess.STDOUT)
            def status():
                with urlopen(cfg4['node1_status_url'],timeout=1) as r: return json.load(r)
            def set_fan_mode(mode):
                request = Request(f'{node1_url}/api/fan_toggle',
                                  data=json.dumps({'mode': mode}).encode('utf-8'),
                                  headers={'Content-Type': 'application/json'})
                with urlopen(request, timeout=2) as response:
                    assert json.load(response)['ok']
            wait(lambda:status())
            if args.mock_presets:
                process=subprocess.run([sys.executable,str(ROOT/'node1/mock_client.py'),
                    '--broker','127.0.0.1','--port',str(mqtt_port),'--preset','4'],
                    env=environment,cwd=temp,capture_output=True,text=True,encoding='utf-8',timeout=30)
                print(process.stdout,flush=True)
                if process.returncode:
                    raise AssertionError(process.stderr)
                assert process.stdout.count('PASS:')==3
                results.extend(['Interactive client normal scenario','Interactive client unpaid scenario',
                                'Interactive client full-lot scenario'])
                return results
            received=[]; ready=threading.Event()
            auxiliary=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='parking-integration-observer')
            auxiliary.on_connect=lambda c,u,f,r,p:c.subscribe('parking/#',qos=1)
            auxiliary.on_subscribe=lambda *a:ready.set()
            auxiliary.on_message=lambda c,u,m:received.append((m.topic,json.loads(m.payload.decode())))
            auxiliary.connect('127.0.0.1',mqtt_port); auxiliary.loop_start()
            assert ready.wait(4)
            def send(topic,payload):
                info=auxiliary.publish(topic,json.dumps(payload,ensure_ascii=False),qos=1)
                info.wait_for_publish(timeout=3); assert info.is_published()
            def gate(car,entry=True):
                before=len(received)
                send('parking/gate/entry' if entry else 'parking/gate/exit',{'car_num':car})
                return wait(lambda:next((m for t,m in received[before:] if t=='parking/gate/control'),None))
            def passed(name):
                results.append(name); print('PASS:',name,flush=True)
            hw=hwmod.SimulatedHardware(cfg3)
            hw.DISTANCES={sid:(100,) for sid in cfg3['spots']}
            hw.read_environment=lambda:(25.0,55.0)
            controller=ctlmod.ParkingController(cfg3)
            transport=transmod.MQTTTransport(cfg3,controller.handle_command,controller.handle_guide)
            transport.start(); assert transport.wait_ready(4)
            def sample():
                payload,events=controller.sample(hw,simulated=True)
                transport.publish(payload,events); return payload
            sample()
            wait(lambda:status()['capacity']['entry_available']==3)
            passed('Three spaces synchronized over TCP MQTT')
            cars=['12가3456','34나7777','56다7777']
            for index,car in enumerate(cars):
                assert gate(car)=={'cmd':'OPEN','reason':'ENTRY_OK'}
                wait(lambda:status()['capacity']['entry_available']==2-index)
                sample()
                assert status()['capacity']['entry_available']==2-index
            assert gate('78라8888')=={'cmd':'DENY','reason':'FULL'}
            assert gate(cars[0],entry=False)=={'cmd':'DENY','reason':'UNPAID'}
            passed('Admission reservations prevent overflow before physical parking')
            wait(lambda:controller._guides['A1'])
            assert sample()['spots']['A1']['guide_on']
            hw.DISTANCES['A1']=(10,)
            sample(); sample()
            wait(lambda:status()['slots'][0]['status']=='OCCUPIED')
            assert not controller._guides['A1']
            assert status()['capacity']['entry_available']==0
            passed('Guidance ends on occupancy without double decrement')
            hw.read_environment=lambda:(25.0,75.0)
            sample(); wait(lambda:status()['env']['fan_on'] is True)
            assert status()['env']['is_warning']
            set_fan_mode('MANUAL')
            wait(lambda:controller.fan.mode=='off'); sample()
            wait(lambda:status()['env']['fan_on'] is False)
            set_fan_mode('AUTO')
            wait(lambda:controller.fan.mode=='auto'); sample()
            wait(lambda:status()['env']['fan_on'] is True)
            passed('Humidity ventilation and remote manual/auto control')
            backend=paymod.MQTTBackend(cfg4); backend.start()
            ambiguous=backend.quote({'request_id':'amb','plate':'7777'})
            assert ambiguous['status']=='ambiguous' and len(ambiguous['candidates'])==2
            passed('Duplicate four-digit suffix cannot select an arbitrary vehicle')
            quote=backend.quote({'request_id':'cancel','plate':'3456'})
            assert quote['status']=='pending' and quote['car_num']==cars[0]
            backend.cancel_request('cancel')
            assert not next(s for s in status()['sessions'] if s['car_num']==cars[0])['paid']
            passed('Lookup and cancellation do not mark paid')
            quote=backend.quote({'request_id':'pay','plate':'3456'})
            assert quote['status']=='pending'
            result=backend.confirm({'request_id':'pay','plate':'3456'})
            assert result['status']=='paid'
            assert next(s for s in status()['sessions'] if s['car_num']==cars[0])['paid']
            passed('Payment uses pay/done and verifies paid by querying Node 1')
            assert gate(cars[0],entry=False)=={'cmd':'OPEN','reason':'EXIT_OK'}
            assert status()['capacity']['entry_available']==0
            hw.DISTANCES['A1']=(100,); sample(); sample()
            wait(lambda:status()['capacity']['entry_available']==1)
            passed('Paid exit releases capacity only when the physical space is clear')
            hw.DISTANCES['A1']=(0,); sample()
            wait(lambda:status()['slots'][0]['status']=='UNKNOWN')
            assert status()['capacity']['entry_available']==0
            passed('Sensor fault does not fabricate an empty space')

            # Trigger another decision after the last HTTP poll to test live log flushing.
            assert gate(cars[1]) == {'cmd': 'DENY', 'reason': 'DUPLICATE'}
            expected_log_messages = (
                f'입차 승인: 차량={cars[0]} 구역=A1',
                '입차 거부: 차량=78라8888 사유=FULL',
                f'입차 거부: 차량={cars[1]} 사유=DUPLICATE',
                f'출차 거부: 차량={cars[0]} 사유=UNPAID',
                '주차면 상태 갱신: 구역=A1 상태=OCCUPIED',
                '주차면 상태 갱신: 구역=A1 상태=UNKNOWN',
                '환경 상태 갱신: 온도=25.0 습도=75.0 경보=True 팬=True',
                '환기팬 제어 요청: 명령=OFF 모드=MANUAL',
                '환기팬 제어 요청: 명령=AUTO 모드=AUTO',
                f'키오스크 요금 응답: 차량={cars[0]} 조회=True 정산=False',
                f'사전 정산 완료: 차량={cars[0]}',
                f'키오스크 요금 응답: 차량={cars[0]} 조회=True 정산=True',
                f'출차 승인: 차량={cars[0]}',
            )
            def missing_log_messages():
                output = log_path.read_text(encoding='utf-8', errors='replace')
                return [message for message in expected_log_messages if message not in output]
            try:
                wait(lambda: not missing_log_messages(), timeout=2)
            except AssertionError as error:
                raise AssertionError(f'Node 1 live log is missing: {missing_log_messages()}') from error
            assert server.poll() is None
            passed('Node 1 logs decisions and updates before the process exits')
            return results
        finally:
            if backend is not None: backend.stop()
            if transport is not None: transport.stop()
            if auxiliary is not None:
                auxiliary.disconnect(); auxiliary.loop_stop()
            if server is not None: stop_server(server)
            if len(results)<(3 if args.mock_presets else 10):
                log.flush(); print(log_path.read_text(encoding='utf-8',errors='replace'))

async def run(args):
    from amqtt.broker import Broker
    mqtt_port,web_port=port(),port()
    broker=Broker({'listeners':{'default':{'type':'tcp','bind':f'127.0.0.1:{mqtt_port}'}},
                   'plugins':{'amqtt.plugins.authentication.AnonymousAuthPlugin':{'allow_anonymous':True}}})
    await broker.start()
    try:
        with tempfile.TemporaryDirectory(prefix='parking-integration-') as temp:
            results=await asyncio.to_thread(exercise,args,mqtt_port,web_port,temp)
        summary={'passed':len(results),'scenarios':results,'physical_hardware_tested':False}
        if args.report: Path(args.report).write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(summary,ensure_ascii=False))
    finally:
        await broker.shutdown()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--node3-dir',default=str(ROOT/'node3'))
    parser.add_argument('--node4-dir',default=str(ROOT/'node4'))
    parser.add_argument('--report')
    parser.add_argument('--mock-presets',action='store_true',help='Validate the existing standalone scenario client')
    asyncio.run(run(parser.parse_args()))
