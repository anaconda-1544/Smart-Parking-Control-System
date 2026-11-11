"""Node 3: Raspberry Pi parking occupancy and ventilation controller."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from controller import ParkingController, classify
from hardware import RealHardware, SimulatedHardware
from transport import MQTTTransport


def load_config(path: str | Path | None = None) -> dict:
    if path is None:
        base = Path(__file__).resolve().parent
        path = base / "config.json"
        if not path.exists():
            path = base / "config.example.json"
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_config(cfg)
    return cfg


def validate_config(cfg: dict) -> None:
    required = ("node_id", "mqtt_host", "mqtt_port", "mqtt_topic_prefix",
                "publish_interval_seconds", "temperature_fan_on_c",
                "temperature_fan_off_c", "occupancy", "spots",
                "dht22_bcm", "fan_bcm")
    for item in required:
        if item not in cfg:
            raise ValueError(f"Missing config option: {item}")
    if cfg["publish_interval_seconds"] < 2:
        raise ValueError("DHT22 requires publish_interval_seconds >= 2")
    occupancy = cfg["occupancy"]
    if not 2 < occupancy["occupied_below_cm"] < occupancy["free_above_cm"] < occupancy["max_distance_cm"]:
        raise ValueError("Invalid occupancy thresholds")
    if not 1 <= occupancy["confirm_samples"] <= 20:
        raise ValueError("confirm_samples must be between 1 and 20")
    if not cfg["spots"]:
        raise ValueError("Configure at least one parking space")
    pins = [cfg["fan_bcm"], cfg["dht22_bcm"]]
    for spot_id, spot in cfg["spots"].items():
        if not spot_id.strip() or not {"trigger_bcm", "echo_bcm", "led_bcm"} <= spot.keys():
            raise ValueError(f"Invalid pins for {spot_id}")
        pins.extend([spot["trigger_bcm"], spot["echo_bcm"], spot["led_bcm"]])
    if len(pins) != len(set(pins)):
        raise ValueError("Each GPIO BCM pin must be unique")
    if not all(type(pin) is int and 0 <= pin <= 27 for pin in pins):
        raise ValueError("Invalid BCM GPIO pin")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Smart Parking - Node 3")
    parser.add_argument("--config", help="Path to a JSON configuration file")
    parser.add_argument("--simulate", action="store_true",
                        help="Use simulated sensors (MQTT can remain connected)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Simulate without GPIO or MQTT")
    parser.add_argument("--offline", action="store_true",
                        help="Disable MQTT while allowing real GPIO")
    parser.add_argument("--once", action="store_true",
                        help="Read exactly one cycle")
    parser.add_argument("--cycles", type=int, help="Run exactly N cycles")
    parser.add_argument("--interval", type=float, help="Override sampling interval (simulation only)")
    args = parser.parse_args(argv)
    if args.cycles is not None and args.cycles < 1:
        parser.error("--cycles must be >= 1")
    cfg = load_config(args.config)
    simulated = args.simulate or args.dry_run or bool(cfg.get("simulate", False))
    interval = cfg["publish_interval_seconds"] if args.interval is None else args.interval
    if interval < 0 or (not simulated and interval < 2):
        parser.error("--interval must be >= 0 in simulation, >= 2 on hardware")
    transport = None
    hardware = None
    try:
        hardware = SimulatedHardware(cfg) if simulated else RealHardware(cfg)
        controller = ParkingController(cfg)
        if not (args.dry_run or args.offline):
            transport = MQTTTransport(cfg, controller.handle_command)
            transport.start()
        count = 0
        while True:
            telemetry, events = controller.sample(hardware, simulated=simulated)
            print(json.dumps(telemetry, ensure_ascii=False), flush=True)
            if transport:
                transport.publish(telemetry, events)
            count += 1
            if args.once or (args.cycles is not None and count >= args.cycles):
                break
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n[node3] Interrupted", flush=True)
    finally:
        if hardware is not None:
            hardware.close()  # Always switch off fan and LEDs
        if transport is not None:
            transport.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
