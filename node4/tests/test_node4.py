import json
import subprocess
import sys
import unittest
from pathlib import Path

NODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NODE_DIR))

from domain import (OfflineBackend, new_confirmation, new_request, parking_fee,
                    valid_plate, valid_quote, valid_result)
from hardware import ConsoleKiosk, DemoKiosk, lcd_lines
from main import load_config, process_transaction, validate_config


class PlateTests(unittest.TestCase):
    def test_empty_plate_is_invalid(self):
        self.assertFalse(valid_plate("   "))

    def test_full_plate_is_accepted(self):
        self.assertTrue(valid_plate("123가4567"))
        self.assertTrue(valid_plate("1234", kiosk_mode=True))

    def test_long_plate_is_invalid(self):
        self.assertFalse(valid_plate("x" * 21))

    def test_last_four_digits_validation(self):
        self.assertFalse(valid_plate("123가4567", kiosk_mode=True))
        self.assertFalse(valid_plate("123", kiosk_mode=True))
        self.assertFalse(valid_plate("12a4", kiosk_mode=True))
        self.assertFalse(valid_plate("1 24", kiosk_mode=True))


class ProtocolTests(unittest.TestCase):
    def test_unique_request_and_confirmation(self):
        request = new_request("node4", " 1234 ")
        self.assertEqual(request["plate"], "1234")
        confirmation = new_confirmation("node4", "1234", request["request_id"])
        self.assertEqual(confirmation["request_id"], request["request_id"])
        self.assertEqual(confirmation["action"], "confirm")

    def test_validate_quote_and_final_result(self):
        rid = "abc"
        self.assertTrue(valid_quote({"request_id": rid, "status": "pending", "fee": 2000}, rid))
        self.assertFalse(valid_quote({"request_id": "wrong", "status": "pending", "fee": 2000}, rid))
        self.assertFalse(valid_quote({"request_id": rid, "status": "pending", "fee": -2}, rid))
        self.assertFalse(valid_quote({"request_id": rid, "status": "pending", "fee": True}, rid))
        self.assertFalse(valid_quote({"request_id": rid, "status": "pending", "fee": "2000"}, rid))
        self.assertTrue(valid_quote({"request_id": rid, "status": "not_found"}, rid))
        self.assertTrue(valid_result({"request_id": rid, "status": "paid"}, rid))
        self.assertFalse(valid_result({"request_id": rid, "status": "pending"}, rid))
        self.assertFalse(valid_result({"request_id": "wrong", "status": "paid"}, rid))

    def test_fee_boundaries(self):
        self.assertEqual(parking_fee(0, 30, 1000, 10, 500), 0)
        self.assertEqual(parking_fee(10, 30, 1000, 10, 500), 1000)
        self.assertEqual(parking_fee(30, 30, 1000, 10, 500), 1000)
        self.assertEqual(parking_fee(31, 30, 1000, 10, 500), 1500)
        self.assertEqual(parking_fee(95, 30, 1000, 10, 500), 4500)
        with self.assertRaises(ValueError):
            parking_fee(-1, 30, 1000, 10, 500)

    def test_offline_quote_and_payment(self):
        cfg = load_config()
        backend = OfflineBackend(cfg)
        req = new_request("node4", "1234")
        quote = backend.quote(req)
        self.assertEqual(quote["fee"], 4500)
        self.assertEqual(quote["status"], "pending")
        bad = new_confirmation("node4", "1234", "wrong")
        self.assertEqual(backend.confirm(bad)["status"], "failed")
        result = backend.confirm(new_confirmation("node4", "1234", req["request_id"]))
        self.assertEqual(result["status"], "paid")
        self.assertEqual(backend.quote(new_request("node4", "1234"))["status"], "already_paid")
        self.assertEqual(backend.quote(new_request("node4", "9999"))["status"], "not_found")


class FakeKiosk:
    def __init__(self, decision=True):
        self.lines = []
        self.decision = decision
        self.fees = []

    def show(self, first, second=""):
        self.lines.append((first, second))

    def confirm(self, fee):
        self.fees.append(fee)
        return self.decision


