# Node 3 — 주차면 감지 및 환경 제어

Raspberry Pi Python MQTT client. `--simulate` works on Windows without GPIO hardware.

```powershell
py -m pip install -r requirements.txt
py main.py --simulate --dry-run
```

실제 MQTT: `config.example.json`을 `config.json`으로 복사하고 브로커 주소를 설정한 뒤 `py main.py --simulate` 실행.
라즈베리파이 GPIO: `python3 main.py` 실행. `gpiozero`와 `lgpio`(환경에 따라) 설치 필요.

Topics: `parking/node3/status`, `parking/node3/telemetry`, `parking/node3/command`. JSON payload. command example: `{"fan":true}` or `{"fan":false}`. Fan GPIO는 MOSFET 구동 회로를 통해 연결합니다.

기본 BCM GPIO: 거리 센서 TRIG=23/ECHO=24 (ECHO 3.3V 분압 필수), 점유 LED=17, 팬 MOSFET=27. DHT22는 초기 버전에서 시뮬레이션 값만 제공하며 실제 연결 시 센서 드라이버를 추가해야 합니다.
