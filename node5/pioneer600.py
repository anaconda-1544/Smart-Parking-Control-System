"""Optional Waveshare Pioneer600 front panel for Node 5."""
from contextlib import suppress
import ipaddress
import logging
import subprocess
import threading
import time

LOG = logging.getLogger("node5")
PCF = 0x20
BUZZER_BIT = 0x80          # PCF8574 P7; active low.
UP, DOWN = 0x02, 0x04     # P1/P2; active low.


def ipv4_address():
    """Show a local IPv4, without network traffic or DNS."""
    try:
        out = subprocess.check_output(["hostname", "-I"], text=True, timeout=1)
        for word in out.split():
            addr = ipaddress.ip_address(word)
            if addr.version == 4 and not addr.is_loopback and not addr.is_link_local:
                return str(addr)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return "No IPv4"


class Panel:
    def __init__(self, bus, draw, presets, initial, clock=time.monotonic,
                 address=ipv4_address, rf_enabled=False):
        self.bus, self.draw, self.clock, self.address = bus, draw, clock, address
        self.presets = tuple(dict.fromkeys(presets))
        self.frequency = initial
        self.rf_enabled = rf_enabled
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.state = "WAITING"
        self.slot = ""
        self.tx_since = None
        self.held = 0
        self.candidate = 0
        self.candidate_since = 0
        self.ip = "No IPv4"
        self.ip_refresh = 0
        self.frame = None
        self.buzzer = None
        self.thread = None

    def guide(self, slot, tx=False):
        with self.lock:
            self.slot = slot
            self.state = "TX" if tx else "GUIDE"
            self.tx_since = self.clock() if tx else None
            return self.frequency

    def done(self, success):
        with self.lock:
            self.state = "LAST" if success else "ERROR"
            self.tx_since = None

    def tick(self):
        now = self.clock()
        if now >= self.ip_refresh:
            self.ip = self.address()
            self.ip_refresh = now + 5
        if self.buzzer is None:
            self.bus.write_byte(PCF, 0xff)
            self.buzzer = False
        key = (~self.bus.read_byte(PCF)) & 0x0f
        if key != self.candidate:
            self.candidate, self.candidate_since = key, now
        with self.lock:
            if now - self.candidate_since >= 0.04 and self.held != key:
                # Ignore chords, holds and presses during TX. No retuning mid-clip.
                if self.held == 0 and key in (UP, DOWN) and self.tx_since is None and self.presets:
                    i = self.presets.index(self.frequency)
                    self.frequency = self.presets[(i + (1 if key == UP else -1)) % len(self.presets)]
                self.held = key
            elapsed = None if self.tx_since is None else now - self.tx_since
            # Two short chirps during the transmit process, not a continuous tone.
            beep = elapsed is not None and (0 <= elapsed < 0.12 or 0.24 <= elapsed < 0.36)
            frequency = "FM off" if self.frequency is None else f"{self.frequency:.1f} MHz"
            if self.frequency is not None and not self.rf_enabled:
                frequency = f"SET {frequency}"
            frame = ("NODE 5", self.ip, frequency, f"{self.state} {self.slot}".strip())
        if self.buzzer != beep:
            # Keep input bits high; writing back the read value would latch a held key low.
            self.bus.write_byte(PCF, 0xff ^ (BUZZER_BIT if beep else 0))
            self.buzzer = beep
        if frame != self.frame:
            self.draw(frame)
            self.frame = frame

    def __enter__(self):
        self.tick()  # Fail visibly on startup if SPI/I²C access is missing.
        self.thread = threading.Thread(target=self._run, name="pioneer600", daemon=True)
        self.thread.start()
        return self

    def _run(self):
        try:
            while not self.stopped.wait(0.025):
                self.tick()
        except (OSError, RuntimeError) as exc:
            LOG.error("Pioneer600 표시판 오류: %s", exc)
        finally:
            with suppress(OSError):
                self.bus.write_byte(PCF, 0xff)

    def __exit__(self, *_):
        self.stopped.set()
        if self.thread:
            self.thread.join()
        self.bus.close()


def open_panel(presets, initial, rf_enabled=False):
    from luma.core.interface.serial import spi
    from luma.core.render import canvas
    from luma.oled.device import ssd1306
    from smbus2 import SMBus

    display = ssd1306(spi(port=0, device=0, gpio_DC=16, gpio_RST=19,
                          bus_speed_hz=4_000_000), width=128, height=64)

    def draw(lines):
        with canvas(display) as image:
            for y, line in enumerate(lines):
                image.text((2, 2 + 15 * y), line, fill="white")

    return Panel(SMBus(1), draw, presets, initial, rf_enabled=rf_enabled)
