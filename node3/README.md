# Node 3 — 주차 구역 및 환경 제어

Raspberry Pi의 A1~A3 초음파 센서, 녹색/적색 LED, DHT22, 환기팬을 제어합니다.
물리 빈자리 수를 관측하며 전체 입차 가능 수는 Node 1의 활성 세션 예약과 함께 계산합니다.

## 실행

```bash
python main.py --dry-run --cycles 6 --scenario humidity --interval 0
python main.py --dry-run --scenario fault --cycles 3 --interval 0
python main.py --simulate                 # 가상 센서 + 실제 MQTT
python main.py --offline                  # 실물 센서, MQTT 없음
python main.py                            # 실물 센서 + MQTT
python -m unittest discover -s tests -v
```

`config.example.json`을 `config.json`으로 복사하여 MQTT 호스트와 핀을 수정하세요.
Pi에서는 가상환경에 `requirements-pi.txt`를 설치하고 환경에 맞는 GPIO 백엔드 및 DHT 드라이버를 확인합니다.
A1만 사용하는 설정은 `config.a1.example.json`입니다. Node 1도 `PARKING_SLOT_IDS=A1`로 맞춥니다.

## 동작

빈자리는 녹색, 점유는 적색, 배정 안내 중에는 녹색 점멸입니다. 측정 불명은 UNKNOWN이며 빈자리로 보고하지 않습니다.
기존 단일 LED 배선도 동작합니다. `green_led_bcm`가 없으면 점유 LED와 안내 점멸만 표시됩니다.
주차 상태는 거리 18cm 미만 점유, 24cm 이상 빈자리, 연속 2회 확인을 기본으로 사용합니다.
온도 30/28°C, 습도 70/65%의 히스테리시스를 각각 적용하며 어느 하나가 높으면 팬을 작동시킵니다.
이 수치는 시연용 설정값이고 발표에서 확정된 수치나 실측 최적값이 아닙니다.
수동 ON/OFF가 우선하며 AUTO로 복귀할 수 있습니다.
선택적 PWM은 `fan_pwm_enabled=true`, `fan_duty_cycle=0~1`로 설정합니다. 기본은 ON/OFF, duty=1입니다.

## BCM 배선 예시

| 구역 | TRIG / ECHO | 적색 LED | 선택적 녹색 LED |
|---|---|---|---|
| A1 | 23 / 24 | 17 | 12 |
| A2 | 5 / 6 | 22 | 13 |
| A3 | 16 / 20 | 26 | 19 |

DHT22 DATA=4, 팬 드라이버=27. 이는 코드의 기본 핀 배치이며 실제 보유 장비에 맞춰 조정합니다.
HC-SR04 ECHO 5V는 분압/레벨 변환 후 연결합니다. LED에는 전류 제한 저항이 필요합니다.
모터는 GPIO에 직접 연결하지 않고 적절한 드라이버, 외부 전원, 공통 GND를 사용합니다.
다중 초음파 센서의 반사파 간섭은 실제 배치에서 검증해야 합니다.

## 팀 통신 규약

| 방향 | 토픽 | 내용 |
|---|---|---|
| 송신 | `parking/slot/status` | slot_id, status=EMPTY/OCCUPIED, distance_cm |
| 송신 | `parking/env/warning` | temp, humi, is_warning, fan_on |
| 수신 | `parking/slot/guide` | slot_id, guide_on, car_num |
| 수신 | `parking/env/control` | fan_cmd=ON/OFF/AUTO, mode=MANUAL/AUTO |

`{"fan_cmd":"OFF","mode":"MANUAL"}`로 수동 정지,
`{"fan_cmd":"AUTO","mode":"AUTO"}`로 자동 복귀합니다.
오류 확장 `status=UNKNOWN, distance_cm=null`을 보낼 수 있습니다. Node 1 통합본은 이를 빈자리로 계산하지 않습니다.
온습도 오류 역시 null로 보고합니다. 서버는 최신 센서 보고가 없는 공간을 입차 대상으로 삼지 않습니다.
`parking/node3/status`는 부가적인 online/offline 진단용입니다.

## 검증 상태

순수 로직, 모의 GPIO, 습도 단독/오류 입력, MQTT payload 및 Node 1 TCP 통합을 시험했습니다.
실물 Raspberry Pi의 배선, 온습도 지연, LED/팬 출력은 이번 변경에서 측정하지 않았습니다.
