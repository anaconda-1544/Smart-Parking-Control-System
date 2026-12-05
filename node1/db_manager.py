"""TinyDB parking sessions. Admission reservations and physical occupancy are separate."""
from __future__ import annotations
import re
import math
import os
import threading
import time
from datetime import datetime
from functools import wraps
from pathlib import Path
from tinydb import TinyDB, Query

DB_PATH = os.path.expanduser('~/smart_parking/parking_db.json')


def locked(fn):
    @wraps(fn)
    def wrapped(self, *args, **kwargs):
        with self.lock:
            return fn(self, *args, **kwargs)
    return wrapped


def classify_vehicle(car_num):
    m = re.match(r'^(\d+)', str(car_num or '').strip())
    if m and len(m.group(1)) == 2 and 70 <= int(m.group(1)) <= 99:
        return 'LARGE'
    return 'SMALL'

class DBManager:
    def __init__(self, path=None, slot_ids=None, clock=time.monotonic, large_slots=None):
        self.lock = threading.RLock()
        self.clock = clock
        self.slot_ids = tuple(slot_ids or os.environ.get('PARKING_SLOT_IDS', 'A1,A2,A3').split(','))
        raw_large = large_slots if large_slots is not None else os.environ.get('PARKING_LARGE_SLOTS', '').split(',')
        self.large_slots = tuple(s.strip() for s in raw_large if s and s.strip())
        self.sensor_timeout = float(os.environ.get('PARKING_SENSOR_TIMEOUT', '15'))
        if not self.slot_ids or any(not s.strip() for s in self.slot_ids) or len(set(self.slot_ids)) != len(self.slot_ids):
            raise ValueError('Invalid parking slot IDs')
        if not math.isfinite(self.sensor_timeout) or self.sensor_timeout <= 0:
            raise ValueError('Invalid sensor timeout')
        path = Path(path or os.environ.get('PARKING_DB_PATH', DB_PATH)).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = TinyDB(str(path), indent=4, ensure_ascii=False)
        self.sessions = self.db.table('parking_sessions')
        self.slots = self.db.table('parking_slots')
        self._last_seen = {}
        self._quotes = {}
        self._init_slots()

    @staticmethod
    def now():
        return datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    @locked
    def _init_slots(self):
        q = Query()
        for slot in self.slot_ids:
            if not self.slots.search(q.slot_id == slot):
                self.slots.insert({'slot_id': slot, 'status': 'UNKNOWN', 'guide_on': False,
                    'car_num': '', 'distance_cm': None, 'updated_at': self.now()})

    def _fresh(self, slot):
        return slot in self._last_seen and self.clock() - self._last_seen[slot] <= self.sensor_timeout

    def get_slot_type(self, slot_id):
        return 'LARGE' if slot_id in self.large_slots else 'SMALL'

    @locked
    def get_available_slot(self, vehicle_type=None):
        active = {s.get('slot_id') for s in self.sessions.all() if s.get('state') == 'PARKED'}
        for s in self.slots.all():
            sid = s['slot_id']
            if vehicle_type == 'LARGE' and sid not in self.large_slots:
                continue
            if vehicle_type == 'SMALL' and sid in self.large_slots:
                continue
            if (sid in self.slot_ids and sid not in active and self._fresh(sid)
                    and s['status'] == 'EMPTY' and not s.get('guide_on')):
                return sid
        return None

    @locked
    def get_next_session_id(self):
        return max((s.get('session_id', 0) for s in self.sessions.all()), default=0) + 1

    @locked
    def get_active_session(self, car_num):
        q = Query()
        rows = self.sessions.search((q.car_num == car_num) & (q.state == 'PARKED'))
        return rows[-1] if rows else None

    @locked
    def create_session(self, car_num, slot_id=None):
        if self.get_active_session(car_num) is not None:
            return None  # A duplicate entry never creates another reservation.
        vtype = classify_vehicle(car_num)
        available = self.get_available_slot(vtype)
        slot_id = slot_id or available
        if slot_id is None or slot_id != available:
            return None
        row = {'session_id': self.get_next_session_id(), 'car_num': car_num, 'slot_id': slot_id,
               'vehicle_type': vtype, 'entry_time': self.now(), 'paid': False, 'paid_fee': 0,
               'paid_time': '', 'exit_time': '', 'state': 'PARKED'}
        self.sessions.insert(row)
        self.set_guide_flag(slot_id, True)
        return row

    @locked
    def update_slot_status(self, slot_id, status, distance_cm=None, car_num=''):
        if slot_id not in self.slot_ids or status not in ('EMPTY', 'OCCUPIED', 'UNKNOWN'):
            return False
        if status != 'UNKNOWN' and (type(distance_cm) not in (int, float)
                                   or not math.isfinite(distance_cm) or distance_cm < 0):
            return False
        self._last_seen[slot_id] = self.clock()
        rows = [s for s in self.sessions.all() if s.get('slot_id') == slot_id and s.get('state') == 'PARKED']
        car_num = rows[-1]['car_num'] if rows and status == 'OCCUPIED' else ''
        changes = {'status': status, 'distance_cm': distance_cm if status != 'UNKNOWN' else None,
                   'car_num': car_num, 'updated_at': self.now()}
        if status == 'OCCUPIED':
            changes['guide_on'] = False
        self.slots.update(changes, Query().slot_id == slot_id)
        return True

    @locked
    def set_guide_flag(self, slot_id, guide_on):
        self.slots.update({'guide_on': bool(guide_on)}, Query().slot_id == slot_id)

    def calculate_fee_info(self, entry_time_str):
        entry = datetime.strptime(entry_time_str, '%Y-%m-%d %H:%M:%S')
        minutes = max(1, int((datetime.now() - entry).total_seconds() / 60))
        return minutes, 1000 + minutes * 100, entry.strftime('%H:%M')

    @locked
    def prepare_payment_quote(self, session):
        minutes, fee, entry = self.calculate_fee_info(session['entry_time'])
        if session.get('paid'):
            fee = session['paid_fee']
        else:
            self._quotes[session['session_id']] = (fee, self.clock() + 120)
        return minutes, fee, entry

    @locked
    def process_payment(self, car_num, paid_fee, session_id=None):
        if type(paid_fee) is not int or not 0 <= paid_fee <= 10_000_000:
            return False
        session = self.get_active_session(car_num)
        if session is None or (session_id is not None and session['session_id'] != session_id):
            return False
        if session.get('paid'):
            return paid_fee == session['paid_fee']  # Idempotent QoS1 duplicate.
        quote = self._quotes.get(session['session_id'])
        if quote is None or quote[1] < self.clock() or quote[0] != paid_fee:
            return False
        self.sessions.update({'paid': True, 'paid_fee': paid_fee, 'paid_time': self.now()},
                             doc_ids=[session.doc_id])
        self._quotes.pop(session['session_id'], None)
        return True

    @locked
    def close_session(self, car_num):
        session = self.get_active_session(car_num)
        if session is None or not session.get('paid'):
            return False
        self.sessions.update({'exit_time': self.now(), 'state': 'EXITED'}, doc_ids=[session.doc_id])
        self.set_guide_flag(session['slot_id'], False)
        # Physical OCCUPIED stays until the sensor reports EMPTY; no double increment.
        return True

    @locked
    def snapshot(self):
        slots = []
        active = [s for s in self.sessions.all() if s.get('state') == 'PARKED']
        reserved = {s.get('slot_id') for s in active}
        for item in self.slots.all():
            if item['slot_id'] not in self.slot_ids:
                continue
            s = dict(item)
            if not self._fresh(s['slot_id']):
                s['status'] = 'UNKNOWN'
            s['reserved'] = s['slot_id'] in reserved
            slots.append(s)
        available = sum(s['status'] == 'EMPTY' and not s['reserved'] and not s['guide_on'] for s in slots)
        return {'slots': slots, 'sessions': self.sessions.all(), 'capacity': {
            'total': len(self.slot_ids), 'active_vehicles': len(active),
            'entry_available': available,
            'physical_empty': sum(s['status'] == 'EMPTY' for s in slots),
            'physical_occupied': sum(s['status'] == 'OCCUPIED' for s in slots),
            'unknown': sum(s['status'] == 'UNKNOWN' for s in slots)}}

    @locked
    def get_stats(self):
        today = datetime.now().strftime('%Y-%m-%d')
        sessions = self.sessions.all()
        today_paid = [s for s in sessions if s.get('paid') and str(s.get('paid_time', '')).startswith(today)]
        total_revenue = sum(int(s.get('paid_fee', 0) or 0) for s in today_paid)
        active_count = sum(1 for s in sessions if s.get('state') == 'PARKED')
        total_slots = len(self.slot_ids)
        occupancy_rate = round((active_count / total_slots) * 100) if total_slots else 0
        return {
            'today_revenue': total_revenue,
            'today_paid_count': len(today_paid),
            'occupancy_rate': occupancy_rate,
        }

    @locked
    def close(self):
        self.db.close()
