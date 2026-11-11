"""Pure Node 3 parking control logic; no Raspberry Pi or MQTT dependencies."""
from __future__ import annotations

import math
import threading
import time


def classify(distance_cm: float, threshold_cm: float) -> bool:
    """Legacy helper: True when the object is nearer than the threshold."""
    return distance_cm < threshold_cm


class OccupancyDetector:
    """Hysteresis and consecutive samples prevent sensor-induced status flicker."""

    def __init__(self, occupied_below_cm: float, free_above_cm: float, confirm_samples: int = 2):
        if not 0 < occupied_below_cm < free_above_cm:
            raise ValueError("occupied_below_cm must be below free_above_cm")
        if confirm_samples < 1:
            raise ValueError("confirm_samples must be >= 1")
        self.occupied_below_cm = occupied_below_cm
        self.free_above_cm = free_above_cm
        self.confirm_samples = confirm_samples
        self.occupied = None
        self._candidate = None
        self._candidate_count = 0

    def update(self, distance_cm: float | None, max_distance_cm: float = 200.0) -> dict:
        if (distance_cm is None or not isinstance(distance_cm, (int, float))
                or not math.isfinite(distance_cm)
                or distance_cm < 2 or distance_cm >= max_distance_cm):
            self._candidate = None
            self._candidate_count = 0
            return {"occupied": None, "state": "unknown",
                    "distance_cm": None, "sensor_ok": False}

        distance_cm = round(float(distance_cm), 1)
        if distance_cm < self.occupied_below_cm:
            target = True
        elif distance_cm >= self.free_above_cm:
            target = False
        else:
            target = self.occupied  # Hysteresis dead-band

        if self.occupied is None and target is not None:
            self.occupied = target  # Immediate first valid reading
        elif target != self.occupied and target is not None:
            if target == self._candidate:
                self._candidate_count += 1
            else:
                self._candidate = target
                self._candidate_count = 1
            if self._candidate_count >= self.confirm_samples:
                self.occupied = target
                self._candidate = None
                self._candidate_count = 0
        else:
            self._candidate = None
            self._candidate_count = 0

        state = "unknown" if self.occupied is None else ("occupied" if self.occupied else "free")
        return {"occupied": self.occupied, "state": state,
                "distance_cm": distance_cm, "sensor_ok": True}


def parse_fan_command(payload: object) -> str | None:
    """Support {"fan": true/false/"auto"} and {"fan_mode": "on/off/auto"}."""
    if not isinstance(payload, dict):
        return None
    if "fan_mode" in payload:
        value = payload["fan_mode"]
        return value if type(value) is str and value in ("on", "off", "auto") else None
    value = payload.get("fan")
    if type(value) is bool:
        return "on" if value else "off"
    if value == "auto":
        return "auto"
    return None


class FanController:
    def __init__(self, on_c: float, off_c: float):
        if off_c >= on_c:
            raise ValueError("temperature_fan_off_c must be less than temperature_fan_on_c")
        self.on_c = on_c
        self.off_c = off_c
        self.mode = "auto"
        self.active = False

    def set_mode(self, mode: str):
        if mode not in ("on", "off", "auto"):
            raise ValueError("invalid fan mode")
        if self.mode != "auto" and mode == "auto":
            self.active = False  # Do not carry a manual ON into the auto dead-band
        self.mode = mode

    def update(self, temperature_c: float | None) -> bool:
        if self.mode == "on":
            self.active = True
        elif self.mode == "off":
            self.active = False
        elif temperature_c is None or not math.isfinite(temperature_c):
            self.active = False  # Safe default when the temperature sensor fails
        elif temperature_c >= self.on_c:
            self.active = True
        elif temperature_c <= self.off_c:
            self.active = False
        return self.active


class ParkingController:
    def __init__(self, config: dict):
        self.config = config
        occupancy = config["occupancy"]
        self.detectors = {
            spot_id: OccupancyDetector(
                occupancy["occupied_below_cm"],
                occupancy["free_above_cm"],
                occupancy["confirm_samples"])
            for spot_id in config["spots"]
        }
        self.fan = FanController(
            config["temperature_fan_on_c"], config["temperature_fan_off_c"])
        self._lock = threading.Lock()
        self._last_states = {spot_id: None for spot_id in config["spots"]}

    def handle_command(self, payload: object) -> bool:
        mode = parse_fan_command(payload)
        if mode is None:
            return False
        with self._lock:
            self.fan.set_mode(mode)
        return True

    def sample(self, hardware, simulated: bool = False) -> tuple[dict, list[dict]]:
        spots = {}
        events = []
        timestamp = int(time.time())
        for spot_id in self.config["spots"]:
            try:
                distance = hardware.read_distance_cm(spot_id)
            except (RuntimeError, OSError, ValueError) as exc:
                print(f"[sensor] {spot_id}: {exc}", flush=True)
                distance = None
            result = self.detectors[spot_id].update(
                distance, self.config["occupancy"]["max_distance_cm"])
            spots[spot_id] = result
            hardware.set_spot_led(spot_id, result["occupied"] is True)
            old = self._last_states[spot_id]
            if old != result["occupied"]:
                events.append({"node": self.config["node_id"], "timestamp": timestamp,
                               "spot_id": spot_id, "occupied": result["occupied"],
                               "state": result["state"]})
            self._last_states[spot_id] = result["occupied"]

        try:
            temperature, humidity = hardware.read_environment()
            if (temperature is None or humidity is None
                    or not math.isfinite(temperature) or not math.isfinite(humidity)
                    or not (-40 <= temperature <= 80) or not (0 <= humidity <= 100)):
                temperature, humidity = None, None
        except (RuntimeError, OSError, ValueError) as exc:
            print(f"[sensor] DHT22: {exc}", flush=True)
            temperature, humidity = None, None

        with self._lock:
            fan_on = self.fan.update(temperature)
            fan_mode = self.fan.mode
        hardware.set_fan(fan_on)
        payload = {
            "node": self.config["node_id"],
            "timestamp": timestamp,
            "spots": spots,
            "available_spots": sum(s["occupied"] is False for s in spots.values()),
            "occupied_spots": sum(s["occupied"] is True for s in spots.values()),
            "unknown_spots": sum(s["occupied"] is None for s in spots.values()),
            "temperature_c": round(temperature, 1) if temperature is not None else None,
            "humidity_percent": round(humidity, 1) if humidity is not None else None,
            "fan_on": fan_on,
            "fan_mode": fan_mode,
            "simulated": simulated,
        }
        hardware.advance()
        return payload, events
