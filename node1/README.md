# SmartParking - Node 1 (관제 서버 · MQTT 브로커)

중앙대학교 IoT 전공 텀프로젝트 4-Node 분산 스마트 주차 관제 시스템의 Node 1(메인 관제 서버) 저장소입니다.

## 주요 구성 파일
- server.py: Flask 웹 대시보드(포트 8080), MQTT 송수신 핸들러, 관제실 GPIO 제어 (rpi-lgpio 미설치/PC 환경에서는 자동으로 Mock 모드로 동작)
- db_manager.py: TinyDB(parking_db.json) 기반 A1~A3 주차면 및 차량 세션 관리
- mock_client.py: Node 2/3/4 없이 단독 시나리오 검증용 MQTT 시뮬레이터

## 팀원 로컬 테스트 실행 방법
1. Mosquitto MQTT 브로커 실행 (기본 포트 1883)
2. 가상환경 생성 및 패키지 설치:
   python3 -m venv venv && source venv/bin/activate && pip install flask paho-mqtt tinydb
   (라즈베리파이 실물 GPIO 연동 시 rpi-lgpio 추가 설치)
3. 서버 실행: python3 server.py
4. 대시보드 접속: http://localhost:8080 (1.5초마다 자동 갱신)
5. 단독 시뮬레이션: 별도 터미널에서 python3 mock_client.py 실행
