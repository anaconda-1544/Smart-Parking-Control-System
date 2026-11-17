"""Node 4 console/demo or Raspberry Pi I2C LCD + 4x4 numeric keypad adapters."""
from __future__ import annotations

import time


KEYS = (
    ("1", "2", "3", "A"),
    ("4", "5", "6", "B"),
    ("7", "8", "9", "C"),
    ("*", "0", "#", "D"),
)


def lcd_lines(lines: tuple[str, str] | list[str], width: int = 16) -> tuple[str, str]:
    if len(lines) != 2:
        raise ValueError("LCD UI requires two lines")
    return tuple(str(line).encode("ascii", "replace").decode("ascii")[:width].ljust(width)
                 for line in lines)


class ConsoleKiosk:
    """Text fallback on Windows/SSH. Input accepts full plate or last 4 digits."""
    def __init__(self, config: dict):
        self.cfg = config

    def show(self, line1: str, line2: str = "") -> None:
        print(f"[LCD] {line1} | {line2}", flush=True)

    def get_plate(self) -> str | None:
        value = input("차량번호 또는 마지막 숫자 4자리 (q: 종료): ").strip()
        return None if value.lower() == "q" else value

    def confirm(self, fee: int) -> bool:
        return input(f"{fee:,}원 정산 시뮬레이션을 확인할까요? (y/N): ").strip().lower() == "y"

    def show_quote(self, quote):
        print(f"Vehicle: {quote.get('car_num', '')} / Entry: {quote.get('entry_time', '')} / "
              f"Duration: {quote.get('duration_min', '')} min", flush=True)

    def select_vehicle(self, candidates):
        for i, car in enumerate(candidates, 1):
            print(f"{i}: {car}")
        value = input("차량 선택 번호 (Enter: 취소): ").strip()
        if value.isdigit() and 1 <= int(value) <= len(candidates):
            return candidates[int(value) - 1]
        return None

    def pause(self):
        pass

    def close(self):
        pass


class DemoKiosk(ConsoleKiosk):
    def __init__(self, config: dict, plate: str, confirm: bool):
        super().__init__(config)
        self._input = [plate]
        self._confirm = confirm

    def get_plate(self) -> str | None:
        return self._input.pop(0) if self._input else None

    def confirm(self, fee: int) -> bool:
        return self._confirm


class MatrixKeypad:
    """4x4 keypad scan: rows HIGH when idle, one LOW while sampling columns.

    Hardware wiring MUST have a series resistor (>=330 ohm) in each row to
    limit cross-current if multiple keys connect two simultaneously-driven rows.
    """

    def __init__(self, rows: list[int], cols: list[int], debounce_ms: int = 50,
                 poll_ms: int = 15):
        from gpiozero import DigitalInputDevice, OutputDevice

        self.rows, self.cols = [], []
        try:
            for pin in rows:
                self.rows.append(OutputDevice(pin, active_high=True, initial_value=True))
            for pin in cols:
                self.cols.append(DigitalInputDevice(pin, pull_up=True))
        except Exception:
            self.close()
            raise
        self.debounce_s = debounce_ms / 1000
        self.poll_s = poll_ms / 1000

    def scan_once(self) -> str | None:
        pressed = []
        for row_index, row in enumerate(self.rows):
            row.off()
            try:
                time.sleep(0.001)
                for col_index, col in enumerate(self.cols):
                    if col.is_active:  # pull_up=True: active means physical LOW
                        pressed.append(KEYS[row_index][col_index])
            finally:
                row.on()
        return pressed[0] if len(pressed) == 1 else None

    def wait_key(self) -> str:
        """Debounced press event; do not repeat the same held key."""
        while True:
            key = self.scan_once()
            if key is not None:
                time.sleep(self.debounce_s)
                if self.scan_once() == key:
                    while self.scan_once() is not None:
                        time.sleep(self.poll_s)
                    return key
            time.sleep(self.poll_s)

    def close(self) -> None:
        for row in self.rows:
            row.off()
            row.close()
        for col in self.cols:
            col.close()


class RaspberryPiKiosk:
    """HD44780 16x2 character LCD via PCF8574 I2C + GPIO matrix keypad.

    Standard HD44780 ROM often does not render Korean; show ASCII on hardware.
    """

    def __init__(self, config: dict):
        self.cfg = config
        self.keypad = None
        self.lcd = None
        from RPLCD.i2c import CharLCD
        display = config["lcd"]
        try:
            self.lcd = CharLCD(
                i2c_expander=display["expander"],
                address=int(display["address"], 0),
                port=display["port"],
                cols=display["cols"], rows=display["rows"],
                charmap="A00", auto_linebreaks=False)
            kp = config["keypad"]
            self.keypad = MatrixKeypad(kp["rows_bcm"], kp["cols_bcm"])
            self.show("SMART PARKING", "NODE 4 READY")
        except Exception:
            self.close()
            raise

    def show(self, line1: str, line2: str = "") -> None:
        line1, line2 = lcd_lines([line1, line2], self.cfg["lcd"]["cols"])
        self.lcd.clear()
        self.lcd.cursor_pos = (0, 0)
        self.lcd.write_string(line1)
        self.lcd.cursor_pos = (1, 0)
        self.lcd.write_string(line2)

    def get_plate(self) -> str | None:
        chars: list[str] = []
        while True:
            self.show("LAST 4 DIGITS", "".join(chars) or "# OK * DEL")
            key = self.keypad.wait_key()
            if key.isdigit() and len(chars) < 4:
                chars.append(key)
            elif key == "*" and chars:
                chars.pop()
            elif key == "#" and len(chars) == 4:
                return "".join(chars)
            elif key == "D":
                return None

    def confirm(self, fee: int) -> bool:
        self.show(f"FEE {fee:,} WON", "A OK  B CANCEL")
        while True:
            key = self.keypad.wait_key()
            if key in ("A", "#"):
                return True
            if key in ("B", "D", "*"):
                return False

    def show_quote(self, quote):
        self.show("ENTRY / MINUTES", f"{quote.get('entry_time', '-')} / {quote.get('duration_min', 0)}")
        self.pause()

    def select_vehicle(self, candidates):
        # Character LCD cannot distinguish Hangul plates reliably; use browser selection.
        self.show("MULTIPLE CARS", "USE WEB SCREEN")
        self.pause()
        return None

    def pause(self):
        time.sleep(self.cfg["display_hold_seconds"])

    def close(self):
        if self.keypad is not None:
            self.keypad.close()
            self.keypad = None
        if self.lcd is not None:
            self.lcd.clear()
            self.lcd.close(clear=True)
            self.lcd = None
