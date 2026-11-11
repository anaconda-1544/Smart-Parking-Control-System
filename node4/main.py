import argparse
import json
import time
import uuid
from pathlib import Path

def load_config():
    p = Path(__file__).with_name("config.json")
    return json.loads((p if p.exists() else Path(__file__).with_name("config.example.json")).read_text(encoding="utf-8"))

def valid_plate(value):
    value = value.strip()
    return bool(value) and len(value) <= 20

def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    cfg = load_config()
    responses = {}
    simulated = args.simulate or args.dry_run or cfg.get("simulate", False)
    client = None
    if not simulated:
        import paho.mqtt.client as mqtt
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="parking-node4")
        def on_connect(client, userdata, flags, reason_code, properties):
            if not reason_code.is_failure:
                client.subscribe("parking/node4/payment/response")
        def on_message(client, userdata, msg):
            try:
                data = json.loads(msg.payload.decode())
                if isinstance(data, dict) and data.get("request_id"):
                    responses[data["request_id"]] = data
            except (UnicodeDecodeError, ValueError):
                print("Invalid response ignored")
        client.on_connect = on_connect
        client.on_message = on_message
        client.connect(cfg["mqtt_host"], cfg["mqtt_port"], 60)
        client.loop_start()
    print("Node 4 정산 키오스크 (종료: q)")
    try:
        while True:
            plate = input("차량번호: ").strip()
            if plate.lower() == "q": break
            if not valid_plate(plate):
                print("차량번호를 입력해 주세요.")
                continue
            request_id = str(uuid.uuid4())
            request = {"node":"node4","request_id":request_id,"plate":plate,"timestamp":int(time.time())}
            print("정산 요청:", json.dumps(request, ensure_ascii=False))
            if client:
                client.publish("parking/node4/payment/request", json.dumps(request, ensure_ascii=False), qos=1)
                deadline = time.monotonic() + cfg["request_timeout_seconds"]
                while request_id not in responses and time.monotonic() < deadline:
                    time.sleep(0.1)
                response = responses.pop(request_id, None)
                if response is None:
                    print("서버 응답 시간 초과")
                    continue
            else:
                response = {"request_id":request_id,"fee":2000,"status":"pending","message":"시뮬레이션 요금"}
            print(f"요금: {response.get('fee')}원 / 상태: {response.get('status')} / {response.get('message','')}")
            if response.get("status") != "pending":
                continue
            if input("정산 완료 처리? (y/N): ").strip().lower() == "y":
                confirm = {"node":"node4","request_id":request_id,"plate":plate,"action":"confirm","timestamp":int(time.time())}
                if client: client.publish("parking/node4/payment/confirm", json.dumps(confirm, ensure_ascii=False), qos=1)
                print("정산 확인 요청 전송" if client else "시뮬레이션 정산 확인 완료")
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        if client:
            client.loop_stop()
            client.disconnect()

if __name__ == "__main__":
    run()
