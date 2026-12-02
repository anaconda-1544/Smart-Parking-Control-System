# Smart Parking Control System

IoT 1조 — Raspberry Pi 4대 기반 스마트 주차 관제 및 지하 환경 제어 시스템.
입차 요청 → 공간 예약 → 주차면 안내 → 센서 점유 확인 → 사전 정산 → 출차 확인 흐름을 구현합니다.

## 구성과 담당

| 노드 | 담당 | 코드 / 역할 |
|---|---|---|
| Node 1 | 양승오 | [node1](node1/README.md): MQTT 메시지 처리, TinyDB, 웹 관제, 입차 예약과 요금 관리 |
| Node 2 | 고해강 | [node2/node2](node2/node2/README.md): 웹캠 OCR, 입출차 요청, Arduino LCD |
| Node 3 | anaconda-1544 | [node3](node3/README.md): A1~A3 점유 감지, 녹색/적색 표시, 안내, 온습도와 팬 |
| Node 4 | anaconda-1544 | [node4](node4/README.md): 차량 조회/선택, 웹 또는 LCD 키오스크, 모의 정산 |
| Node 5 (선택) | anaconda-1544 | [node5](node5/README.md): 한국어 주차면 음성 안내, WAV 검증 및 Pi 3 차폐 FM 시험 |

`main`은 통합본이고 `node3`, `node4` 브랜치는 해당 노드 전용 폴더를 유지합니다.
Node 2 소스는 현재 `node2/node2/`에 있습니다. 팀원의 기존 파일 위치는 임의로 바꾸지 않았습니다.
MQTT 브로커(Mosquitto)는 Node 1 서버와 별도 프로세스입니다. `server.py` 자체가 브로커는 아닙니다.

## 실제 구현과 검증 범위

| 항목 | 현재 상태 |
|---|---|
| Node 1/3/4 통신 | 팀의 10개 토픽에 맞춰 수정, 로컬 TCP MQTT 통합 시나리오 검증 |
| 잔여석 | 입차 승인 때 예약하고 센서의 빈자리 수와 분리. 중복 입차/이중 차감 방지 |
| Node 3 환경 제어 | 온도 또는 습도 기준으로 팬 작동, 각각의 히스테리시스, 수동/자동 전환 |
| Node 4 정산 | 서버 요금 사용, 완료 전 `paid=true` 재조회. 실제 금전 결제 없음 |
| 번호 끝 4자리 중복 | 임의 선택하지 않음. 웹/콘솔에서 전체 차량번호를 선택 |
| Node 2 | 기존 OCR/LCD 코드 보존. 서보 차단기와 HTTP 영상 스트리밍은 아직 미구현 |
| 실제 Raspberry Pi | 이번 변경에서 센서/모터/LCD/실제 LAN을 실측하지 않았음 |

기존 발표 스크립트의 수행 주장과 이번 저장소 검증 결과를 구분합니다.
[피드백 반영표](docs/FEEDBACK.md), [통신 규약](docs/PROTOCOL.md), [시연 및 실측 계획](docs/DEMO_PLAN.md),
[담당자별 일정과 문제 해결 기록](docs/PROGRESS.md), [검증 결과](docs/VERIFICATION.md)를 함께 참고하세요.

## PC에서 실행

저장소 최상위에서 Python 3.10 이상을 사용합니다. Windows에서 `python` 대신 `py`가 설치되어 있으면 대체할 수 있습니다.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Raspberry Pi/Linux: source .venv/bin/activate
python -m pip install -r node1/requirements.txt -r node4/requirements.txt
python node3/main.py --dry-run --cycles 6 --scenario humidity --interval 0
python node4/main.py --demo
python node4/main.py --web --dry-run
```

브라우저 키오스크: `http://127.0.0.1:8084`. `1234`는 단일 차량, `9999`는 중복 차량 선택 예제입니다.
웹 모드는 GPIO 장비가 없어도 동작하며 기본적으로 이 PC에서만 접속할 수 있습니다.

## 실제 노드 연결

1. 같은 네트워크에 Raspberry Pi를 연결하고 Node 1에서 MQTT 브로커를 실행합니다.
2. Node 1: `python node1/server.py`, 관제 주소 `http://<Node1-IP>:8080`.
3. Node 3/4: 각 `config.example.json`을 같은 폴더의 `config.json`으로 복사하고 `mqtt_host`를 Node 1 IP로 바꿉니다.
4. Node 4의 `node1_status_url`도 `http://<Node1-IP>:8080/api/status`로 변경합니다. 끝 4자리의 실제 전체 번호 조회에 사용합니다.
5. 각 Pi에서 해당 노드의 `requirements-pi.txt`를 설치한 후 실행합니다.

```bash
# Node 3: 실물 센서 / 가상 센서+실제 MQTT
python node3/main.py
python node3/main.py --simulate
# Node 4: 실물 키패드+LCD / 브라우저 / 콘솔+실제 MQTT
python node4/main.py
python node4/main.py --web
python node4/main.py --simulate
# Node 2: 기존 팀원 구현 경로
python node2/node2/node2.py --broker <Node1-IP> --serial /dev/ttyACM0
```

센서가 없는 곳을 빈자리로 취급하지 않습니다. Node 1 시작 후 첫 유효한 센서 보고 전에는 입차를 허가하지 않습니다.
기본 센서 유효기간은 15초입니다. A1만 연결할 때는 Node 1의 `PARKING_SLOT_IDS=A1`과
Node 3의 `--config node3/config.a1.example.json`을 함께 사용하세요.

## 테스트

```bash
python -m pip install -r requirements-test.txt
python tools/run_checks.py
python tools/test_integration.py
```

단위 테스트는 노드별 독립 프로세스로 실행합니다. `main.py`, `hardware.py` 같은 동명 모듈 간 충돌을 피하기 위함입니다.
TCP 통합 테스트는 임시 DB와 루프백 브로커를 만들어 테스트 후 종료합니다. 운영 DB나 실물 장비를 사용하지 않습니다.
브로커 테스트 의존성 `amqtt`는 개발용이며 Raspberry Pi 배포 브로커를 대체하지 않습니다.

## 중요 운영 조건

이 코드는 수업용 모형 시스템입니다. 실제 출입 장치용 안전 인증이나 상용 결제 처리를 제공하지 않습니다.
TinyDB는 한 Node 1 프로세스에서만 사용합니다. 웹 관제와 MQTT는 신뢰된 실습 네트워크에서 사용하고 인터넷에 그대로 공개하지 마세요.
HC-SR04 ECHO 및 5V LCD I²C 신호에는 적절한 레벨 변환이 필요하고 모터는 GPIO가 아닌 별도 구동 회로로 연결합니다.
