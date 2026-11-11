# Node 3 — 주차면 감지 및 환경 제어

Raspberry Pi를 이용한 스마트 주차장의 **Node 3 전용 구현**입니다. Node 1은 MQTT 서버, Node 2는 번호판 인식, Node 4는 정산을 담당합니다. 이 브랜치는 Node 3 코드만 관리합니다.

## 현재 구현 기능

- HC-SR04 초음파 센서 최대 3개(A1, A2, A3)로 주차면 점유 감지
- 일정 거리 이하 점유 판정, 히스테리시스 및 연속 샘플 확인으로 오인식 감소
- 각 주차면 LED 표시 (점유 시 켜짐, 빈자리·센서 오류 시 꺼짐)
- DHT22 온도/습도 읽기 및 측정 실패 처리
- MOSFET을 이용한 환기팬 자동 제어 (30°C ON / 28°C OFF), MQTT 수동 ON/OFF/AUTO
- MQTT로 점유·환경 데이터/상태 메시지 전송, 주차면 상태 변경 이벤트 전송
- Windows 및 Raspberry Pi에서 센서 없이 재현 가능한 시뮬레이션
- 테스트 코드 및 configurable BCM 핀 배치

**현재 기능은 PC 시뮬레이션으로 테스트했습니다. 실제 Raspberry Pi 센서 배선, 출력 전압 및 GPIO 접근은 현장에서 검증해야 합니다.** MQTT 토픽/JSON은 Node 1 담당자와 최종 조율 전 **임시 인터페이스**입니다.

## 프로젝트 파일

```text
node3/
├── main.py               # CLI 진입점, 실행 루프
├── controller.py         # 점유 판정, 팬 자동제어, 제어 명령
├── hardware.py           # 실제 GPIO/DHT22 및 시뮬레이션
├── transport.py          # MQTT 통신 및 상태 메시지
├── config.example.json   # 핀/판정/서버 구성
├── requirements.txt      # 공통 Python 패키지
├── requirements-pi.txt   # 라즈베리파이 전용 패키지
├── tests/                # unittest
└── README.md
```

## Windows에서 즉시 실행 (하드웨어/서버 불필요)

저장소 상위 폴더 기준:

```powershell
py node3/main.py --dry-run --once
py node3/main.py --dry-run --cycles 8 --interval 0
py -m unittest discover -s node3/tests -v
```

- `--dry-run`: GPIO와 MQTT 모두 연결하지 않고 가상 센서값 출력
- `--cycles 8`: 8차례 감지 시뮬레이션 후 자동 종료
- `--simulate`: 가상 센서를 사용하지만 MQTT 연결은 시도
- `--offline`: MQTT만 사용하지 않음; 실제 GPIO 테스트에 활용 가능
- `--once`: 한 번 읽고 종료
- `--interval 0`: 시뮬레이션에서만 대기 없이 빠르게 반복 (실제 DHT22는 최소 2초 간격)
- `--config path`: 별도 JSON 설정 지정

## Raspberry Pi 설치 및 실행

Raspberry Pi OS(가급적 최신 Bookworm/Trixie), Python 3.10 이상 기준:

```bash
cd ~/Smart-Parking-Control-System/node3
sudo apt update
sudo apt install -y python3-venv python3-lgpio libgpiod2
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
pip install -r requirements-pi.txt
cp config.example.json config.json
nano config.json
```

배선 후 센서만 확인(서버 불필요):

```bash
python3 main.py --offline --once
python3 main.py --offline
```

MQTT 브로커 IP/포트를 `config.json`의 `mqtt_host`, `mqtt_port`에 입력한 뒤:

```bash
python3 main.py
```

이때 `simulate`는 반드시 `false`로 설정해야 합니다. 브로커에 계정이 있다면 `MQTT_USERNAME`, `MQTT_PASSWORD` 환경변수로 전달하세요. `config.json`은 Git에 포함되지 않습니다.

`libgpiod2` 패키지 이름은 Raspberry Pi OS 버전에 따라 다를 수 있습니다. 설치가 실패하면 OS가 제공하는 `libgpiod` 패키지 이름을 확인하세요. DHT22의 Linux 드라이버는 특정 OS/보드 조합에서 불안정할 수 있으므로 첫 실측에서 확인해야 합니다.

## 배선 (BCM GPIO 번호; 물리 핀 번호가 아님)

