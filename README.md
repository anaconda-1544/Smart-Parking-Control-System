# Node 2 — Parking Gate Vision + LCD (no servo)

## Wiring
Arduino UNO I2C LCD: VCC -> 5V, GND -> GND, SDA -> A4, SCL -> A5. Raspberry Pi 400 -> Arduino UNO USB. USB webcam -> Raspberry Pi 400 USB.

## Setup (Raspberry Pi OS desktop)
```bash
sudo apt update
sudo apt install -y python3-opencv python3-numpy python3-pytesseract tesseract-ocr tesseract-ocr-kor python3-serial python3-paho-mqtt
```
If your OS package version of paho-mqtt is older than 2.0, create a virtual environment with `python3 -m venv --system-site-packages .venv`, activate it, and `pip install 'paho-mqtt>=2.0'`.

Upload `lcd_display.ino` to Arduino UNO using Arduino IDE. Ensure LiquidCrystal_I2C library is installed. Check LCD I2C address (often 0x27 or 0x3F).

## Run
```bash
python3 node2.py --demo --serial /dev/ttyACM0
python3 node2.py --broker 192.168.0.10 --serial /dev/ttyACM0
```
Replace broker IP with Node 1's MQTT broker address. Omit `--serial` to run without LCD. `--demo` simulates approval and must not be used for real gate control.

Controls: `SPACE` = OCR scan in central rectangle; `m` = toggle entry/exit; `q` = quit. Align plate within green rectangle. Sends `parking/gate/entry` or `parking/gate/exit` with `car_num` and `timestamp`; subscribes to `parking/gate/control`. Uses 5-second duplicate suppression. LCD displays English ASCII status strings (16 characters max per line).

## Limitations / integration
- Prototype OCR uses a fixed region of interest and Tesseract Korean model; recognition accuracy depends on light, focus, camera angle and plate type.
- The current team protocol does not include request IDs or car numbers in control replies; process only one request at a time. A 15-second timeout avoids indefinite blocking. Confirm with Node 1 teammate that responses are not retained (`retain=false`).
- No servo control and no MJPEG video streaming are included in this version.
- This prototype has not been hardware-tested. Verify LCD library API and I2C address on your hardware.
