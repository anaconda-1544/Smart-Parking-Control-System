# Smart Parking Control System - Node 2

## 구현 완료 기능
- USB 웹캠을 이용한 Full HD 번호판 촬영
- OpenCV 이미지 전처리
- Tesseract 한글 및 숫자 OCR
- 최대 5회 촬영 중 동일 번호판 2회 인식 시 검증 완료
- Raspberry Pi와 Arduino UNO 간 USB 시리얼 통신
- LCD 환영 메시지 및 차량 번호 출력

## 사용 장비
- Raspberry Pi 400
- Logitech C922 Webcam
- Arduino UNO
- I2C LCD 16x2

## Raspberry Pi 패키지 설치

sudo apt update
sudo apt install -y fswebcam tesseract-ocr tesseract-ocr-kor tesseract-ocr-eng python3-opencv python3-serial

## LCD 배선
LCD GND -> Arduino GND
LCD VCC -> Arduino 5V
LCD SDA -> Arduino A4
LCD SCL -> Arduino A5

## Arduino 설정
- Board: Arduino UNO
- Library: LiquidCrystal_I2C
- LCD Address: 0x3F
- Baud Rate: 9600
- lcd_display.ino 업로드

## 실행 방법
1. 웹캠과 Arduino를 Raspberry Pi에 USB로 연결
2. Python 코드가 저장된 디렉터리로 이동
3. python3 plate_recognition_v4.py 실행
4. 번호판을 웹캠 앞에 놓고 Enter 입력
5. 인식 결과 및 LCD 출력 확인
6. q 입력 시 종료

## 장치 설정
- Webcam: /dev/video0
- Arduino: /dev/ttyACM0
- 장치 번호가 다르면 Python 코드에서 수정
- 시리얼 권한 오류 시:
  sudo usermod -aG dialout $USER
  이후 로그아웃 후 다시 로그인

## 테스트 번호판
12가3456 -> 12GA3456
34나5678 -> 34NA5678
56다7890 -> 56DA7890

## 향후 구현 예정
- 차량 접근 감지 및 자동 촬영
- Node 1 MQTT 통신
- 입출차 허가 및 거부 처리
- 서보모터 차단기 제어

현재 WELCOME 메시지는 OCR 검증 성공을 의미하며,
서버의 실제 입차 허가를 의미하지 않음.
인식 실패 시 LCD에 이전 메시지가 남을 수 있음.