| 장치 | 신호 | Raspberry Pi BCM GPIO |
|---|---|---|
| A1 HC-SR04 | TRIG / ECHO | 23 / 24 |
| A1 LED | LED + 저항 220~330Ω | 17 |
| A2 HC-SR04 | TRIG / ECHO | 5 / 6 |
| A2 LED | LED + 저항 220~330Ω | 22 |
| A3 HC-SR04 | TRIG / ECHO | 16 / 20 |
| A3 LED | LED + 저항 220~330Ω | 26 |
| DHT22 | DATA | 4 |
| 팬 | MOSFET/드라이버 제어 입력 | 27 |

- **HC-SR04의 ECHO는 5V입니다. Pi GPIO에는 절대 직접 연결하지 마세요.** ECHO → 1kΩ → GPIO 입력, GPIO 입력 → 2kΩ → GND 등으로 3.3V 전압 분배를 구성합니다. 모든 센서의 GND는 Pi와 공통입니다.
- HC-SR04의 VCC에는 5V, TRIG에는 Pi의 3.3V GPIO 출력 신호를 연결합니다. 모델별 트리거 인식 여부는 확인하세요.
- DHT22 DATA에는 모듈에 내장되지 않았다면 3.3V로 4.7kΩ 정도의 풀업 저항을 연결합니다. 센서 구동 전원과 데이터 신호 레벨을 제품 명세에 따라 확인하세요.
- **팬을 GPIO에 직접 연결하면 안 됩니다.** 모터 사양에 맞는 MOSFET 구동 회로, 역기전력 보호 다이오드(모듈에 내장된 경우 제외), 별도 전원 및 공통 GND를 사용하세요.
- GPIO가 불안정할 때는 해당 환경에 맞는 `lgpio` / GPIO Zero 핀 팩토리를 설정해야 할 수 있습니다.
- 초음파 센서는 옆 센서의 반사파가 섞이지 않도록 각도·간격을 확보하세요.
- LED는 **차량 있음 = ON**입니다. 센서 오류일 때도 LED가 OFF가 되므로 실제 관제에서는 `sensor_ok`, `state=unknown` 필드를 함께 확인해야 합니다.

## MQTT 인터페이스 (임시)

기본 토픽 접두사: `parking/node3/`.

| 토픽 | 방향 | 내용 |
|---|---|---|
| `parking/node3/telemetry` | Node 3 → Node 1 | 매 주기 전체 주차면·환경 상태 JSON |
| `parking/node3/event` | Node 3 → Node 1 | 점유 상태 변경 메시지 |
| `parking/node3/status` | Node 3 → Node 1 | retained online/offline 상태 (LWT 포함) |
| `parking/node3/command` | Node 1 → Node 3 | 환기팬 수동 ON/OFF/AUTO 명령 |

명령 메시지 예:

```json
{"fan": true}
```

```json
{"fan_mode": "auto"}
```

`mosquitto_pub -h <브로커IP> -t parking/node3/command -m '{"fan_mode":"on"}'` 형식으로 수동 제어를 확인할 수 있습니다.

텔레메트리 예:

```json
{
  "node": "node3",
  "timestamp": 1794396000,
  "spots": {
    "A1": {"occupied": true, "state": "occupied", "distance_cm": 10, "sensor_ok": true},
    "A2": {"occupied": false, "state": "free", "distance_cm": 40, "sensor_ok": true},
    "A3": {"occupied": null, "state": "unknown", "distance_cm": null, "sensor_ok": false}
  },
  "available_spots": 1,
  "occupied_spots": 1,
  "unknown_spots": 1,
  "temperature_c": 31.0,
  "humidity_percent": 55.0,
  "fan_on": true,
  "fan_mode": "auto",
  "simulated": false
}
```

센서 값이 불분명하면 빈 자리로 계산하지 않고 `unknown`을 보고합니다. 상태 변경은 연속 2회 감지 시 확정되며, 최초의 유효한 감지는 즉시 적용됩니다. 모든 임계값과 GPIO 핀은 `config.json`에서 변경할 수 있습니다.

## 남은 현장 검증

Raspberry Pi 모델별 GPIO 접근 가능 여부, 센서 ECHO 분압 회로, DHT22 드라이버 읽기, 팬 전원 및 MOSFET, Node 1 실제 MQTT 연동, 팀 합의 통신규약을 테스트해야 합니다.
