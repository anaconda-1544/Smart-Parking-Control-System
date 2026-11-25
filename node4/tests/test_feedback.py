import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from domain import OfflineBackend
from main import load_config
from web_app import create_app
from hardware import MatrixKeypad


class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.cfg=load_config(); self.backend=OfflineBackend(self.cfg)
        self.app=create_app(self.cfg,self.backend,offline=True)
        self.app.testing=True
        self.client=self.app.test_client()
        self.client.get('/')
        with self.client.session_transaction() as session:
            self.csrf=session['csrf']

    def post(self,path,**data):
        return self.client.post(path,data={'csrf':self.csrf,**data})

    def get_token(self,reply):
        return re.search(r'name="token" value="([^"]+)"',reply.get_data(as_text=True)).group(1)

    def test_lookup_does_not_pay_until_explicit_confirmation(self):
        landing = self.client.get('/').get_data(as_text=True)
        self.assertNotIn('카드 삽입', landing)
        for digit in '0123456789':
            self.assertIn(f'data-digit="{digit}"', landing)
        response=self.post('/quote',plate='1234')
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.backend._paid,set())
        self.assertIn('>카드 삽입</button>', response.get_data(as_text=True))
        token=self.get_token(response)
        response=self.post('/confirm',token=token)
        self.assertEqual(response.status_code,200)
        self.assertIn('정산 완료',response.get_data(as_text=True))
        self.assertEqual(self.backend._paid,{'12가1234'})
        self.assertEqual(self.post('/confirm',token=token).status_code,409)

    def test_same_suffix_requires_vehicle_selection(self):
        response=self.post('/quote',plate='9999')
        text=response.get_data(as_text=True)
        self.assertIn('78라9999',text); self.assertIn('90마9999',text)
        self.assertNotIn('name="token"',text)
        self.assertEqual(self.backend._paid,set())
        response=self.post('/quote',plate='90마9999')
        self.post('/confirm',token=self.get_token(response))
        self.assertEqual(self.backend._paid,{'90마9999'})

    def test_cancel_does_not_mark_paid(self):
        response=self.post('/quote',plate='1234')
        self.post('/cancel',token=self.get_token(response))
        self.assertEqual(self.backend._paid,set())
        self.assertEqual(self.backend._pending,{})

    def test_csrf_and_foreign_session_quote_rejected(self):
        self.assertEqual(self.client.post('/quote',data={'plate':'1234'}).status_code,403)
        response=self.post('/quote',plate='1234'); token=self.get_token(response)
        other=self.app.test_client(); other.get('/')
        with other.session_transaction() as session: csrf=session['csrf']
        self.assertEqual(other.post('/confirm',data={'csrf':csrf,'token':token}).status_code,409)
        self.assertEqual(self.backend._paid,set())

    def test_timeout_never_shows_success(self):
        response=self.post('/quote',plate='1234'); token=self.get_token(response)
        with patch.object(self.backend,'confirm',return_value=None):
            reply=self.post('/confirm',token=token)
        self.assertEqual(reply.status_code,503)
        self.assertNotIn('정산 완료',reply.get_data(as_text=True))

    def test_offline_preview_reports_server_disconnected(self):
        self.assertEqual(self.client.get('/api/connection').json, {'connected': False})


class GPIOPolarityTests(unittest.TestCase):
    def test_actual_gpiozero_pullup_means_active_when_low(self):
        try:
            from gpiozero import Device
            from gpiozero.pins.mock import MockFactory
        except ImportError:
            self.skipTest('Install gpiozero to exercise the real library with mock pins')
        previous=Device.pin_factory; Device.pin_factory=MockFactory()
        keypad=None
        try:
            keypad=MatrixKeypad([5,6,13,19],[12,16,20,21])
            self.assertIsNone(keypad.scan_once())
            def propagate(_):
                if not keypad.rows[1].value: keypad.cols[2].pin.drive_low()
                else: keypad.cols[2].pin.drive_high()
            with patch('hardware.time.sleep',side_effect=propagate):
                self.assertEqual(keypad.scan_once(),'6')
        finally:
            if keypad is not None: keypad.close()
            Device.pin_factory=previous

if __name__ == '__main__': unittest.main()
