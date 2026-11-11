# Node 4 — 사전 정산 키오스크

Raspberry Pi Python MQTT client. Windows에서도 콘솔로 시연 가능합니다.

```powershell
py -m pip install -r requirements.txt
py main.py --simulate --dry-run
```

실제 MQTT: `config.example.json`을 `config.json`으로 복사하여 브로커 주소를 설정한 후 `py main.py` 실행 (`simulate`는 `false`로 유지). `--simulate` 또는 `--dry-run`은 MQTT 연결 없이 독립 시뮬레이션을 실행합니다.
차량번호를 입력하면 `parking/node4/payment/request`에 JSON 요청을 발행합니다. Node 1은 `parking/node4/payment/response`로 동일한 `request_id`를 포함하여 `fee`, `status`, `message`를 응답합니다. 정산 확정은 `parking/node4/payment/confirm`으로 전송합니다. 이는 **임시 제안 프로토콜**로, 팀 통신 규약 확정 시 변경해야 합니다.

초기 버전은 콘솔 입력/출력이며 실제 LCD·키패드 드라이버는 추후 연결합니다. `--dry-run`은 MQTT 없이 동작을 확인하는 모드입니다.
