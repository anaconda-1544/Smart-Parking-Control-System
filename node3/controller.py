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
    if payload.get("mode") == "AUTO":
        return "auto"
    if "fan_cmd" in payload:
        value = payload["fan_cmd"]
        return {"ON": "on", "OFF": "off", "AUTO": "auto"}.get(value) if type(value) is str else None
    if payload.get("mode") == "AUTO" and "fan" not in payload and "fan_mode" not in payload:
        return "auto"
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
    """Independent temperature/humidity hysteresis; either can request ventilation."""
    def __init__(self, on_c, off_c, humidity_on=70, humidity_off=65):
        if not off_c < on_c or not 0 <= humidity_off < humidity_on <= 100:
            raise ValueError("Invalid fan hysteresis thresholds")
        self.on_c, self.off_c = on_c, off_c
        self.humidity_on, self.humidity_off = humidity_on, humidity_off
        self.mode, self.active = "auto", False
        self._hot = self._humid = False

    def set_mode(self, mode):
        if mode not in ("on", "off", "auto"):
            raise ValueError("Invalid fan mode")
        if self.mode != "auto" and mode == "auto":
            self._hot = self._humid = False
            self.active = False
        self.mode = mode

    def update(self, temperature_c, humidity_percent=None):
        if self.mode != "auto":
            self.active = self.mode == "on"
            return self.active
        if temperature_c is None or not math.isfinite(temperature_c):
            self._hot = False
        elif temperature_c >= self.on_c:
            self._hot = True
        elif temperature_c <= self.off_c:
            self._hot = False
        if humidity_percent is None or not math.isfinite(humidity_percent):
            self._humid = False
        elif humidity_percent >= self.humidity_on:
            self._humid = True
        elif humidity_percent <= self.humidity_off:
            self._humid = False
        self.active = self._hot or self._humid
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
            config["temperature_fan_on_c"], config["temperature_fan_off_c"],
            config.get("humidity_fan_on_percent", 70), config.get("humidity_fan_off_percent", 65))
        self._lock = threading.Lock()
        self._last_states = {spot_id: None for spot_id in config["spots"]}
        self._guides = {spot_id: False for spot_id in config["spots"]}
        self._cycle = 0

    def handle_command(self, payload: object) -> bool:
        mode = parse_fan_command(payload)
        if mode is None:
            return False
        with self._lock:
            self.fan.set_mode(mode)
        return True

    def handle_guide(self, payload: object) -> bool:
        if not isinstance(payload, dict):
            return False
        spot_id = payload.get("slot_id")
        guide_on = payload.get("guide_on")
        if not isinstance(spot_id, str) or spot_id not in self._guides or type(guide_on) is not bool:
            return False
        with self._lock:
            self._guides[spot_id] = guide_on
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
            with self._lock:
                if result["occupied"] is True:
                    self._guides[spot_id] = False
                guide_on = self._guides[spot_id]
            result["guide_on"] = guide_on
            spots[spot_id] = result
            # Solid LED for occupied, flashing LED for guided available space.
            led_on = (result["occupied"] is True or
                      (result["occupied"] is False and guide_on and self._cycle % 2 == 0))
            if hasattr(hardware, "set_spot_indicator"):
                hardware.set_spot_indicator(spot_id, result["occupied"], guide_on)
            else:
                hardware.set_spot_led(spot_id, led_on)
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
            fan_on = self.fan.update(temperature, humidity)
            fan_mode = self.fan.mode
        duty = self.config.get("fan_duty_cycle", 1.0) if fan_on else 0.0
        if hasattr(hardware, "set_fan_duty"):
            hardware.set_fan_duty(duty)
        else:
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
            "fan_duty_cycle": duty,
            "environment_sensor_ok": temperature is not None and humidity is not None,
            "is_warning": ((temperature is not None and temperature >= self.config.get("warning_temperature_c", 35))
                           or (humidity is not None and humidity >= self.config.get("warning_humidity_percent", 80))),
            "simulated": simulated,
        }
        self._cycle += 1
        hardware.advance()
        return payload, events
