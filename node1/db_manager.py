import os
from datetime import datetime
from tinydb import TinyDB, Query

DB_PATH = os.path.expanduser("~/smart_parking/parking_db.json")

class DBManager:
    def __init__(self):
        self.db = TinyDB(DB_PATH, indent=4)
        self.sessions = self.db.table("parking_sessions")
        self.slots = self.db.table("parking_slots")
        self._init_slots()

    def _init_slots(self):
        """4.2 주차 구역 규격에 맞춘 A1~A3 구역 초기화"""
        Q = Query()
        for slot_id in ["A1", "A2", "A3"]:
            if not self.slots.search(Q.slot_id == slot_id):
                self.slots.insert({
                    "slot_id": slot_id,
                    "status": "EMPTY",      # 'EMPTY' 또는 'OCCUPIED'
                    "guide_on": False,      # 빈자리 유도 플래그
                    "car_num": "",          # 공석 시 빈 문자열
                    "distance_cm": 0.0,
                    "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                })

    def get_available_slot(self):
        """입차 가능한 빈 주차면 조회 (미점유 & 미예약)"""
        Q = Query()
        empty = self.slots.search((Q.status == "EMPTY") & (Q.guide_on == False))
        return empty[0]["slot_id"] if empty else None

    def get_next_session_id(self):
        """session_id AUTOINCREMENT 생성"""
        all_sessions = self.sessions.all()
        if not all_sessions:
            return 1
        return max(s.get("session_id", 0) for s in all_sessions) + 1

    def create_session(self, car_num, slot_id="A1"):
        """4.1 규격: 입차 시 parking_sessions 레코드 생성"""
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        new_session = {
            "session_id": self.get_next_session_id(),
            "car_num": car_num,
            "slot_id": slot_id,
            "entry_time": now_str,
            "paid": False,
            "paid_fee": 0,
            "paid_time": "",
            "exit_time": "",
            "state": "PARKED"           # 'PARKED' 또는 'EXITED'
        }
        self.sessions.insert(new_session)
        return new_session

    def get_active_session(self, car_num):
        """출차하지 않고 현재 주차 중인 세션 조회"""
        Q = Query()
        res = self.sessions.search((Q.car_num == car_num) & (Q.state == "PARKED"))
        return res[-1] if res else None

    def update_slot_status(self, slot_id, status, distance_cm=0.0, car_num=""):
        """4.2 규격: 초음파 센서 보고(parking/slot/status) 반영"""
        Q = Query()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.slots.update({
            "status": status,
            "car_num": car_num if status == "OCCUPIED" else "",
            "distance_cm": distance_cm,
            "updated_at": now_str
        }, Q.slot_id == slot_id)

    def set_guide_flag(self, slot_id, guide_on):
        """자리 유도 플래그 변경"""
        Q = Query()
        self.slots.update({"guide_on": guide_on}, Q.slot_id == slot_id)

    def calculate_fee_info(self, entry_time_str):
        """5. 요금 산정식: 기본 1,000원 + 분당 100원"""
        fmt = "%Y-%m-%d %H:%M:%S"
        entry_dt = datetime.strptime(entry_time_str, fmt)
        now_dt = datetime.now()
        duration_min = max(1, int((now_dt - entry_dt).total_seconds() / 60))
        fee = 1000 + (duration_min * 100)
        # 키오스크 표출용 entry_time (HH:MM 포맷)
        kiosk_entry_time = entry_dt.strftime("%H:%M")
        return duration_min, fee, kiosk_entry_time

    def process_payment(self, car_num, paid_fee):
        """4.1 & 10번 토픽 규격: 사전 정산 결제 완료 반영"""
        session = self.get_active_session(car_num)
        if not session:
            return False
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        Q = Query()
        self.sessions.update({
            "paid": True,
            "paid_fee": paid_fee,
            "paid_time": now_str
        }, (Q.car_num == car_num) & (Q.state == "PARKED"))
        return True

    def close_session(self, car_num):
        """4.1 규격: 출차 승인 시 exit_time 기록 및 state를 'EXITED'로 갱신"""
        session = self.get_active_session(car_num)
        if not session:
            return False
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        Q = Query()
        self.sessions.update({
            "exit_time": now_str,
            "state": "EXITED"
        }, (Q.car_num == car_num) & (Q.state == "PARKED"))
        return True

if __name__ == "__main__":
    db = DBManager()
    print("=== [규격서 100% 반영] DB 초기화 완료 ===")
    print("초기 parking_slots 테이블:", db.slots.all())
