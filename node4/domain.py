"""Node 4 kiosk validation, protocol and offline demonstration backend."""
from __future__ import annotations

import math
import re
import time
import uuid
from dataclasses import dataclass

# 4x4 hardware keypad enters the LAST FOUR DIGITS, not a full Korean plate.
PATTERN = re.compile(r"^[0-9]{4}$")


def valid_plate(value: object, *, kiosk_mode: bool = False) -> bool:
    if not isinstance(value, str):
        return False
    value = value.strip()
    if kiosk_mode:
        return PATTERN.fullmatch(value) is not None
    return bool(value) and len(value) <= 20 and not any(ch.isspace() for ch in value)


def normalize_digits(value: str) -> str:
    return value.strip()


def new_request(node_id: str, plate: str, request_id: str | None = None) -> dict:
    if not valid_plate(plate):
        raise ValueError("Invalid vehicle identifier")
    return {
        "node": node_id,
        "request_id": request_id or str(uuid.uuid4()),
        "plate": plate.strip(),
        "timestamp": int(time.time()),
    }


def new_confirmation(node_id: str, plate: str, request_id: str) -> dict:
    return {
        **new_request(node_id, plate, request_id),
        "action": "confirm",
    }


def valid_quote(message: object, request_id: str) -> bool:
    if not isinstance(message, dict) or message.get("request_id") != request_id:
        return False
    state = message.get("status")
    if state == "pending":
        return type(message.get("fee")) is int and 0 <= message["fee"] <= 10_000_000
    return state in ("not_found", "already_paid", "error")


def valid_result(message: object, request_id: str) -> bool:
    return (isinstance(message, dict)
            and message.get("request_id") == request_id
            and message.get("status") in ("paid", "failed", "error"))


def parking_fee(minutes: float, base_minutes: int, base_fee: int,
                step_minutes: int, step_fee: int) -> int:
    """Only for offline demo. In real mode the Node 1 server calculates fees."""
    if not math.isfinite(minutes) or minutes < 0:
        raise ValueError("Invalid parking duration")
    if minutes <= 0:
        return 0
    if minutes <= base_minutes:
        return base_fee
    return base_fee + math.ceil((minutes - base_minutes) / step_minutes) * step_fee


@dataclass
class OfflineBackend:
    """Fixed demo cars; no real-money payments, no persistent database."""
    settings: dict

    def __post_init__(self):
        self._paid: set[str] = set()
        self._pending: dict[str, str] = {}
        self._entries = dict(self.settings["demo"]["parking_minutes"])

    def quote(self, request: dict) -> dict:
        plate = request["plate"]
        rid = request["request_id"]
        if plate not in self._entries:
            return {"request_id": rid, "status": "not_found", "message": "Car not found"}
        if plate in self._paid:
            return {"request_id": rid, "status": "already_paid", "fee": 0, "message": "Paid"}
        cfg = self.settings["demo"]
        fee = parking_fee(float(self._entries[plate]), cfg["base_minutes"],
                          cfg["base_fee"], cfg["step_minutes"], cfg["step_fee"])
        self._pending[rid] = plate
        return {"request_id": rid, "status": "pending", "fee": fee,
                "message": "Simulation only", "parking_minutes": self._entries[plate]}

    def confirm(self, request: dict) -> dict:
        plate = request["plate"]
        rid = request["request_id"]
        if self._pending.pop(rid, None) != plate:
            return {"request_id": rid, "status": "failed", "message": "No matching quote"}
        self._paid.add(plate)
        return {"request_id": rid, "status": "paid", "message": "DEMO PAID"}
