from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import main
from pioneer600 import BUZZER_BIT, DOWN, PCF, UP, Panel


class FakeBus:
    key = 0

    def __init__(self):
        self.writes = []

    def read_byte(self, address):
        if address != PCF:
            raise AssertionError(address)
        return 0xff ^ self.key

    def write_byte(self, address, value):
        self.writes.append((address, value))


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.now = 1
        self.address = "No IPv4"
        self.bus, self.frames = FakeBus(), []
        self.panel = Panel(self.bus, self.frames.append, [90.1, 91.1], 90.1,
                           clock=lambda: self.now, address=lambda: self.address,
                           rf_enabled=True)
        self.panel.tick()

    def advance(self, seconds):
        self.now += seconds
        self.panel.tick()

    def key(self, mask):
        self.bus.key = mask
        self.advance(.025)
        self.advance(.05)

    def test_ip_updates_and_joystick_cycles_once_per_press(self):
        self.assertEqual(self.frames[-1], ("NODE 5", "No IPv4", "90.1 MHz", "WAITING"))
        self.address = "192.0.2.5"
        self.advance(5)
        self.key(UP)
        self.advance(1)
        self.assertEqual(self.frames[-1], ("NODE 5", "192.0.2.5", "91.1 MHz", "WAITING"))
        self.key(0)
        self.key(DOWN)
        self.assertEqual(self.panel.frequency, 90.1)

    def test_two_chirps_and_no_retune_during_tx(self):
        self.assertEqual(self.panel.guide("A1", tx=True), 90.1)
        self.advance(.025)
        self.assertEqual(self.frames[-1][-1], "TX A1")
        self.key(UP)
        self.advance(.05)
        self.advance(.12)
        self.advance(.12)
        self.panel.done(True)
        self.advance(.05)
        self.assertEqual(self.bus.writes, [(PCF, 0xff), (PCF, 0xff ^ BUZZER_BIT),
                                          (PCF, 0xff), (PCF, 0xff ^ BUZZER_BIT),
                                          (PCF, 0xff)])
        self.assertEqual(self.panel.frequency, 90.1)
        self.assertEqual(self.frames[-1][-1], "LAST A1")

    def test_wav_mode_only_labels_preset_and_does_not_beep(self):
        self.panel.rf_enabled = False
        self.panel.guide("B2")
        self.advance(.025)
        self.assertEqual(self.frames[-1][-2:], ("SET 90.1 MHz", "GUIDE B2"))
        self.assertEqual(self.bus.writes, [(PCF, 0xff)])


class AppTests(unittest.TestCase):
    def test_fm_requires_pioneer600_bench_confirmation(self):
        with self.assertRaises(SystemExit) as error:
            main.main(["--once", "3456", "A1", "--pioneer600", "--fm",
                       "--frequency", "90.1", "--fm-bin", __file__])
        self.assertEqual(error.exception.code, 2)

    def test_panel_receives_valid_fixture_without_transmitting(self):
        with patch("pioneer600.open_panel") as factory, patch.object(main, "transmit") as tx:
            panel = factory.return_value.__enter__.return_value
            self.assertEqual(main.main(["--once", "3456", "A1", "--pioneer600"]), 0)
            panel.guide.assert_called_once_with("A1", tx=False)
            panel.done.assert_called_once_with(True)
            tx.assert_not_called()

    def test_selected_frequency_is_used_for_next_clip(self):
        with patch("pioneer600.open_panel") as factory, patch.object(main, "transmit") as tx, \
             patch.object(main, "check_bench_gpio4") as guard, \
             patch.object(main, "synthesize", return_value=b"wav"):
            panel = factory.return_value.__enter__.return_value
            panel.guide.return_value = 91.1
            binary = str(Path(__file__).resolve())
            self.assertEqual(main.main(["--once", "3456", "A1", "--pioneer600", "--fm",
                                       "--frequency", "90.1", "--preset", "91.1",
                                       "--fm-bin", binary, "--confirm-bench-gpio4"]), 0)
            self.assertEqual(guard.call_count, 2)
            tx.assert_called_once_with(b"wav", Path(binary), 91.1)

    def test_kernel_onewire_conflict_is_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            main.check_bench_gpio4(root)
            (root / "w1_bus_master1").mkdir()
            with self.assertRaises(main.TransmitterError):
                main.check_bench_gpio4(root)
