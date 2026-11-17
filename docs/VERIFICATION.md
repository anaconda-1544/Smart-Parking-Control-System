# 소프트웨어 검증 기록

## 실행 환경

Windows 로컬 PC, Python 3.14.7. 테스트용 격리 가상환경을 사용했습니다.
주요 설치 버전: paho-mqtt 2.2.0, Flask 3.1.3, TinyDB 4.9.0, gpiozero 2.0.1.post3, amqtt 0.12.2.

## 결과

| 구분 | 결과 | 실제로 사용한 범위 |
|---|---|---|
| Node 1 단위/API 테스트 | 15개 통과 | 임시 TinyDB, 실제 서버 핸들러 및 Flask test client |
| Node 3 단위/어댑터 테스트 | 27개 통과 | 주차 판정, 팬 제어, 모의 센서/GPIO, MQTT 메시지 형식 |
| Node 4 단위/웹/어댑터 테스트 | 33개 통과 | 요금·상태 검증, 웹 확인/취소/차량 선택, MQTT 응답, gpiozero 모의 핀 |
| TCP MQTT 통합 | 9개 시나리오 통과 | 실제 루프백 브로커와 별도 Node 1 프로세스, HTTP 상태 조회, Node 3/4 클라이언트 |
| 기존 프리셋 클라이언트 | 3개 시나리오 통과 | 정상 입출차, 미정산 출차 거부, 전체 만차 거부 |

전체 단위/모의 장치 테스트 수는 75개입니다. gpiozero의 pull-up 입력 극성은 실제 설치된 라이브러리의 MockFactory로 검증했습니다.
실물 GPIO 전압·타이밍을 측정한 결과가 아닙니다.

## 재현 명령

```bash
python -m pip install -r requirements-test.txt
python tools/run_checks.py
python tools/test_integration.py
python tools/test_integration.py --mock-presets
```

선택적으로 `--report 결과.json`을 지정해 구조화된 테스트 결과를 저장할 수 있습니다.
각 통합 테스트는 임시 DB, 루프백 전용 포트, 테스트 프로세스를 만들고 종료 시 정리합니다.
운영 DB를 초기화하거나 기존 서버 프로세스를 중지하지 않습니다.

## 이번 검증으로 보장하지 않는 사항

실제 Raspberry Pi의 OS별 드라이버 호환성, 센서 거리 정확도와 초음파 간섭, DHT22 응답 시간,
모터 전원과 PWM 출력, LCD 주소와 글자 표시, 실제 무선망 통신, Node 2 OCR 정확도는 아직 실측하지 않았습니다.
서보 차단기 및 HTTP 영상 송출은 현재 Node 2 코드에 구현되어 있지 않습니다.
이 항목들은 `DEMO_PLAN.md`의 현장 체크리스트로 확인해야 합니다.
