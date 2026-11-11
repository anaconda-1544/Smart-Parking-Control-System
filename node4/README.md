# Node 4 — 사전 정산 키오스크

Raspberry Pi 기반 사전 정산 키오스크의 **Node 4 전용 코드**입니다. 번호판을 입력해 Node 1 서버에 요금을 조회하고, 사용자가 정산을 확인하면 서버에 확정 요청을 보내고 **최종 결과 응답을 받은 후에만 완료 표시**합니다.

실제 PG사 연동이나 금전 결제는 없으며, 현재 구현은 프로젝트 발표를 위한 **정산 흐름의 모의 동작**입니다. Node 1의 MQTT 토픽 및 JSON 규약은 추후 팀원과 합의해야 합니다.

## 구현 내용

- 4×4 키패드에서 번호판 **끝 숫자 4자리** 입력 (`*` 삭제, `#` 조회, `D` 입력 취소)
- PCF8574 I²C 1602 LCD 표시(영문·숫자), 조회·요금·취소·처리 중·완료·오류 메시지
- MQTT JSON: 차량번호 조회 → 응답 → 정산 확정 요청 → 최종 결과 수신
- 각 요청에 `request_id`를 부여해 이전 응답과 혼동 방지, 연결/응답 시간 초과 처리
- 수동 확인 `A`(혹은 `#`), 취소 `B`(혹은 `D`/`*`)
- 서버 없이 실행하는 가상 요금 계산 및 모의 차량 데이터
- Windows 콘솔 시뮬레이션 / Raspberry Pi 실제 장치 선택
- Python 표준 라이브러리 자동 테스트 및 MQTT·GPIO 모의 테스트

## 디렉터리

```text
node4/
├── main.py               # 실행 및 사용자 흐름
├── domain.py             # 차량번호·요금·요청/응답 검증
├── hardware.py           # 키패드 + I2C LCD / Windows 콘솔
├── transport.py          # MQTT 클라이언트와 응답 동기화
├── config.example.json   # MQTT/GPIO/LCD 구성
├── requirements.txt
├── requirements-pi.txt
├── tests/
└── README.md
```

## Windows 즉시 시연

저장소 최상위에서:

```powershell
py node4/main.py --demo
py node4/main.py --dry-run
py -m unittest discover -s node4/tests -v
```

`--demo`는 `1234` 차량을 자동 조회·확인하고 결과를 출력합니다. `--dry-run`은 콘솔에서 직접 차량번호와 정산 여부를 입력합니다. 두 모드 모두 라즈베리파이 센서·MQTT 브로커 없이 실행됩니다.

가상 차량 데이터: `1234`(95분), `5678`(20분), `0000`(0분). 그 외 차량은 미등록으로 표시됩니다. 가상 요금은 최초 30분 1,000원, 이후 10분당 500원, 0분 0원입니다. 실제 요금 정책이 아닙니다.

## Raspberry Pi 설치·배선

Raspberry Pi OS에서 I²C를 활성화합니다:

```bash
sudo raspi-config
# Interface Options → I2C → Enable
sudo apt update
sudo apt install -y python3-venv python3-lgpio i2c-tools
cd ~/Smart-Parking-Control-System/node4
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
pip install -r requirements-pi.txt
cp config.example.json config.json
nano config.json
sudo i2cdetect -y 1
```

GPIO는 **BCM 번호**이고 LCD 4×4 키패드 배선은 다음과 같습니다.

| 장치 | 라즈베리파이 연결 |
|---|---|
| LCD PCF8574 SDA | BCM2 / 물리 핀 3 |
| LCD PCF8574 SCL | BCM3 / 물리 핀 5 |
| LCD GND | Pi GND |
| LCD 전원 | 모듈 정격 전압 확인 (5V 모듈에는 I²C 양방향 레벨 시프터 권장) |
| 키패드 행 R1~R4 | BCM5 / 6 / 13 / 19 |
| 키패드 열 C1~C4 | BCM12 / 16 / 20 / 21 |

**5V I²C 신호를 Pi의 3.3V GPIO에 직접 인가하지 마세요.** LCD 백팩의 풀업 저항 및 구동 전원을 확인하고 필요한 경우 3.3V↔5V 양방향 레벨 시프터를 사용합니다. 각 키패드 행에 **330Ω 이상 직렬 저항**을 연결하면 다중 키 동시 입력에서 행간 단락 전류를 제한할 수 있습니다. GPIO 핀은 보드별로 사용 가능 여부를 확인하세요.

LCD 주소는 제품에 따라 `0x27`, `0x3f` 등으로 다릅니다. `i2cdetect -y 1`로 확인하고 `config.json`의 `lcd.address`를 변경합니다. 일반적인 1602 LCD는 한글을 표시할 수 없으므로 영문 안내를 사용합니다.

Raspberry Pi에 실물 키패드/LCD를 연결했지만 서버가 없으면:

```bash
python3 main.py --offline
```

실제 MQTT 서버와 연결하려면 `config.json`에서 `mqtt_host`를 Node 1의 주소로, `simulate`를 `false`로 설정합니다.

```bash
python3 main.py
```

Windows 콘솔로 실제 MQTT 서버 연동만 시험하려면 `py node4/main.py --simulate`를 사용합니다. MQTT 인증 계정은 `MQTT_USERNAME`, `MQTT_PASSWORD` 환경변수로 전달할 수 있습니다. 개인 설정 파일 `config.json`은 Git에서 제외됩니다.

## MQTT 인터페이스 (Node 1 협의 전 임시 규약)

| 토픽 | 방향 | 메시지 |
|---|---|---|
| `parking/node4/payment/request` | Node 4 → Node 1 | 차량별 요금 조회 |
| `parking/node4/payment/response` | Node 1 → Node 4 | 요금 조회 응답 |
| `parking/node4/payment/confirm` | Node 4 → Node 1 | 모의 정산 확정 요청 |
| `parking/node4/payment/result` | Node 1 → Node 4 | 모의 정산 최종 결과 |

조회 요청:

```json
{"node":"node4","request_id":"d693e77b-4dc4-4e74-985d-ae1e7ab80d8e","plate":"1234","timestamp":1794396000}
```

조회 응답 (`request_id` 동일해야 함):

```json
{"request_id":"d693e77b-4dc4-4e74-985d-ae1e7ab80d8e","status":"pending","fee":4500,"message":"95 min"}
```

정산 확인 요청:

```json
{"node":"node4","request_id":"d693e77b-4dc4-4e74-985d-ae1e7ab80d8e","plate":"1234","timestamp":1794396010,"action":"confirm"}
```

정산 결과 응답:

```json
{"request_id":"d693e77b-4dc4-4e74-985d-ae1e7ab80d8e","status":"paid"}
```

특히 **Node 1이 최종 `result`를 반환하지 않으면 정산 완료로 표시하지 않습니다.** 요청 타임아웃 시 실패 여부를 임의 판정하지 않으며 관리자 확인을 요구합니다.

## 남은 실물 검증

Pi 4/5 환경에서 GPIO 입력·행렬 키패드 정확도, I²C LCD 주소와 전압, MQTT Node 1 상호 운용, 실제 차량 DB 매칭 정책을 현장에서 확인해야 합니다. 차량번호 마지막 4자리만으로는 동일한 차량이 여러 대 존재할 수 있으므로, 중복 시 Node 1에서 추가 차량 선택 또는 식별 규칙을 제공해야 합니다.
