# 소프트웨어 검증 기록

## 실행 환경

2026-11-24에 Windows 로컬 PC와 Python 3.14.7의 테스트용 격리 가상환경에서 재검증했습니다.
주요 설치 버전: paho-mqtt 2.2.0, Flask 3.1.3, TinyDB 4.9.0, gpiozero 2.0.1.post3, amqtt 0.12.2.

## 결과

| 구분 | 결과 | 실제로 사용한 범위 |
|---|---|---|
| Node 1 단위/API 테스트 | 16개 통과 | 임시 TinyDB, 실제 서버 핸들러, Flask 테스트 클라이언트, 정산 결과별 로그 |
| Node 3 단위/어댑터 테스트 | 27개 통과 | 주차 판정, 팬 제어, 모의 센서/GPIO, MQTT 메시지 형식 |
| Node 4 단위/웹/어댑터 테스트 | 33개 통과 | 요금·상태 검증, 웹 확인/취소/차량 선택, MQTT 응답, gpiozero 모의 핀 |
| TCP MQTT 통합 | 10개 시나리오 통과 | 루프백 브로커, Node 1 관제 HTTP·실시간 로그, Node 3/4 클라이언트 |
| 기존 프리셋 클라이언트 | 3개 시나리오 통과 | 정상 입출차, 미정산 출차 거부, 전체 만차 거부 |

전체 단위/모의 장치 테스트 수는 76개입니다. gpiozero의 pull-up 입력 극성은 실제 설치된 라이브러리의 MockFactory로 검증했습니다.
실물 GPIO 전압·타이밍을 측정한 결과가 아닙니다.

Node 3 `main.py --simulate`와 Node 4 `main.py --web`도 별도 프로세스로 실행했습니다. 가상 습도 변화에 따른 팬 상태가
Node 1에 전달됐으며 웹 키오스크에서 끝번호 중복, 차량 선택, 취소, 정산 확인 뒤 출차까지 검증했습니다.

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

Node 3가 보고를 중단하면 설정된 시간 뒤 Node 1의 주차면은 `UNKNOWN`이 됩니다. 온습도와 팬은 당시 마지막 수치와 상태로 표시됩니다.