class StubBackend:
    def __init__(self, quote=None, result=None):
        self.quote_data = quote
        self.result_data = result
        self.calls = []

    def quote(self, req):
        self.calls.append(("quote", req))
        if self.quote_data is None:
            return None
        return {**self.quote_data, "request_id": req["request_id"]}

    def confirm(self, req):
        self.calls.append(("confirm", req))
        if self.result_data is None:
            return None
        return {**self.result_data, "request_id": req["request_id"]}


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()

    def test_success_requires_server_ack(self):
        ui = FakeKiosk()
        backend = StubBackend(
            quote={"status": "pending", "fee": 1500},
            result={"status": "paid"})
        self.assertEqual(process_transaction(ui, backend, self.cfg, "1234"), "paid")
        self.assertEqual(ui.fees, [1500])
        self.assertEqual([call[0] for call in backend.calls], ["quote", "confirm"])
        self.assertEqual(ui.lines[-1][0], "PAYMENT DONE")

    def test_publish_alone_does_not_mean_paid(self):
        ui = FakeKiosk()
        backend = StubBackend(quote={"status": "pending", "fee": 1500},
                              result=None)
        self.assertEqual(process_transaction(ui, backend, self.cfg, "1234"), "timeout")
        self.assertEqual(ui.lines[-1][0], "NOT CONFIRMED")

    def test_cancel_does_not_confirm(self):
        ui = FakeKiosk(decision=False)
        backend = StubBackend(quote={"status": "pending", "fee": 1500},
                              result={"status": "paid"})
        self.assertEqual(process_transaction(ui, backend, self.cfg, "1234"), "cancelled")
        self.assertEqual(len(backend.calls), 1)

    def test_missing_vehicle(self):
        ui = FakeKiosk()
        backend = StubBackend(quote={"status": "not_found"})
        self.assertEqual(process_transaction(ui, backend, self.cfg, "9999"), "not_found")
        self.assertEqual(ui.lines[-1][0], "CAR NOT FOUND")

    def test_lookup_timeout(self):
        ui = FakeKiosk()
        backend = StubBackend()
        self.assertEqual(process_transaction(ui, backend, self.cfg, "1234"), "timeout")

    def test_invalid_reply_rejected(self):
        ui = FakeKiosk()
        backend = StubBackend(quote={"status": "pending", "fee": -10})
        self.assertEqual(process_transaction(ui, backend, self.cfg, "1234"), "invalid")

    def test_offline_end_to_end(self):
        ui = FakeKiosk()
        self.assertEqual(process_transaction(
            ui, OfflineBackend(self.cfg), self.cfg, "1234"), "paid")


class KioskTests(unittest.TestCase):
    def test_lcd_ascii_and_padding(self):
        line1, line2 = lcd_lines(["안녕", "PAYMENT DONE"], 16)
        self.assertEqual(len(line1), 16)
        self.assertEqual(line2, "PAYMENT DONE    ")

    def test_demo_kiosk_is_noninteractive(self):
        ui = DemoKiosk(load_config(), plate="1234", confirm=True)
        self.assertEqual(ui.get_plate(), "1234")
        self.assertIsNone(ui.get_plate())
        self.assertTrue(ui.confirm(4500))

    def test_config_validation(self):
        cfg = load_config()
        validate_config(cfg)
        cfg["keypad"]["cols_bcm"][0] = cfg["keypad"]["rows_bcm"][0]
        with self.assertRaises(ValueError):
            validate_config(cfg)

    def test_demo_cli_without_mqtt(self):
        completed = subprocess.run(
            [sys.executable, str(NODE_DIR / "main.py"), "--demo"],
            text=True, encoding="utf-8", capture_output=True, timeout=8, check=True)
        lines = completed.stdout.splitlines()
        self.assertTrue(any("PAYMENT DONE" in line for line in lines))
        self.assertEqual(json.loads(lines[-1])["result"], "paid")


if __name__ == "__main__":
    unittest.main()
