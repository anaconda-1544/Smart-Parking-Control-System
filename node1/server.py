from collections import deque
from datetime import datetime
import json
import logging
import math
import os
import re
import sys
import threading
import time
from flask import Flask, jsonify, render_template_string, request
import paho.mqtt.client as mqtt
from db_manager import DBManager

logger = logging.getLogger("node1")
if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure") and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                        format="%(asctime)s %(levelname)s [%(name)s] %(message)s")

# ==========================================
# 1. GPIO 하드웨어 매핑 (BCM 핀 번호)
# ==========================================
LED_RED = 17     # 경보 / 만차 / 출차거부
LED_GREEN = 27   # 정상 입출차 승인
LED_BLUE = 22    # 대기 / 안내
BUZZER = 18      # 경보 부저 (PWM 가능)
BTN_EMERGENCY = 23 # 비상 개방 스위치 (Pull-up)

GPIO_AVAILABLE = False
try:
    if os.environ.get("PARKING_DISABLE_GPIO") == "1":
        raise RuntimeError("GPIO disabled for software tests")
    import RPi.GPIO as GPIO
    GPIO.setmode(GPIO.BCM)
    GPIO.setwarnings(False)
    GPIO.setup(LED_RED, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(LED_GREEN, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(LED_BLUE, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(BUZZER, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(BTN_EMERGENCY, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    GPIO_AVAILABLE = True
    logger.info("[HW] GPIO 초기화 성공 (물리 제어 활성화)")
except Exception as e:
    logger.info("[HW] GPIO 비활성화 모드 (가상 시뮬레이션 가능): %s", e)

# ==========================================
# 2. 서버 메모리 캐시 및 DB 초기화
# ==========================================
db = DBManager()

# 4.3 지하 환경 상태 관리 규격 메모리 객체
env_state = {
    "temp": 24.0,
    "humi": 50.0,
    "is_warning": False,
    "fan_on": False,
    "mode": "AUTO"  # 'AUTO' 또는 'MANUAL'
}

event_logs = deque(maxlen=20)
event_lock = threading.Lock()

def add_event(level, category, message):
    ts = datetime.now().strftime("%H:%M:%S")
    with event_lock:
        event_logs.appendleft({"time": ts, "level": level, "category": category, "message": message})

def get_events():
    with event_lock:
        return list(event_logs)

# ==========================================
# 3. MQTT 핸들러 및 비즈니스 로직
# ==========================================
try:
    mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
except Exception:
    mqtt_client = mqtt.Client()

def trigger_hw_feedback(led_pin, duration=1.0, beep=False):
    """관제실 LED 및 부저 피드백 제어 스레드"""
    if not GPIO_AVAILABLE:
        return
    def _run():
        GPIO.output(led_pin, GPIO.HIGH)
        if beep:
            GPIO.output(BUZZER, GPIO.HIGH)
        time.sleep(duration)
        GPIO.output(led_pin, GPIO.LOW)
        if beep:
            GPIO.output(BUZZER, GPIO.LOW)
    threading.Thread(target=_run, daemon=True).start()

def on_connect(client, userdata, flags, rc, properties=None):
    if rc != 0:
        logger.warning("[MQTT] 브로커 연결 거부: %s", rc)
        return
    logger.info("[MQTT] 브로커 연결 성공. 토픽 구독 시작...")
    # 구독 토픽 등록
    client.subscribe("parking/gate/entry")
    client.subscribe("parking/gate/exit")
    client.subscribe("parking/slot/status")
    client.subscribe("parking/env/warning")
    client.subscribe("parking/pay/query")
    client.subscribe("parking/pay/done")

def _publish(client, topic, payload):
    return client.publish(topic, json.dumps(payload, ensure_ascii=False), qos=1, retain=False)


def on_message(client, userdata, msg):
    topic = msg.topic
    if getattr(msg, "retain", False):
        logger.warning("[MQTT] retained 메시지 무시: %s", topic)
        return  # Old gate/payment commands must not be replayed on reconnect.
    try:
        payload = json.loads(msg.payload.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        logger.warning("[MQTT] 잘못된 JSON 수신: %s", topic)
        return
    if not isinstance(payload, dict):
        logger.warning("[MQTT] JSON 객체가 아닌 메시지 무시: %s", topic)
        return
    car = payload.get("car_num", "")
    if topic in ("parking/gate/entry", "parking/gate/exit", "parking/pay/query", "parking/pay/done"):
        if not isinstance(car, str) or not re.fullmatch(r"[0-9가-힣]{4,12}", car.strip()):
            logger.warning("[MQTT] 잘못된 차량번호로 메시지 무시: %s", topic)
            return
        car = car.strip()

    if topic == "parking/gate/entry":
        with db.lock:
            duplicate = db.get_active_session(car) is not None
            session = None if duplicate else db.create_session(car)
        if session is None:
            reason = "DUPLICATE" if duplicate else "FULL"
            logger.warning("입차 거부: 차량=%s 사유=%s", car, reason)
            add_event("WARN", "입차거부", f"{car} ({reason})")
            _publish(client, "parking/gate/control", {"cmd": "DENY", "reason": reason})
            trigger_hw_feedback(LED_RED, 1, beep=True)
            return
        logger.info("입차 승인: 차량=%s 구역=%s 세션=%s", car, session["slot_id"], session["session_id"])
        add_event("OK", "입차승인", f"{car} → {session['slot_id']} 배정")
        _publish(client, "parking/gate/control", {"cmd": "OPEN", "reason": "ENTRY_OK"})
        _publish(client, "parking/slot/guide", {"slot_id": session["slot_id"], "guide_on": True, "car_num": car})
        trigger_hw_feedback(LED_GREEN, 1)

    elif topic == "parking/gate/exit":
        approved = db.close_session(car)
        if approved:
            logger.info("출차 승인: 차량=%s", car)
            add_event("OK", "출차승인", f"{car} 정상 출차")
        else:
            logger.warning("출차 거부: 차량=%s 사유=UNPAID", car)
            add_event("WARN", "출차거부", f"{car} (미정산 UNPAID)")
        _publish(client, "parking/gate/control", {"cmd": "OPEN" if approved else "DENY",
                                                   "reason": "EXIT_OK" if approved else "UNPAID"})
        trigger_hw_feedback(LED_GREEN if approved else LED_RED, 1, beep=not approved)

    elif topic == "parking/slot/status":
        sid, status = payload.get("slot_id"), payload.get("status")
        distance = payload.get("distance_cm")
        if not (isinstance(sid, str) and isinstance(status, str)
                and db.update_slot_status(sid, status, distance)):
            logger.warning("[MQTT] 주차면 상태 무시: 구역 ID, 상태, 감지 거리 확인")
            return
        logger.info("주차면 상태 갱신: 구역=%s 상태=%s 거리=%s",
                    sid, status, None if status == "UNKNOWN" else distance)

    elif topic == "parking/env/warning":
        temp, humi = payload.get("temp"), payload.get("humi")
        numeric = lambda x: type(x) in (int, float) and math.isfinite(x)
        if temp is not None and (not numeric(temp) or not -40 <= temp <= 80):
            logger.warning("[MQTT] 환경 상태 무시: 잘못된 온도")
            return
        if humi is not None and (not numeric(humi) or not 0 <= humi <= 100):
            logger.warning("[MQTT] 환경 상태 무시: 잘못된 습도")
            return
        if type(payload.get("fan_on")) is not bool or type(payload.get("is_warning")) is not bool:
            logger.warning("[MQTT] 환경 상태 무시: 잘못된 팬 또는 경보 상태")
            return
        env_state.update(temp=temp, humi=humi, is_warning=payload["is_warning"],
                         fan_on=payload["fan_on"], sensor_ok=temp is not None and humi is not None)
        logger.info("환경 상태 갱신: 온도=%s 습도=%s 경보=%s 팬=%s",
                    temp, humi, payload["is_warning"], payload["fan_on"])
        if env_state["is_warning"]:
            add_event("WARN", "환경경보", f"온도 {temp}°C / 습도 {humi}% 임계치 초과")
            trigger_hw_feedback(LED_RED, .5, beep=True)

    elif topic == "parking/pay/query":
        with db.lock:
            session = db.get_active_session(car)
            if session:
                minutes, fee, entry = db.prepare_payment_quote(session)
                resp = {"car_num": car, "found": True, "entry_time": entry,
                        "duration_min": minutes, "fee": fee, "paid": session["paid"],
                        "session_id": session["session_id"]}
            else:
                resp = {"car_num": car, "found": False, "entry_time": "-",
                        "duration_min": 0, "fee": 0, "paid": False}
        _publish(client, "parking/pay/response", resp)
        logger.info("키오스크 요금 응답: 차량=%s 조회=%s 정산=%s 요금=%s원",
                    car, resp["found"], resp["paid"], resp["fee"])

    elif topic == "parking/pay/done":
        fee = payload.get("paid_fee")
        with db.lock:
            session = db.get_active_session(car)
            already_paid = session is not None and session.get("paid", False)
            accepted = db.process_payment(car, fee, payload.get("session_id"))
        if not accepted:
            logger.warning("정산 거부: 차량=%s", car)
            add_event("WARN", "정산거부", f"{car} (요금/세션 불일치)")
            return
        result = "중복 정산 확인" if already_paid else "사전 정산 완료"
        logger.info("%s: 차량=%s 세션=%s 요금=%d원", result, car, session["session_id"], fee)
        add_event("OK", result, f"{car} ({fee:,}원)")
        trigger_hw_feedback(LED_BLUE, 1)

mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message

# ==========================================
# 4. 관제실 물리 비상 버튼 인터럽트 리스너
# ==========================================
def emergency_button_watcher():
    if not GPIO_AVAILABLE:
        return
    while True:
        # 풀업 저항 상태이므로 버튼 누르면 LOW
        if GPIO.input(BTN_EMERGENCY) == GPIO.LOW:
            logger.warning("[EMERGENCY] 관제실 물리 비상 개방 스위치 눌림")
            add_event("WARN", "비상개방", "관제실 물리 비상 스위치 눌림")
            resp = {"cmd": "OPEN", "reason": "EMERGENCY"}
            mqtt_client.publish("parking/gate/control", json.dumps(resp))
            trigger_hw_feedback(LED_GREEN, 3.0)
            time.sleep(1.0) # 디바운스
        time.sleep(0.1)

threading.Thread(target=emergency_button_watcher, daemon=True).start()

# ==========================================
# 5. 관제 Flask 웹 서버 (포트 8080)
# ==========================================
app = Flask(__name__)

HTML_DASHBOARD = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>스마트 주차 관제 콘솔 (Node 1)</title>
    <style>
        body { font-family: Arial, sans-serif; background: #1a1e24; color: #fff; margin: 20px; }
        .header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; }
        .sync-badge { font-size: 13px; color: #9aa5b1; background: #2c323d; padding: 6px 12px; border-radius: 6px; }
        .card { background: #2c323d; padding: 15px; border-radius: 8px; margin-bottom: 15px; }
        .grid { display: flex; gap: 15px; flex-wrap: wrap; }
        .col { flex: 1; min-width: 300px; }
        .btn { padding: 10px 18px; background: #e74c3c; color: white; border: none; border-radius: 5px; cursor: pointer; font-weight: bold; }
        .btn:hover { opacity: 0.9; }
        .btn-fan { background: #3498db; }
        .btn-cam { background: #2ecc71; padding: 7px 14px; }
        .btn-reset { background: #7f8c8d; padding: 4px 10px; font-size: 12px; }
        .btn-reset:hover { background: #e67e22; }
        .event-list { max-height: 220px; overflow-y: auto; background: #1a1e24; border-radius: 6px; padding: 8px 12px; font-size: 13px; }
        .event-item { padding: 5px 0; border-bottom: 1px solid #2c323d; display: flex; gap: 10px; align-items: center; }
        .event-item:last-child { border-bottom: none; }
        .ev-OK { background: #27ae60; }
        .ev-WARN { background: #e74c3c; }
        .ev-INFO { background: #3498db; }
        .cam-bar { display: flex; gap: 8px; margin: 10px 0; }
        .cam-bar input { flex: 1; padding: 7px 10px; border-radius: 5px; border: 1px solid #444; background: #1a1e24; color: #fff; }
        .cam-box { background: #000; width: 100%; min-height: 180px; border-radius: 6px; display: flex; align-items: center; justify-content: center; color: #888; overflow: hidden; }
        .cam-box img { width: 100%; max-height: 260px; object-fit: contain; display: none; }
        table { width: 100%; border-collapse: collapse; margin-top: 10px; }
        th, td { border: 1px solid #444; padding: 8px; text-align: center; }
        th { background: #3a414e; }
        .badge { padding: 4px 8px; border-radius: 4px; font-weight: bold; font-size: 12px; }
        .empty { background: #27ae60; }
        .occupied { background: #e74c3c; }
        .guide { background: #f39c12; color: #111; }
        .warning { color: #f1c40f; font-weight: bold; }
        .toast { position: fixed; bottom: 20px; right: 20px; background: #2ecc71; color: #111; padding: 10px 16px; border-radius: 6px; font-weight: bold; display: none; }
    </style>
</head>
<body>
    <div class="header">
        <h2 style="margin:0;">🚗 스마트 주차 관제 시스템 (Node 1 메인 콘솔)</h2>
        <div class="sync-badge">실시간 동기화: <span id="last-sync">-</span></div>
    </div>

    <div class="card">
        <b>입차 가능: <span id="entry-available">{{ capacity.entry_available }}</span> / {{ capacity.total }}</b>
        <span> | 입차 세션: <span id="active-vehicles">{{ capacity.active_vehicles }}</span></span>
        <span> | 센서상 빈자리: <span id="physical-empty">{{ capacity.physical_empty }}</span></span>
        <span> | 확인 불가: <span id="unknown-slots">{{ capacity.unknown }}</span></span>
        <span> | 점유율: <b id="occupancy-rate">{{ stats.occupancy_rate }}</b>%</span>
        <span> | 오늘 누적 매출: <b id="today-revenue">{{ "{:,}".format(stats.today_revenue) }}</b>원 (<span id="today-paid-count">{{ stats.today_paid_count }}</span>건)</span>
        <p>입차 승인 시 공간을 예약합니다. 센서 점유 보고는 잔여석을 다시 차감하지 않습니다.</p>
    </div>
    <div class="grid">
        <div class="col card">
            <h3>지하 1층 환경 모니터링 (Node 3)</h3>
            <p>온도: <b id="env-temp">{{ env.temp }}</b> °C / 습도: <b id="env-humi">{{ env.humi }}</b> %</p>
            <p>경보 상태: <span id="env-warn" class="{{ 'warning' if env.is_warning else '' }}">{{ '경보 발령 (임계치 초과)' if env.is_warning else '정상' }}</span></p>
            <p>환기팬 상태: <b id="env-fan">{{ 'ON' if env.fan_on else 'OFF' }}</b> (모드: <span id="env-mode">{{ env.mode }}</span>)</p>
            <button type="button" class="btn btn-fan" onclick="toggleFan()">환기팬 원격 강제 제어</button>
            <button type="button" class="btn btn-fan" onclick="autoFan()">자동 제어 복귀</button>
        </div>

        <div class="col card">
            <h3>관제실 비상 제어 및 스트리밍 (Node 2)</h3>
            <button type="button" class="btn" onclick="emergencyOpen()">🚨 차단기 비상 강제 개방</button>
            <div class="cam-bar">
                <input id="node2-ip" type="text" placeholder="Node 2 IP 입력 (예: 192.168.137.150)">
                <button type="button" class="btn btn-cam" onclick="connectCam()">영상 연결</button>
            </div>
            <div class="cam-box">
                <img id="cam-stream" alt="Node 2 실시간 영상">
                <span id="cam-placeholder">[HTTP 영상 스트림 대기 중: Node 2 IP 입력 후 연결]</span>
            </div>
        </div>
    </div>

    <div class="card">
        <h3>실시간 주차면 상태 (parking_slots)</h3>
        <table>
            <thead>
                <tr><th>구역 ID</th><th>상태</th><th>주차 차량</th><th>감지 거리</th><th>유도 플래그</th><th>최종 갱신</th><th>제어</th></tr>
            </thead>
            <tbody id="slots-body">
                {% for s in slots %}
                <tr>
                    <td><b>{{ s.slot_id }}</b></td>
                    <td><span class="badge {{ 'occupied' if s.status == 'OCCUPIED' else ('empty' if s.status == 'EMPTY' else 'warning') }}">{{ s.status }}</span></td>
                    <td>{{ s.car_num if s.car_num else '-' }}</td>
                    <td>{{ s.distance_cm }} cm</td>
                    <td><span class="badge {{ 'guide' if s.guide_on else '' }}">{{ 'ON' if s.guide_on else 'OFF' }}</span></td>
                    <td>{{ s.updated_at }}</td>
                    <td><button type="button" class="btn btn-reset" onclick="resetSlot('{{ s.slot_id }}')">초기화</button></td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>

    <div class="card">
        <h3>차량 입출차 세션 내역 (parking_sessions)</h3>
        <table>
            <thead>
                <tr><th>세션 ID</th><th>차량번호</th><th>배정구역</th><th>입차일시</th><th>정산여부</th><th>결제요금</th><th>정산일시</th><th>출차일시</th><th>상태</th></tr>
            </thead>
            <tbody id="sessions-body">
                {% for item in sessions %}
                <tr>
                    <td>{{ item.session_id }}</td>
                    <td><b>{{ item.car_num }}</b></td>
                    <td>{{ item.slot_id }}</td>
                    <td>{{ item.entry_time }}</td>
                    <td>{{ '완료' if item.paid else '미정산' }}</td>
                    <td>{{ item.paid_fee }}원</td>
                    <td>{{ item.paid_time if item.paid_time else '-' }}</td>
                    <td>{{ item.exit_time if item.exit_time else '-' }}</td>
                    <td>{{ item.state }}</td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>

    <div class="card">
        <h3>실시간 관제 이벤트 로그 (최근 20건)</h3>
        <div id="event-list" class="event-list">
            {% for ev in events %}
            <div class="event-item"><span style="color:#9aa5b1;">{{ ev.time }}</span><span class="badge ev-{{ ev.level }}">{{ ev.category }}</span><span>{{ ev.message }}</span></div>
            {% else %}
            <div style="color:#888;">수신된 이벤트가 없습니다.</div>
            {% endfor %}
        </div>
    </div>

    <div id="toast" class="toast"></div>

    <script>
        function showToast(msg) {
            const t = document.getElementById('toast');
            t.textContent = msg;
            t.style.display = 'block';
            setTimeout(() => { t.style.display = 'none'; }, 2000);
        }

        async function emergencyOpen() {
            const res = await fetch('/api/emergency_open', { method: 'POST' });
            const data = await res.json();
            showToast(data.message || '비상 개방 명령 전송 완료');
            fetchStatus();
        }

        async function toggleFan() {
            const res = await fetch('/api/fan_toggle', { method: 'POST' });
            const data = await res.json();
            showToast(data.message || '환기팬 제어 전송 완료');
            fetchStatus();
        }

        async function resetSlot(slotId) {
            const res = await fetch('/api/slot_reset', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({slot_id: slotId}) });
            const data = await res.json();
            showToast(data.message || `${slotId} 초기화 완료`);
            fetchStatus();
        }

        async function autoFan() {
            await fetch('/api/fan_toggle', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({mode: 'AUTO'})});
            fetchStatus();
        }

        function connectCam() {
            const ip = document.getElementById('node2-ip').value.trim();
            if (!ip) return;
            localStorage.setItem('node2_ip', ip);
            const img = document.getElementById('cam-stream');
            const ph = document.getElementById('cam-placeholder');
            img.onload = () => { img.style.display = 'block'; ph.style.display = 'none'; };
            img.onerror = () => {
                img.style.display = 'none';
                ph.style.display = 'block';
                ph.textContent = `[연결 대기/실패] http://${ip}:5000/video_feed`;
            };
            img.src = `http://${ip}:5000/video_feed`;
        }

        async function fetchStatus() {
            try {
                const res = await fetch('/api/status');
                const data = await res.json();
                document.getElementById('entry-available').textContent = data.capacity.entry_available;
                document.getElementById('active-vehicles').textContent = data.capacity.active_vehicles;
                document.getElementById('physical-empty').textContent = data.capacity.physical_empty;
                document.getElementById('unknown-slots').textContent = data.capacity.unknown;

                document.getElementById('env-temp').textContent = data.env.temp;
                document.getElementById('env-humi').textContent = data.env.humi;
                const warnEl = document.getElementById('env-warn');
                warnEl.textContent = data.env.is_warning ? '경보 발령 (임계치 초과)' : '정상';
                warnEl.className = data.env.is_warning ? 'warning' : '';
                document.getElementById('env-fan').textContent = data.env.fan_on ? 'ON' : 'OFF';
                document.getElementById('env-mode').textContent = data.env.mode;

                const slotsBody = document.getElementById('slots-body');
                slotsBody.innerHTML = data.slots.map(s => `
                    <tr>
                        <td><b>${s.slot_id}</b></td>
                        <td><span class="badge ${s.status === 'OCCUPIED' ? 'occupied' : (s.status === 'EMPTY' ? 'empty' : 'warning')}">${s.status}</span></td>
                        <td>${s.car_num || '-'}</td>
                        <td>${s.distance_cm} cm</td>
                        <td><span class="badge ${s.guide_on ? 'guide' : ''}">${s.guide_on ? 'ON' : 'OFF'}</span></td>
                        <td>${s.updated_at}</td>
                        <td><button type="button" class="btn btn-reset" onclick="resetSlot('${s.slot_id}')">초기화</button></td>
                    </tr>
                `).join('');

                const sessionsBody = document.getElementById('sessions-body');
                sessionsBody.innerHTML = [...data.sessions].reverse().map(item => `
                    <tr>
                        <td>${item.session_id}</td>
                        <td><b>${item.car_num}</b></td>
                        <td>${item.slot_id}</td>
                        <td>${item.entry_time}</td>
                        <td>${item.paid ? '완료' : '미정산'}</td>
                        <td>${item.paid_fee}원</td>
                        <td>${item.paid_time || '-'}</td>
                        <td>${item.exit_time || '-'}</td>
                        <td>${item.state}</td>
                    </tr>
                `).join('');

                if (data.stats) {
                    document.getElementById('occupancy-rate').textContent = data.stats.occupancy_rate;
                    document.getElementById('today-revenue').textContent = Number(data.stats.today_revenue || 0).toLocaleString('ko-KR');
                    document.getElementById('today-paid-count').textContent = data.stats.today_paid_count;
                }
                if (Array.isArray(data.events)) {
                    const evBox = document.getElementById('event-list');
                    evBox.innerHTML = '';
                    if (data.events.length === 0) {
                        const emptyDiv = document.createElement('div');
                        emptyDiv.style.color = '#888';
                        emptyDiv.textContent = '수신된 이벤트가 없습니다.';
                        evBox.appendChild(emptyDiv);
                    } else {
                        data.events.forEach(ev => {
                            const row = document.createElement('div');
                            row.className = 'event-item';
                            const t = document.createElement('span'); t.style.color = '#9aa5b1'; t.textContent = ev.time;
                            const b = document.createElement('span'); b.className = `badge ev-${ev.level}`; b.textContent = ev.category;
                            const m = document.createElement('span'); m.textContent = ev.message;
                            row.append(t, b, m);
                            evBox.appendChild(row);
                        });
                    }
                }
                document.getElementById('last-sync').textContent = new Date().toLocaleTimeString('ko-KR');
            } catch (e) {
                console.error('상태 동기화 오류:', e);
            }
        }

        window.addEventListener('DOMContentLoaded', () => {
            const savedIp = localStorage.getItem('node2_ip');
            if (savedIp) {
                document.getElementById('node2-ip').value = savedIp;
                connectCam();
            }
            fetchStatus();
            setInterval(fetchStatus, 1500);
        });
    </script>
</body>
</html>
"""

@app.route("/")
def dashboard():
    snapshot = db.snapshot()
    return render_template_string(HTML_DASHBOARD, slots=snapshot["slots"],
                                  sessions=snapshot["sessions"], capacity=snapshot["capacity"],
                                  env=env_state, stats=db.get_stats(), events=get_events())

@app.route("/api/status")
def api_status():
    snapshot = db.snapshot()
    snapshot["env"] = dict(env_state)
    snapshot["stats"] = db.get_stats()
    snapshot["events"] = get_events()
    return jsonify(snapshot)

@app.route("/api/emergency_open", methods=["POST"])
def api_emergency_open():
    resp = {"cmd": "OPEN", "reason": "EMERGENCY"}
    logger.warning("[EMERGENCY] 관제 화면 비상 개방 요청")
    add_event("WARN", "비상개방", "관제 웹에서 차단기 비상 개방 실행")
    mqtt_client.publish("parking/gate/control", json.dumps(resp))
    trigger_hw_feedback(LED_GREEN, 2.0)
    return jsonify({"ok": True, "message": "🚨 차단기 비상 개방 명령 전송 완료"})

@app.route("/api/fan_toggle", methods=["POST"])
def api_fan_toggle():
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict) or body.get("mode", "MANUAL") not in ("MANUAL", "AUTO"):
        return jsonify({"ok": False, "message": "Invalid mode"}), 400
    automatic = body.get("mode") == "AUTO"
    new_cmd = "AUTO" if automatic else ("OFF" if env_state["fan_on"] else "ON")
    ctrl_msg = {"fan_cmd": new_cmd, "mode": "AUTO" if automatic else "MANUAL"}
    logger.info("환기팬 제어 요청: 명령=%s 모드=%s", new_cmd, ctrl_msg["mode"])
    add_event("INFO", "환기팬", f"{new_cmd} ({ctrl_msg['mode']})")
    mqtt_client.publish("parking/env/control", json.dumps(ctrl_msg))
    env_state["mode"] = ctrl_msg["mode"]
    # Actual fan state is updated by Node 3 telemetry, not by sending a command.
    return jsonify({"ok": True, "fan_on": env_state["fan_on"], "message": f"환기팬 {new_cmd} 명령 전송 완료"})

@app.route("/api/slot_reset", methods=["POST"])
def api_slot_reset():
    body = request.get_json(silent=True) or {}
    slot_id = body.get("slot_id") if isinstance(body, dict) else None
    if not isinstance(slot_id, str) or not db.reset_slot(slot_id):
        return jsonify({"ok": False, "message": "Invalid slot_id"}), 400
    _publish(mqtt_client, "parking/slot/guide", {"slot_id": slot_id, "guide_on": False, "car_num": ""})
    logger.warning("[ADMIN] 수동 슬롯 초기화: 구역=%s", slot_id)
    add_event("INFO", "슬롯초기화", f"{slot_id} 구역 수동 초기화 완료")
    return jsonify({"ok": True, "slot_id": slot_id, "message": f"{slot_id} 구역 초기화 완료"})

if __name__ == "__main__":
    mqtt_host = os.environ.get("MQTT_HOST", "localhost")
    mqtt_port = int(os.environ.get("MQTT_PORT", "1883"))
    web_host = os.environ.get("WEB_HOST", "0.0.0.0")
    web_port = int(os.environ.get("WEB_PORT", "8080"))
    logger.info("관제 서버 시작: MQTT=%s:%d 웹=%s:%d", mqtt_host, mqtt_port, web_host, web_port)
    mqtt_client.connect(mqtt_host, mqtt_port, 60)
    mqtt_client.loop_start()
    try:
        app.run(host=web_host, port=web_port, debug=False)
    finally:
        mqtt_client.disconnect()
        mqtt_client.loop_stop()
        db.close()
