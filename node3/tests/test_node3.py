import json
import subprocess
import sys
import unittest
from pathlib import Path

NODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NODE_DIR))

from controller import (classify, OccupancyDetector, FanController,
                        ParkingController, parse_fan_command)
from hardware import SimulatedHardware
from main import load_config, validate_config


class OccupancyTests(unittest.TestCase):
    def test_legacy_classify(self):
        self.assertTrue(classify(17, 18))
        self.assertFalse(classify(18, 18))
        self.assertFalse(classify(20, 18))

    def test_first_valid_sample(self):
        detector = OccupancyDetector(18, 24)
        self.assertIs(detector.update(12)["occupied"], True)

    def test_hysteresis_and_confirmation(self):
        detector = OccupancyDetector(18, 24, confirm_samples=2)
        detector.update(12)
        self.assertIs(detector.update(21)["occupied"], True)
        self.assertIs(detector.update(35)["occupied"], True)
        self.assertIs(detector.update(30)["occupied"], False)
        self.assertIs(detector.update(20)["occupied"], False)
        self.assertIs(detector.update(10)["occupied"], False)
        self.assertIs(detector.update(9)["occupied"], True)

    def test_invalid_reading_is_unknown_not_free(self):
        detector = OccupancyDetector(18, 24)
        self.assertEqual(detector.update(None)["state"], "unknown")
        self.assertEqual(detector.update(200)["state"], "unknown")
        self.assertEqual(detector.update(0)["state"], "unknown")
        detector.update(15)
        self.assertEqual(detector.update(float("nan"))["state"], "unknown")
        self.assertEqual(detector.update(15)["state"], "occupied")


class FanTests(unittest.TestCase):
    def test_temperature_hysteresis(self):
        controller = FanController(30, 28)
        self.assertFalse(controller.update(26))
        self.assertTrue(controller.update(31))
        self.assertTrue(controller.update(29))
        self.assertFalse(controller.update(27))

    def test_sensor_failure_turns_off_in_auto(self):
        fan = FanController(30, 28)
        fan.update(32)
        self.assertFalse(fan.update(None))

    def test_remote_override_and_auto(self):
        fan = FanController(30, 28)
        fan.set_mode("on")
        self.assertTrue(fan.update(None))
        fan.set_mode("off")
        self.assertFalse(fan.update(35))
        fan.set_mode("auto")
        self.assertTrue(fan.update(35))

    def test_strict_command_validation(self):
        self.assertEqual(parse_fan_command({"fan": True}), "on")
        self.assertEqual(parse_fan_command({"fan": False}), "off")
        self.assertEqual(parse_fan_command({"fan": "auto"}), "auto")
        self.assertEqual(parse_fan_command({"fan_mode": "off"}), "off")
        for bad in [None, [], 5, {"fan": "yes"}, {"fan_mode": "ON"},
                    {"fan": 1}, {"fan": "false"}, {}]:
            self.assertIsNone(parse_fan_command(bad))


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config()
        self.hardware = SimulatedHardware(self.config)
        self.controller = ParkingController(self.config)

    def test_three_space_payload_and_leds(self):
        payload, events = self.controller.sample(self.hardware, simulated=True)
        self.assertEqual(set(payload["spots"]), {"A1", "A2", "A3"})
        self.assertEqual(payload["available_spots"], 2)
        self.assertEqual(payload["occupied_spots"], 1)
        self.assertEqual(payload["unknown_spots"], 0)
        self.assertEqual(self.hardware.leds, {"A1": False, "A2": True, "A3": False})
        self.assertEqual(len(events), 3)
        self.assertTrue(payload["simulated"])

    def test_fan_and_remote_control(self):
        self.assertTrue(self.controller.handle_command({"fan": True}))
        payload, _ = self.controller.sample(self.hardware, simulated=True)
        self.assertTrue(payload["fan_on"])
        self.assertTrue(self.hardware.fan_on)
        self.assertTrue(self.controller.handle_command({"fan_mode": "auto"}))
        payload, _ = self.controller.sample(self.hardware, simulated=True)
        self.assertFalse(payload["fan_on"])
        self.assertFalse(self.controller.handle_command({"fan": "TRUE"}))
        self.assertEqual(payload["fan_mode"], "auto")

    def test_occupancy_event_on_change(self):
        all_events = []
        for _ in range(6):
            _, events = self.controller.sample(self.hardware, simulated=True)
            all_events.extend(events)
        self.assertTrue(any(e["spot_id"] == "A1" and e["occupied"] is True
                            for e in all_events))
        self.assertTrue(any(e["spot_id"] == "A2" and e["occupied"] is False
                            for e in all_events))

    def test_hardware_close_turns_outputs_off(self):
        self.controller.sample(self.hardware, simulated=True)
        self.hardware.close()
        self.assertFalse(self.hardware.fan_on)
        self.assertTrue(all(not on for on in self.hardware.leds.values()))

    def test_temperature_sensor_error_is_safe(self):
        class BrokenDHT(SimulatedHardware):
            def read_environment(self):
                raise RuntimeError("missing sensor")
        hw = BrokenDHT(self.config)
        payload, _ = self.controller.sample(hw)
        self.assertIsNone(payload["temperature_c"])
        self.assertFalse(payload["fan_on"])


class ConfigurationTests(unittest.TestCase):
    def test_valid_config(self):
        validate_config(load_config())

    def test_duplicate_gpio_rejected(self):
        config = load_config()
        config["spots"]["A2"]["echo_bcm"] = 24
        with self.assertRaises(ValueError):
            validate_config(config)

    def test_dht_interval_validated(self):
        config = load_config()
        config["publish_interval_seconds"] = 1
        with self.assertRaises(ValueError):
            validate_config(config)


class CLITests(unittest.TestCase):
    def test_dry_run_eight_cycles(self):
        result = subprocess.run(
            [sys.executable, str(NODE_DIR / "main.py"), "--dry-run", "--cycles", "8", "--interval", "0"],
            capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
        messages = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(messages), 8)
        self.assertTrue(any(m["fan_on"] for m in messages))
        self.assertTrue(any(m["spots"]["A1"]["occupied"] for m in messages))
        self.assertTrue(all(len(m["spots"]) == 3 for m in messages))


if __name__ == "__main__":
    unittest.main()
