import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from db_manager import DBManager

class ReservationTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory(); self.addCleanup(self.folder.cleanup)
        self.time=100.0
        self.db=DBManager(Path(self.folder.name)/'nested'/'parking.json',clock=lambda:self.time)
        self.addCleanup(self.db.close)
        for slot in self.db.slot_ids: self.db.update_slot_status(slot,'EMPTY',100)

    def pay(self,car):
        row=self.db.get_active_session(car); _,fee,_=self.db.prepare_payment_quote(row)
        self.assertTrue(self.db.process_payment(car,fee,row['session_id']))

    def test_reservation_immediately_reduces_admission_not_physical_count(self):
        self.db.create_session('12가3456'); c=self.db.snapshot()['capacity']
        self.assertEqual(c['entry_available'],2); self.assertEqual(c['physical_empty'],3)
        self.db.update_slot_status('A1','OCCUPIED',10); c=self.db.snapshot()['capacity']
        self.assertEqual(c['entry_available'],2); self.assertEqual(c['physical_occupied'],1)

    def test_transient_empty_does_not_release_active_session(self):
        self.db.create_session('12가3456')
        self.db.update_slot_status('A1','OCCUPIED',10); self.db.update_slot_status('A1','EMPTY',100)
        self.assertEqual(self.db.get_available_slot(),'A2')
        self.assertEqual(self.db.snapshot()['capacity']['entry_available'],2)

    def test_duplicate_entry_does_not_consume_another_slot(self):
        self.assertIsNotNone(self.db.create_session('12가3456'))
        self.assertIsNone(self.db.create_session('12가3456'))
        self.assertEqual(len(self.db.sessions.all()),1)

    def test_concurrent_admission_cannot_exceed_capacity(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(lambda n:self.db.create_session(f'12가{n:04d}'),range(6)))
        self.assertEqual(sum(r is not None for r in results),3)
        self.assertEqual(len({r['slot_id'] for r in results if r}),3)
        self.assertEqual(self.db.snapshot()['capacity']['entry_available'],0)

    def test_stale_or_unknown_sensor_is_not_available(self):
        self.db.update_slot_status('A1','UNKNOWN',None)
        self.assertEqual(self.db.snapshot()['capacity']['entry_available'],2)
        self.time+=16
        self.assertIsNone(self.db.get_available_slot())
        self.assertEqual(self.db.snapshot()['capacity']['unknown'],3)

    def test_exit_does_not_free_physically_occupied_space(self):
        self.db.create_session('12가3456'); self.db.update_slot_status('A1','OCCUPIED',10)
        self.assertFalse(self.db.close_session('12가3456'))
        self.pay('12가3456'); self.assertTrue(self.db.close_session('12가3456'))
        self.assertEqual(self.db.snapshot()['capacity']['entry_available'],2)
        self.db.update_slot_status('A1','EMPTY',100)
        self.assertEqual(self.db.snapshot()['capacity']['entry_available'],3)

    def test_payment_requires_current_quote_and_is_idempotent(self):
        self.db.create_session('12가3456'); self.assertFalse(self.db.process_payment('12가3456',0))
        row=self.db.get_active_session('12가3456'); _,fee,_=self.db.prepare_payment_quote(row)
        self.assertFalse(self.db.process_payment('12가3456',fee+1))
        self.assertFalse(self.db.process_payment('12가3456',fee,row['session_id']+1))
        self.assertTrue(self.db.process_payment('12가3456',fee,row['session_id']))
        paid=self.db.get_active_session('12가3456')['paid_time']
        self.assertTrue(self.db.process_payment('12가3456',fee,row['session_id']))
        self.assertEqual(self.db.get_active_session('12가3456')['paid_time'],paid)

    def test_expired_quote_is_rejected(self):
        self.db.create_session('12가3456'); row=self.db.get_active_session('12가3456')
        _,fee,_=self.db.prepare_payment_quote(row); self.time+=121
        self.assertFalse(self.db.process_payment('12가3456',fee))

    def test_invalid_status_is_not_written(self):
        for status,distance in [('INVALID',10),('EMPTY',float('nan')),('EMPTY',True),('EMPTY',-1)]:
            self.assertFalse(self.db.update_slot_status('A1',status,distance))
        self.assertEqual(self.db.snapshot()['capacity']['entry_available'],3)

if __name__=='__main__': unittest.main()
