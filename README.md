# Smart Parking Control System — Node 3

IoT 스마트 주차 관제 시스템의 주차면 감지·환경 제어 노드입니다. Raspberry Pi에서 실행합니다.

- [Node 3 실행 및 연결 안내](node3/README.md)
- 기능: 초음파 차량 감지, LED 및 팬 제어, MQTT 상태 전송
- 초기 단계에서는 GPIO 없이 시뮬레이션 테스트도 가능합니다.

```powershell
py node3/main.py --dry-run --once
```
