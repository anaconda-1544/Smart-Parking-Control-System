# Node 1 — 중앙 관제 서버

기존 Flask 관제와 TinyDB 구조를 유지하면서 입차 예약, 물리 점유, 정산 상태를 분리했습니다.
MQTT 브로커는 별도로 실행하며 웹 기본 포트는 8080입니다.

```bash
python -m pip install -r node1/requirements.txt
python node1/server.py
```

Pi 실물 GPIO는 `node1/requirements-pi.txt`를 설치합니다. PC에서는 GPIO 없는 모드로 실행됩니다.
환경변수: `MQTT_HOST`(localhost), `MQTT_PORT`(1883), `WEB_HOST`(0.0.0.0), `WEB_PORT`(8080),
`PARKING_DB_PATH`(~/smart_parking/parking_db.json), `PARKING_SLOT_IDS`(A1,A2,A3),
`PARKING_SENSOR_TIMEOUT`(15초), `PARKING_DISABLE_GPIO=1`(강제 소프트웨어 시험).
DB 상위 폴더는 자동 생성합니다. 한 DB 파일을 여러 서버 프로세스에서 동시에 사용하지 마세요.

실행 중 표준출력에 시각과 로그 수준이 표시됩니다. 입출차 승인·거부, 주차면·환경 갱신, 요금 조회,
정산 완료·거부·중복 확인, 환기팬 제어 요청을 확인할 수 있습니다. 표준출력을 파일로 보내도 즉시 기록됩니다.

입차 승인 때 공간을 예약합니다. 센서가 아직 EMPTY여도 활성 세션이 있으면 다른 차량에 배정하지 않습니다.
센서 보고가 없거나 오래된 공간은 UNKNOWN입니다. 첫 센서 보고 전 입차는 허용하지 않습니다.
출차 후에도 센서가 OCCUPIED면 공간을 새로 배정하지 않습니다.
관제의 ‘입차 가능’과 ‘센서상 빈자리’는 의도적으로 다른 값입니다.

요금은 기존 산식인 기본 1,000원 + max(1, 경과 분 내림) × 100원입니다.
정산은 최근 120초 내 조회 요금과 일치해야 반영하고 QoS1 중복 처리는 같은 결제로 처리합니다.
`/api/status`는 기존 slots/sessions/env와 추가 capacity를 제공합니다.
환기팬 제어는 `/api/fan_toggle`로 수동 토글, JSON `{"mode":"AUTO"}`로 자동 복귀합니다.

```bash
python -m unittest discover -s node1/tests -v
python tools/test_integration.py
```

독립 시뮬레이터 `mock_client.py`는 실습용 빈 DB에서 사용하세요. 일반 운영 DB를 초기화하는 기능은 없습니다.
이번 변경은 실물 LED/부저/스위치를 새로 측정한 것이 아닙니다.
