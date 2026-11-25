# Node 4 — 사전 정산 키오스크

Raspberry Pi 또는 PC에서 차량 조회 → 차량 선택 → 요금 확인 → 정산 확인 → 서버 처리 결과 확인을 수행합니다.
웹 키오스크, 콘솔, 4x4 키패드 + I²C 1602 LCD를 지원합니다. 실제 금전 결제는 하지 않습니다.

## 실행

```bash
python -m pip install -r requirements.txt
python main.py --demo
python main.py --dry-run
python main.py --web --dry-run     # http://127.0.0.1:8084
python main.py --web               # 실제 Node 1 연결, GPIO 불필요
python main.py --simulate          # 콘솔 + 실제 Node 1 연결
python main.py --offline           # 실물 LCD/키패드 + 가상 데이터
python main.py                     # 실물 LCD/키패드 + 실제 서버
python -m unittest discover -s tests -v
```

Pi의 실물 장치에는 `requirements-pi.txt`도 설치하고 I²C를 활성화해야 합니다.
다른 장치에서 웹 키오스크에 접속해야 할 때만 `--host 0.0.0.0`을 사용하고 신뢰된 실습망으로 제한하세요.

## 설정과 차량 선택

`config.example.json`을 `config.json`으로 복사합니다. 실제 Node 1 IP에 맞춰 다음 두 항목을 함께 바꿉니다.

```json
{"mqtt_host":"192.168.0.10","node1_status_url":"http://192.168.0.10:8080/api/status"}
```

키패드는 끝 4자리만 입력하므로 서버의 활성 세션 목록에서 전체 번호를 찾습니다.
중복 끝번호는 임의로 선택하지 않습니다. 웹 또는 콘솔에서 전체 번호를 선택하고 다시 조회합니다.
한글을 구분해서 표시할 수 없는 1602 LCD에는 `MULTIPLE CARS / USE WEB SCREEN`을 안내합니다.
번호 전체를 콘솔/웹에 입력하면 MQTT로 바로 조회할 수 있습니다.

가상 예제: `1234` → `12가1234`(95분), `5678` → `34나5678`(20분),
`9999` → `78라9999`와 `90마9999` 중 선택. 요금은 기존 Node 1 산식인 기본 1,000원 + 분당 100원(최소 1분)을 사용합니다.
가상 데이터는 실측/실제 입차 기록이 아니며 프로그램 종료 시 사라집니다.

## MQTT

| 토픽 | 방향 | 필드 |
|---|---|---|
| `parking/pay/query` | 4 → 1 | car_num |
| `parking/pay/response` | 1 → 4 | car_num, found, entry_time, duration_min, fee, paid |
| `parking/pay/done` | 4 → 1 | car_num, paid_fee, timestamp |

조회 요금을 확인한 뒤에만 done을 전송하고, 이후 query를 다시 보내 paid=true를 확인합니다.
서버가 제공하지 않는 별도 result 토픽을 기다리지 않습니다. 통신 시간이 초과되면 완료라고 표시하지 않습니다.
원래 프로토콜에는 요청 ID가 없으므로 요청을 순차 처리하고 전체 번호가 다른 응답이나 retained 응답은 무시합니다.
단일 키오스크 실습용이며 다중 키오스크 지원에는 팀 공통 요청 ID 규약이 필요합니다.
선택적 session_id를 제공하는 통합 서버에서는 재입차 세션 혼동도 검사합니다.

## LCD/키패드 배선

키패드 행 BCM5/6/13/19, 열 BCM12/16/20/21. 행마다 직렬 저항을 사용하고 커넥터 핀 배열을 실측합니다.
LCD SDA=BCM2, SCL=BCM3, I²C 주소 기본 0x27. 모듈 전압과 풀업을 확인하고 5V 신호는 Pi GPIO에 직접 넣지 않습니다.
키패드 `*`: 삭제, `#`: 조회, `A` 또는 `#`: 정산 확인, `B`: 취소, `D`: 종료.
실제 GPIO Zero의 pull-up 입력은 물리 LOW일 때 `is_active=True`입니다.

## 검증과 한계

웹의 명시적 확인/취소, 중복 차량 선택, 요청 시간 초과, 잘못된 응답, 중복 처리 방지,
실제 gpiozero 라이브러리의 모의 핀, TCP MQTT와 Node 1 DB 갱신을 시험했습니다.
실물 키패드·LCD 배선/주소/명암, 실제 Pi 네트워크 및 결제 단말은 검증하지 않았습니다.

## Raspberry Pi Chromium 키오스크

Node 1(Pi 5)과 Node 4(Pi 4)를 같은 네트워크에 연결하고, Pi 5에서 MQTT 브로커와 Node 1 서버를 실행합니다. Pi 5에서 `hostname -I`로 확인한 네트워크 IP를 아래 예시의 `192.168.1.50` 대신 넣으세요.

```bash
# Pi 4의 데스크톱에서 저장소 루트 기준 (Node 4 의존성이 설치된 가상환경)
.venv/bin/python tools/run_pi_kiosk_demo.py 192.168.1.50
```

실행기가 Node 1 웹 API(기본 8080)와 MQTT(기본 1883) 주소를 설정하고 Chromium을 전체 화면으로 엽니다. Node 1 IP가 바뀌면 실행 명령의 첫 번째 인자만 바꾸고 다시 실행하세요. Pi 4에서 열리는 주소는 `http://127.0.0.1:8084/` 그대로입니다. 화면의 **카드 삽입** 버튼은 정산 시뮬레이션이며, 실제 카드 결제를 하지 않습니다.
