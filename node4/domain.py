"""Kiosk validation and adaptation to the Node 1 parking/pay contract."""
from __future__ import annotations

import math
import re
import time
import uuid
from dataclasses import dataclass

DIGITS = re.compile(r"^[0-9]{4}$")
FULL_PLATE = re.compile(r"^[0-9]{2,3}[가-힣][0-9]{4}$")


def valid_plate(value: object, *, kiosk_mode: bool = False) -> bool:
    if not isinstance(value, str):
        return False
    value = value.strip()
    return bool(DIGITS.fullmatch(value) or (not kiosk_mode and FULL_PLATE.fullmatch(value)))


def new_request(node_id: str, plate: str, request_id: str | None = None) -> dict:
    if not valid_plate(plate):
        raise ValueError("Invalid vehicle identifier")
    # request_id is LOCAL correlation only. The Node 1 wire protocol has no ID.
    return {"node": node_id, "request_id": request_id or str(uuid.uuid4()),
            "plate": plate.strip(), "timestamp": int(time.time())}


def new_confirmation(node_id: str, plate: str, request_id: str) -> dict:
    return {**new_request(node_id, plate, request_id), "action": "confirm"}


def valid_quote(message: object, request_id: str) -> bool:
    if not isinstance(message, dict) or message.get("request_id") != request_id:
        return False
    state = message.get("status")
    if state == "pending":
        return type(message.get("fee")) is int and 0 <= message["fee"] <= 10_000_000
    return state in ("not_found", "already_paid", "ambiguous", "error")


def valid_result(message: object, request_id: str) -> bool:
    return (isinstance(message, dict) and message.get("request_id") == request_id
            and message.get("status") in ("paid", "failed", "error"))


def valid_server_response(data: object, car_num: str) -> bool:
    """Validate the exact existing Node 1 response; bool is not a valid fee."""
    return (isinstance(data, dict) and data.get("car_num") == car_num
            and type(data.get("found")) is bool and type(data.get("paid")) is bool
            and type(data.get("fee")) is int and 0 <= data["fee"] <= 10_000_000
            and type(data.get("duration_min")) is int and data["duration_min"] >= 0
            and isinstance(data.get("entry_time"), str))


def normalize_response(data: dict, request_id: str) -> dict:
    status = "not_found" if not data["found"] else (
        "already_paid" if data["paid"] else "pending")
    return {"request_id": request_id, "status": status, "car_num": data["car_num"],
            "fee": data["fee"], "entry_time": data["entry_time"],
            "duration_min": data["duration_min"]}


def resolve_suffix(digits: str, sessions: list) -> tuple[str | None, str]:
    """Resolve four digits against active sessions, never select an arbitrary match."""
    matches = [s["car_num"] for s in sessions if isinstance(s, dict)
               and s.get("state") == "PARKED" and isinstance(s.get("car_num"), str)
               and s["car_num"].endswith(digits)]
    if not matches:
        return None, "not_found"
    if len(matches) != 1:
        return None, "ambiguous"
    return matches[0], "ok"


def parking_fee(minutes: float, base_fee: int = 1000, minute_fee: int = 100) -> int:
    """Mirror Node 1: base fee + max(1, floor(duration minutes)) * minute fee."""
    if not math.isfinite(minutes) or minutes < 0:
        raise ValueError("Invalid parking duration")
    return base_fee + max(1, int(minutes)) * minute_fee


@dataclass
class OfflineBackend:
    """In-memory demonstration, using the same fee formula as Node 1."""
    settings: dict

    def __post_init__(self):
        self._paid: set[str] = set()
        self._pending: dict[str, tuple[str, str, float]] = {}
        self._entries = dict(self.settings["demo"]["parking_minutes"])

    def quote(self, request: dict) -> dict:
        original, rid = request["plate"], request["request_id"]
        now = time.monotonic()
        self._pending = {k: v for k, v in self._pending.items() if v[2] > now}
        if len(self._pending) >= 32:
            return {"request_id": rid, "status": "error"}
        plate = original
        if DIGITS.fullmatch(plate):
            plate, status = resolve_suffix(plate, [
                {"car_num": p, "state": "PARKED"} for p in self._entries])
            if status != "ok":
                return {"request_id": rid, "status": status,
                        "candidates": sorted(p for p in self._entries if p.endswith(original))}
        if plate not in self._entries:
            return {"request_id": rid, "status": "not_found"}
        if plate in self._paid:
            return {"request_id": rid, "status": "already_paid", "fee": 0}
        fee = parking_fee(float(self._entries[plate]))
        self._pending[rid] = (original, plate, now + self.settings.get("quote_ttl_seconds", 120))
        return {"request_id": rid, "status": "pending", "car_num": plate,
                "fee": fee, "entry_time": "DEMO", "duration_min": max(1, int(self._entries[plate]))}

    def confirm(self, request: dict) -> dict:
        rid = request["request_id"]
        record = self._pending.pop(rid, None)
        if record is None or record[0] != request["plate"] or record[2] <= time.monotonic():
            return {"request_id": rid, "status": "failed", "message": "No matching quote"}
        self._paid.add(record[1])
        return {"request_id": rid, "status": "paid", "message": "DEMO PAID"}

    def cancel_request(self, request_id: str) -> None:
        self._pending.pop(request_id, None)
