import cv2
import time
import subprocess
import os
from node2_mqtt import ParkingMQTT
from plate_recognition_v6 import verify_plate

MOTION_THRESHOLD = 1.5
STOP_THRESHOLD = 2.0
MOTION_TIME = 0.2
STOP_TIME = 0.8
COMPARE_INTERVAL = 0.2

EMPTY_THRESHOLD = 3.0
DEPARTURE_THRESHOLD = 35.0
ARRIVAL_THRESHOLD = 40.0
REARM_DELAY = 3.0
clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
EMPTY_TIME = 1.5


def open_camera():
    cap = cv2.VideoCapture(0, cv2.CAP_V4L2)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    if not cap.isOpened():
        cap.release()
        raise RuntimeError("Camera open failed.")

    return cap


def preprocess(frame):
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.GaussianBlur(gray, (11, 11), 0)


def difference_ratio(a, b):
    diff = cv2.absdiff(a, b)
    _, thresh = cv2.threshold(
        diff, 20, 255, cv2.THRESH_BINARY
    )
    return cv2.countNonZero(thresh) / thresh.size * 100


def warmup(cap):
    start = time.monotonic()
    gray = None

    while time.monotonic() - start < 2.0:
        ret, frame = cap.read()
        if ret:
            gray = preprocess(frame)

    if gray is None:
        raise RuntimeError("No camera frames.")

    return gray


cap = None
mqtt_link = ParkingMQTT(
    os.environ.get("MQTT_BROKER", "localhost")
)
mode = os.environ.get("GATE_MODE", "entry")

try:
    mqtt_link.connect()
    cap = open_camera()

    print("Keep camera area empty.")
    print("Calibrating background...")

    background = warmup(cap)
    previous = background.copy()

    state = "WAITING"
    motion_start = None
    stop_start = None
    empty_start = None
    last_compare = 0
    rearm_until = 0

    print("Background ready.")
    print("Waiting for vehicle...")

    while True:
        ret, frame = cap.read()

        if not ret:
            motion_start = None
            stop_start = None
            empty_start = None
            continue

        now = time.monotonic()

        if now - last_compare < COMPARE_INTERVAL:
            continue

        last_compare = now
        gray = preprocess(frame)

        ratio = difference_ratio(previous, gray)
        bg_ratio = difference_ratio(
            clahe.apply(background),
            clahe.apply(gray)
        )

        previous = gray

        if state == "WAITING":
            if now < rearm_until:
                motion_start = None
                continue

            if ratio >= MOTION_THRESHOLD and bg_ratio >= ARRIVAL_THRESHOLD:
                if motion_start is None:
                    motion_start = now

                elif now - motion_start >= MOTION_TIME:
                    state = "APPROACHING"
                    stop_start = None
                    print("Vehicle approaching...")

            else:
                motion_start = None

        elif state == "APPROACHING":

            print(f"Motion ratio: {ratio:.2f}%")

            if ratio < STOP_THRESHOLD:
                if stop_start is None:
                    stop_start = now

                elif now - stop_start >= STOP_TIME:

                    if bg_ratio < ARRIVAL_THRESHOLD:
                        state = "WAITING"
                        motion_start = None
                        stop_start = None
                        print("No object remaining.")
                        continue

                    print("Vehicle stopped.")
                    print("OCR TRIGGER!")

                    state = "RECOGNIZING"

                    cap.release()
                    time.sleep(0.3)

                    try:
                        plate = verify_plate()

                        if plate:
                            print("AUTO VERIFIED:", plate)

                        response = mqtt_link.request(plate, mode)

                        if response is None:
                            print("NO SERVER RESPONSE")
                        elif response.get("cmd") == "OPEN":
                            print("GATE APPROVED:", response.get("reason"))
                        elif response.get("cmd") == "DENY":
                            print("ACCESS DENIED:", response.get("reason"))
                        else:
                            print("AUTO OCR FAILED")

                    except (
                        subprocess.CalledProcessError,
                        subprocess.TimeoutExpired,
                        RuntimeError
                    ) as e:
                        print("OCR ERROR:", e)

                    cap = open_camera()
                    previous = warmup(cap)

                    state = "WAIT_DEPARTURE"
                    empty_start = None

                    print("Waiting for vehicle departure...")

            else:
                stop_start = None

        elif state == "WAIT_DEPARTURE":

            print(f"Background difference: {bg_ratio:.2f}%")

            if bg_ratio < DEPARTURE_THRESHOLD and ratio < STOP_THRESHOLD:

                if empty_start is None:
                    empty_start = now

                elif now - empty_start >= EMPTY_TIME:

                    rearm_until = now + REARM_DELAY
                    print("Vehicle departed.")
                    print("Waiting for next vehicle...")

                    state = "WAITING"
                    motion_start = None
                    stop_start = None
                    empty_start = None

            else:
                empty_start = None

except KeyboardInterrupt:
    print("\nAuto recognition stopped.")

finally:
    mqtt_link.close()
    if cap is not None:
        cap.release()
