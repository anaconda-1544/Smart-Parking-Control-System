import json
import time
from datetime import datetime
import paho.mqtt.client as mqtt

try:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
except Exception:
    client = mqtt.Client()

def on_message(c, userdata, msg):
    print(f"\n   [서버 응답 수신] Topic: {msg.topic}\n   Payload: {msg.payload.decode('utf-8')}")

client.on_message = on_message
client.connect("localhost", 1883, 60)
client.subscribe("parking/gate/control")
client.subscribe("parking/slot/guide")
client.subscribe("parking/pay/response")
client.subscribe("parking/env/control")
client.loop_start()

time.sleep(1)

def run_preset_1():
    print("\n=======================================================")
    print("▶ [프리셋 1] 정상 차량 시나리오 (차량번호: 12가3456)")
    print("  입차 ➔ 자리안내 ➔ 주차 ➔ 정산 ➔ 출차 전 과정 시연")
    print("=======================================================")
    car = "12가3456"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 1. 입차 요청 (Node 2)
    print("\n[Step 1] Node 2: 입구 번호판 인식 ➔ 입차 승인 요청")
    client.publish("parking/gate/entry", json.dumps({"car_num": car, "timestamp": now_str}))
    time.sleep(2)

    # 2. 초음파 센서 감지 (Node 3)
    print("\n[Step 2] Node 3: 초음파 주차면 감지 ➔ OCCUPIED 보고")
    client.publish("parking/slot/status", json.dumps({"slot_id": "A1", "status": "OCCUPIED", "distance_cm": 8.5}))
    time.sleep(2)

    # 3. 키오스크 요금 조회 (Node 4)
    print("\n[Step 3] Node 4: 키오스크 차량번호 입력 ➔ 요금 조회 요청")
    client.publish("parking/pay/query", json.dumps({"car_num": car}))
    time.sleep(2)

    # 4. 키오스크 정산 완료 (Node 4)
    print("\n[Step 4] Node 4: 키오스크 결제 완료 통보")
    client.publish("parking/pay/done", json.dumps({"car_num": car, "paid_fee": 3000, "timestamp": now_str}))
    time.sleep(2)

    # 5. 출구 도착 및 출차 요청 (Node 2)
    print("\n[Step 5] Node 2: 출구 번호판 인식 ➔ 출차 승인 요청")
    client.publish("parking/gate/exit", json.dumps({"car_num": car, "timestamp": now_str}))
    time.sleep(2)

    # 6. 차량 출차로 주차면 빈자리 복귀 (Node 3)
    print("\n[Step 6] Node 3: 차량 출차 ➔ EMPTY 보고")
    client.publish("parking/slot/status", json.dumps({"slot_id": "A1", "status": "EMPTY", "distance_cm": 150.0}))
    time.sleep(1)

def run_preset_2():
    print("\n=======================================================")
    print("▶ [프리셋 2] 미정산 차량 출차 거부 시나리오 (차량번호: 34나5678)")
    print("  정산 절차 없이 출구 접근 시 차단기 폐쇄 유지 검증")
    print("=======================================================")
    car = "34나5678"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 1. 입차 승인
    client.publish("parking/gate/entry", json.dumps({"car_num": car, "timestamp": now_str}))
    time.sleep(1.5)

    # 2. 정산 없이 곧바로 출차 시도 (Node 2)
    print("\n[검증] 미정산 상태에서 출구 접근 ➔ 출차 요청")
    client.publish("parking/gate/exit", json.dumps({"car_num": car, "timestamp": now_str}))
    time.sleep(2)

def run_preset_3():
    print("\n=======================================================")
    print("▶ [프리셋 3] 만차 시 신규 차량 입차 거부 시나리오 (차량번호: 56다7890)")
    print("  A1 주차면 점유(OCCUPIED) 상태에서 신규 차량 진입 시도 검증")
    print("=======================================================")
    car = "56다7890"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # A1 구역을 OCCUPIED 상태로 강제 전환
    client.publish("parking/slot/status", json.dumps({"slot_id": "A1", "status": "OCCUPIED", "distance_cm": 5.0}))
    time.sleep(1)

    # 만차 상태에서 신규 차량 입차 시도
    print("\n[검증] 만차 상태에서 진입 시도 ➔ 입차 요청")
    client.publish("parking/gate/entry", json.dumps({"car_num": car, "timestamp": now_str}))
    time.sleep(2)

if __name__ == "__main__":
    print("실행할 테스트 프리셋을 선택하세요:")
    print("1: 정상 차량 시나리오 (12가3456)")
    print("2: 미정산 차량 출차 거부 (34나5678)")
    print("3: 만차 시 입차 거부 (56다7890)")
    print("4: 3종 시나리오 연속 자동 실행")
    choice = input("선택 (1~4): ").strip()

    if choice == "1":
        run_preset_1()
    elif choice == "2":
        run_preset_2()
    elif choice == "3":
        run_preset_3()
    elif choice == "4":
        run_preset_1()
        time.sleep(2)
        run_preset_2()
        time.sleep(2)
        run_preset_3()
    print("\n[시뮬레이션 완료]")
    client.loop_stop()
