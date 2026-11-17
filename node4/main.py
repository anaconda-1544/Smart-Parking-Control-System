"""Smart Parking Node 4: Raspberry Pi prepaid parking kiosk."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from domain import (OfflineBackend, new_confirmation, new_request,
                    valid_plate, valid_quote, valid_result)
from hardware import ConsoleKiosk, DemoKiosk, RaspberryPiKiosk
from transport import MQTTBackend


def load_config(path: str | Path | None = None) -> dict:
    if path is None:
        folder = Path(__file__).resolve().parent
        path = folder / "config.json"
        if not path.exists():
            path = folder / "config.example.json"
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_config(config)
    return config


def validate_config(config: dict) -> None:
    if not config["node_id"] or not config["mqtt_host"]:
        raise ValueError("node_id and mqtt_host are required")
    for field in ("mqtt_port", "request_timeout_seconds", "connection_timeout_seconds"):
        if config[field] <= 0:
            raise ValueError(f"{field} must be positive")
    lcd = config["lcd"]
    if lcd["cols"] < 16 or lcd["rows"] != 2:
        raise ValueError("LCD must be at least 16x2")
    pins = config["keypad"]["rows_bcm"] + config["keypad"]["cols_bcm"]
    if len(pins) != 8 or len(set(pins)) != 8:
        raise ValueError("4x4 keypad needs eight different BCM pins")
    if not all(type(pin) is int and 0 <= pin <= 27 and pin not in (2, 3) for pin in pins):
        raise ValueError("Keypad BCM pin configuration is invalid")


def process_transaction(kiosk, backend, config: dict, plate: str) -> str:
    kiosk.show("LOOKING UP CAR", plate[-16:])
    request = new_request(config["node_id"], plate)
    response = backend.quote(request)
    if response is None:
        kiosk.show("SERVER TIMEOUT", "TRY AGAIN")
        return "timeout"
    if not valid_quote(response, request["request_id"]):
        kiosk.show("INVALID REPLY", "CONTACT STAFF")
        return "invalid"
    state = response["status"]
    if state == "ambiguous":
        chooser = getattr(kiosk, "select_vehicle", None)
        selected = chooser(response.get("candidates", [])) if chooser else None
        if selected in response.get("candidates", []) and selected != plate:
            return process_transaction(kiosk, backend, config, selected)
        kiosk.show("MULTIPLE CARS", "USE WEB SCREEN")
        return "ambiguous"
    if state == "not_found":
        kiosk.show("CAR NOT FOUND", "TRY AGAIN")
        return "not_found"
    if state == "already_paid":
        kiosk.show("ALREADY PAID", "THANK YOU")
        return "already_paid"
    if state == "error":
        kiosk.show("SERVER ERROR", "TRY AGAIN")
        return "error"

    fee = response["fee"]
    if hasattr(kiosk, "show_quote"):
        kiosk.show_quote(response)
    if not kiosk.confirm(fee):
        if hasattr(backend, "cancel_request"):
            backend.cancel_request(request["request_id"])
        kiosk.show("CANCELLED", "NOT PAID")
        return "cancelled"
    kiosk.show("PROCESSING", "PLEASE WAIT")
    result = backend.confirm(
        new_confirmation(config["node_id"], plate, request["request_id"]))
    # A sent confirmation request is NOT a payment acknowledgment.
    if result is None:
        kiosk.show("NOT CONFIRMED", "CONTACT STAFF")
        return "timeout"
    if not valid_result(result, request["request_id"]):
        kiosk.show("INVALID RESULT", "CONTACT STAFF")
        return "invalid"
    if result["status"] == "paid":
        kiosk.show("PAYMENT DONE", "THANK YOU")
        return "paid"
    kiosk.show("PAYMENT FAILED", "CONTACT STAFF")
    return "failed"


def main(argv: list[str] | None = None) -> int:
    import sys
    if hasattr(sys.stdout, "reconfigure") and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Smart Parking - Node 4")
    parser.add_argument("--config", help="JSON configuration path")
    parser.add_argument("--web", action="store_true", help="Browser kiosk (no keypad required)")
    parser.add_argument("--host", default="127.0.0.1", help="Web bind address")
    parser.add_argument("--port", type=int, default=8084, help="Web port")
    parser.add_argument("--simulate", action="store_true",
                        help="Use console input/LCD simulation; connect to MQTT if online")
    parser.add_argument("--dry-run", action="store_true",
                        help="Console simulation with local fee backend (no MQTT)")
    parser.add_argument("--offline", action="store_true",
                        help="Local demo backend even with real keypad/LCD")
    parser.add_argument("--demo", action="store_true",
                        help="Non-interactive demonstration of car 1234 (implies dry-run)")
    parser.add_argument("--once", action="store_true",
                        help="Handle at most one valid vehicle lookup")
    args = parser.parse_args(argv)
    config = load_config(args.config)
    if args.demo:
        args.dry_run = True
        args.once = True
    simulation = args.simulate or args.dry_run or config.get("simulate", False)
    offline = args.offline or args.dry_run
    kiosk = None
    backend = None
    try:
        if args.web:
            from web_app import create_app
            backend = OfflineBackend(config) if offline else MQTTBackend(config)
            if isinstance(backend, MQTTBackend):
                backend.start()
            create_app(config, backend, offline=offline).run(
                host=args.host, port=args.port, debug=False, use_reloader=False)
            return 0
        if args.demo:
            kiosk = DemoKiosk(config, plate="1234", confirm=True)
        elif simulation:
            kiosk = ConsoleKiosk(config)
        else:
            kiosk = RaspberryPiKiosk(config)

        backend = OfflineBackend(config) if offline else MQTTBackend(config)
        if isinstance(backend, MQTTBackend):
            backend.start()

        attempts = 0
        while True:
            kiosk.show("SMART PARKING", "ENTER PLATE")
            try:
                plate = kiosk.get_plate()
            except EOFError:
                break
            if plate is None:
                break
            if not valid_plate(plate, kiosk_mode=not simulation):
                kiosk.show("INVALID PLATE", "TRY AGAIN")
                print("[node4] Invalid plate", flush=True)
                if args.demo:
                    break
                continue
            attempts += 1
            state = process_transaction(kiosk, backend, config, plate.strip())
            print(json.dumps(
                {"node": config["node_id"], "plate": plate.strip(), "result": state,
                 "simulated": offline}, ensure_ascii=False), flush=True)
            kiosk.pause()
            if args.once and attempts >= 1:
                break
    except KeyboardInterrupt:
        print("[node4] Stopped", flush=True)
    finally:
        try:
            if backend is not None and isinstance(backend, MQTTBackend):
                backend.stop()
        finally:
            if kiosk is not None:
                kiosk.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
