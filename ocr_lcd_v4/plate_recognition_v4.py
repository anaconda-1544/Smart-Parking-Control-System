import subprocess
import re
import cv2
import serial
import time
from collections import Counter

MAX_ATTEMPTS = 5
REQUIRED_MATCHES = 2

SERIAL_PORT = "/dev/ttyACM0"
BAUD_RATE = 9600

HANGUL_MAP = {
    "가": "GA", "나": "NA", "다": "DA",
    "라": "RA", "마": "MA", "거": "GEO",
    "너": "NEO", "더": "DEO", "러": "REO",
    "머": "MEO", "버": "BEO", "서": "SEO",
    "어": "EO", "저": "JEO", "고": "GO",
    "노": "NO", "도": "DO", "로": "RO",
    "모": "MO", "보": "BO", "소": "SO",
    "오": "O", "조": "JO", "구": "GU",
    "누": "NU", "두": "DU", "루": "RU",
    "무": "MU", "부": "BU", "수": "SU",
    "우": "U", "주": "JU", "아": "A",
    "바": "BA", "사": "SA", "자": "JA",
    "하": "HA", "허": "HEO", "호": "HO",
    "배": "BAE"
}


def capture_image():
    subprocess.run([
        "fswebcam",
        "-d", "/dev/video0",
        "-r", "1920x1080",
        "--no-banner",
        "-S", "60",
        "plate.jpg"
    ], check=True,
       stdout=subprocess.DEVNULL,
       stderr=subprocess.DEVNULL)


def preprocess_image():
    img = cv2.imread("plate.jpg")

    if img is None:
        raise RuntimeError("Cannot read image")

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    gray = cv2.resize(
        gray, None,
        fx=1.5, fy=1.5,
        interpolation=cv2.INTER_CUBIC
    )

    _, binary = cv2.threshold(
        gray, 0, 255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )

    cv2.imwrite("plate_gray.jpg", gray)
    cv2.imwrite("plate_binary.png", binary)


def recognize_plate():
    for filename in [
        "plate.jpg",
        "plate_gray.jpg",
        "plate_binary.png"
    ]:
        for psm in ["6", "7"]:
            result = subprocess.check_output([
                "tesseract",
                filename,
                "stdout",
                "-l", "kor+eng",
                "--psm", psm
            ], text=True, encoding="utf-8",
               stderr=subprocess.DEVNULL)

            result = re.sub(r"\s+", "", result)

            matches = re.findall(
                r"(?<![0-9])[0-9]{2,3}[가-힣][0-9]{4}(?![0-9])",
                result
            )

            matches = [
                p for p in matches
                if any(c in HANGUL_MAP for c in p)
            ]

            if len(set(matches)) == 1:
                return matches[0]

    return None


def verify_plate():
    votes = Counter()

    for attempt in range(1, MAX_ATTEMPTS + 1):
        print(f"\nAttempt {attempt}/{MAX_ATTEMPTS}")

        capture_image()
        preprocess_image()

        plate = recognize_plate()

        if plate is None:
            print("No valid plate detected.")
            continue

        votes[plate] += 1

        print("Candidate:", plate)
        print("Votes:", dict(votes))

        if votes[plate] >= REQUIRED_MATCHES:
            return plate

    return None


def convert_plate(plate):
    return "".join(
        HANGUL_MAP.get(char, char)
        for char in plate
    )


def send_to_lcd(ser, plate):
    lcd_plate = convert_plate(plate)

    ser.reset_input_buffer()
    ser.write((lcd_plate + "\n").encode("ascii"))

    print("LCD message:", lcd_plate)

    response = ser.readline().decode().strip()

    if response == "OK":
        print("LCD update acknowledged.")
    else:
        print("LCD response not confirmed.")


def main():
    with serial.Serial(
        SERIAL_PORT, BAUD_RATE, timeout=3
    ) as ser:

        time.sleep(3)
        ser.reset_input_buffer()

        print("Arduino connected.")
        print("Parking system ready.")

        while True:
            command = input(
                "\nPress Enter to capture (q to quit): "
            )

            if command.lower() == "q":
                break

            try:
                plate = verify_plate()

                if plate:
                    print("\nVERIFIED:", plate)
                    print("WELCOME,", plate)
                    send_to_lcd(ser, plate)
                else:
                    print("\nVerification failed.")
                    print("Please try again.")

            except (subprocess.CalledProcessError,
                    RuntimeError, serial.SerialException) as e:
                print("Error:", e)


if __name__ == "__main__":
    main()
