# Smart Parking Control System

IoT 스마트 주차 관제 시스템 (Raspberry Pi 기반)

## 저장소 구성

- `node1/`: 중앙 관제 서버 (추후 병합)
- `node2/`: 번호판 인식 및 차단기 (추후 병합)
- [`node3/`](https://github.com/anaconda-1544/Smart-Parking-Control-System/blob/main/node3/README.md): 주차면 점유 감지, LED, 팬 제어, MQTT 상태 전송
- [`node4/`](https://github.com/anaconda-1544/Smart-Parking-Control-System/blob/main/node4/README.md): 차량번호 입력, 정산 요청 및 응답, 정산 확인 메시지 (초기 콘솔 UI)

## 로컬 기능 검증 (Windows / Raspberry Pi)

```powershell
py node3/main.py --dry-run --once
py node4/main.py --dry-run
```

첫 명령은 센서 데이터 1회를 출력합니다. 둘째 명령은 차량번호를 입력하여 가상 요금 및 정산 확인 흐름을 시험합니다. 두 명령 모두 GPIO와 MQTT 브로커가 필요하지 않습니다.

## Raspberry Pi에서 실행

각 노드의 `requirements.txt` 설치 및 `config.example.json`을 `config.json`으로 복사하고 MQTT 브로커 주소를 설정합니다. Node 3은 GPIO 장치를 연결하고 `python3 node3/main.py`로 실행합니다. Node 4는 아직 콘솔 키오스크 UI이며 `python3 node4/main.py`로 MQTT 연동을 시작합니다.

Node 3의 기본 GPIO: HC-SR04 TRIG=BCM23, ECHO=BCM24 (반드시 3.3V 레벨 변환), LED=BCM17, 팬 MOSFET=BCM27. 상세 내용은 각 폴더의 README를 참조하세요.
