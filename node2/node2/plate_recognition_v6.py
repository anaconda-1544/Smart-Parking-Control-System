import cv2
import re
import time
import subprocess
import sys
from pathlib import Path
from collections import Counter

MAX_ATTEMPTS = 3
REQUIRED_MATCHES = 2

SCALES = [0.5, 0.35, 1.0, 0.75]

PATTERN = re.compile(
    r"(?<![0-9])[0-9]{2,3}[가-힣][0-9]{4}(?![0-9])"
)

BASE = Path.home()
CAPTURE_PATH = BASE / "plate_v6.jpg"
ROI_PATH = BASE / "plate_v6_roi.png"


def capture_image():
    subprocess.run(
        [
            "fswebcam",
            "-d", "/dev/video0",
            "-r", "1920x1080",
            "--no-banner",
            "-S", "5",
            str(CAPTURE_PATH)
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=20
    )

    img = cv2.imread(str(CAPTURE_PATH))

    if img is None:
        raise RuntimeError("Cannot read image")

    return img


def recognize_scale(original, scale):

    start = time.perf_counter()

    img = cv2.resize(
        original, None,
        fx=scale, fy=scale,
        interpolation=cv2.INTER_AREA
    )

    gray = cv2.cvtColor(
        img, cv2.COLOR_BGR2GRAY
    )

    gray = cv2.createCLAHE(
        2.0, (8, 8)
    ).apply(gray)

    blackhat = cv2.morphologyEx(
        gray,
        cv2.MORPH_BLACKHAT,
        cv2.getStructuringElement(
            cv2.MORPH_RECT, (25, 15)
        )
    )

    _, binary = cv2.threshold(
        blackhat, 0, 255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )

    merged = cv2.morphologyEx(
        binary,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(
            cv2.MORPH_RECT, (55, 5)
        )
    )

    contours, _ = cv2.findContours(
        merged,
        cv2.RETR_EXTERNAL,
        cv2.CHAIN_APPROX_SIMPLE
    )

    H, W = gray.shape
    found = set()
    count = 0

    print(f"\nScale: {scale:.2f}")

    for cnt in contours:

        x, y, w, h = cv2.boundingRect(cnt)

        if not (
            2.5 <= w / h <= 12
            and w >= 100
            and h >= 15
        ):
            continue

        count += 1

        roi = img[
            max(0, y-15):min(H, y+h+15),
            max(0, x-15):min(W, x+w+15)
        ]

        if not cv2.imwrite(str(ROI_PATH), roi):
            continue

        t = time.perf_counter()

        result = subprocess.check_output(
            [
                "tesseract",
                str(ROI_PATH),
                "stdout",
                "-l", "kor+eng",
                "--psm", "7"
            ],
            text=True,
            encoding="utf-8",
            stderr=subprocess.DEVNULL,
            timeout=10
        )

        result = re.sub(r"\s+", "", result)

        print(f"Candidate {count}: {result}")
        print(
            f"OCR time: "
            f"{time.perf_counter()-t:.3f}s"
        )

        found.update(PATTERN.findall(result))

    print("Total candidates:", count)
    print("Detected plates:", sorted(found))
    print(
        f"Scale time: "
        f"{time.perf_counter()-start:.3f}s"
    )

    return found


def recognize_plate(img):

    for scale in SCALES:

        found = recognize_scale(img, scale)

        if len(found) == 1:
            plate = next(iter(found))

            print("Successful scale:", scale)
            return plate

        if len(found) > 1:
            print("Conflicting plates detected.")
            return None

    return None


def verify_plate():

    start = time.perf_counter()
    votes = Counter()
    verified = None

    for attempt in range(1, MAX_ATTEMPTS+1):

        print(f"\nAttempt {attempt}/{MAX_ATTEMPTS}")

        capture_start = time.perf_counter()

        img = capture_image()

        print(
            f"Capture time: "
            f"{time.perf_counter()-capture_start:.3f}s"
        )

        plate = recognize_plate(img)

        if plate is None:
            print("No valid plate detected.")
            continue

        votes[plate] += 1

        print("Detected:", plate)
        print("Votes:", dict(votes))

        if votes[plate] >= REQUIRED_MATCHES:
            verified = plate
            break

    if verified:
        print("\nVERIFIED:", verified)
    else:
        print("\nVerification failed.")

    print(
        f"Total time: "
        f"{time.perf_counter()-start:.3f}s"
    )

    return verified


def test_saved_images():

    for name in [
        "far2", "far3",
        "skip15", "skip5",
        "near", "very_near"
    ]:

        print(f"\n===== {name} =====")

        path = BASE / "plate_test" / f"{name}.jpg"
        img = cv2.imread(str(path))

        if img is None:
            print("Image not found.")
            continue

        start = time.perf_counter()

        plate = recognize_plate(img)

        print("RESULT:", plate)
        print(
            f"Total processing time: "
            f"{time.perf_counter()-start:.3f}s"
        )


if __name__ == "__main__":

    if "--test" in sys.argv:
        test_saved_images()
        sys.exit(0)

    print("===== Plate Recognition V6 =====")

    while True:

        command = input(
            "\nPress Enter to capture (q to quit): "
        )

        if command.strip().lower() == "q":
            break

        try:
            verify_plate()

        except (
            subprocess.CalledProcessError,
            subprocess.TimeoutExpired,
            RuntimeError
        ) as e:
            print("Error:", e)

        except KeyboardInterrupt:
            break
