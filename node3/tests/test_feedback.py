import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from controller import FanController, ParkingController, parse_fan_command
from hardware import SimulatedHardware
from main import load_config
from transport import MQTTTransport


class FeedbackTests(unittest.TestCase):
    def test_humidity_only_hysteresis(self):
        fan = FanController(30, 28, 70, 65)
        self.assertFalse(fan.update(25, 55))
        self.assertTrue(fan.update(25, 72))
        self.assertTrue(fan.update(25, 68))
        self.assertFalse(fan.update(25, 64))

    def test_temp_and_humidity_are_or_conditions(self):
        fan = FanController(30, 28)
        self.assertTrue(fan.update(31, 50))
        self.assertTrue(fan.update(25, 75))
        self.assertFalse(fan.update(25, 60))

    def test_team_manual_and_auto_commands(self):
        self.assertEqual(parse_fan_command({'fan_cmd':'OFF','mode':'MANUAL'}), 'off')
        self.assertEqual(parse_fan_command({'fan_cmd':'ON','mode':'MANUAL'}), 'on')
        self.assertEqual(parse_fan_command({'fan_cmd':'OFF','mode':'AUTO'}), 'auto')
        self.assertIsNone(parse_fan_command({'fan_cmd':[]}))

    def test_guidance_stops_after_sensor_confirms_occupancy(self):
        cfg = load_config(); ctl = ParkingController(cfg); hw = SimulatedHardware(cfg)
        self.assertTrue(ctl.handle_guide({'slot_id':'A1','guide_on':True}))
        data, _ = ctl.sample(hw)
        self.assertTrue(hw.indicators['A1']['blink'])
        self.assertFalse(hw.indicators['A1']['red'])
        ctl.sample(hw); data, _ = ctl.sample(hw)
        self.assertFalse(data['spots']['A1']['guide_on'])
        self.assertTrue(hw.indicators['A1']['red'])
        self.assertFalse(hw.indicators['A1']['green'])

    def test_invalid_guide_is_rejected(self):
        ctl = ParkingController(load_config())
        for value in [None, [], {'slot_id':[], 'guide_on':True},
                      {'slot_id':'A9','guide_on':True}, {'slot_id':'A1','guide_on':1}]:
            self.assertFalse(ctl.handle_guide(value))

    def test_unknown_slot_is_not_empty(self):
        msg = MQTTTransport.slot_message('A1', {'occupied':None,'sensor_ok':False,'distance_cm':None})
        self.assertEqual(msg, {'slot_id':'A1','status':'UNKNOWN','distance_cm':None})

    def test_canonical_payload_names(self):
        cfg=load_config(); cfg['simulation_scenario']='humidity'
        hw=SimulatedHardware(cfg); ctl=ParkingController(cfg)
        ctl.sample(hw); payload,_=ctl.sample(hw)
        env=MQTTTransport.environment_message(payload)
        self.assertEqual(set(env), {'temp','humi','is_warning','fan_on'})
        self.assertTrue(env['fan_on']); self.assertTrue(env['is_warning'])
        slot=MQTTTransport.slot_message('A1', payload['spots']['A1'])
        self.assertEqual(set(slot), {'slot_id','status','distance_cm'})
        self.assertIn(slot['status'], ('EMPTY','OCCUPIED'))

    def test_fault_scenario_reports_missing_measurements(self):
        cfg=load_config(); cfg['simulation_scenario']='fault'
        hw=SimulatedHardware(cfg); ctl=ParkingController(cfg)
        ctl.sample(hw); payload,_=ctl.sample(hw)
        self.assertFalse(payload['environment_sensor_ok'])
        self.assertIsNone(MQTTTransport.environment_message(payload)['temp'])
        self.assertFalse(payload['fan_on'])

if __name__ == '__main__': unittest.main()
