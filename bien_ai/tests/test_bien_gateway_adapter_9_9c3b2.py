import unittest
from app.tools.gateway_adapter import GatewayAdapter, SimulatedGateway, validate_control

class Tests(unittest.TestCase):
    def test_on_off(self):
        g = SimulatedGateway(); a = GatewayAdapter(g)
        self.assertEqual(a.set_state('ON').status, 'STATE_CONFIRMED')
        self.assertEqual(a.set_state('OFF').state, 'OFF')
        self.assertEqual(g.commands, 2)
    def test_already(self):
        g = SimulatedGateway(); a = GatewayAdapter(g)
        r = a.set_state('OFF')
        self.assertEqual(r.status, 'ALREADY_IN_STATE'); self.assertIs(r.command_sent, False)
        self.assertEqual(g.commands, 0)
    def test_duplicate_target(self):
        g = SimulatedGateway(); a = GatewayAdapter(g)
        a.set_state('ON'); self.assertEqual(a.set_state('ON').status, 'ALREADY_IN_STATE')
        self.assertEqual(g.commands, 1)
    def test_paths(self):
        g = SimulatedGateway(); GatewayAdapter(g).set_state('ON')
        self.assertEqual(g.calls, [('GET','/api/health',None),('GET','/api/mqtt/status',None),('POST','/api/device/control',{'state':'ON'})])
    def test_invalid_targets(self):
        g = SimulatedGateway(); a = GatewayAdapter(g)
        for x in ('TOGGLE', 'on', '', None, 1, {}, ['ON']):
            with self.subTest(x=x): self.assertEqual(a.set_state(x).status, 'INVALID_TARGET')
        self.assertEqual(g.calls, [])
    def check_fault(self, fault, expected, commands, requests):
        g = SimulatedGateway(fault); a = GatewayAdapter(g)
        r = a.set_state('ON'); self.assertEqual(r.status, expected)
        self.assertIsNone(r.state); self.assertTrue(a.blocked)
        self.assertEqual(g.commands, commands); self.assertEqual(g.control_requests, requests)
        n = len(g.calls); self.assertEqual(a.set_state('OFF').status, 'FAULT_LATCHED')
        self.assertEqual(len(g.calls), n)
    def test_health(self): self.check_fault('wrong_phase','NOT_SENT',0,0)
    def test_offline(self): self.check_fault('offline','NOT_SENT',0,0)
    def test_busy(self): self.check_fault('busy','UNCONFIRMED',0,1)
    def test_pre_sync_timeout(self): self.check_fault('pre_sync_timeout','UNCONFIRMED',0,1)
    def test_lost_response(self): self.check_fault('lost_response','UNCONFIRMED',1,1)
    def test_bad_id(self): self.check_fault('bad_id','UNCONFIRMED',1,1)
    def test_wrong_state(self): self.check_fault('wrong_state','UNCONFIRMED',1,1)
    def test_stale(self): self.check_fault('stale','UNCONFIRMED',1,1)
    def test_bad_boolean(self): self.check_fault('bad_boolean','UNCONFIRMED',1,1)
    def test_bad_requested(self): self.check_fault('bad_requested','UNCONFIRMED',1,1)
    def test_response_type(self):
        for value in (None, [], 'ON', {}):
            with self.subTest(value=value), self.assertRaises(ValueError): validate_control(value,'ON')
    def test_online_strict(self):
        g = SimulatedGateway(); data = g.request('POST','/api/device/control',{'state':'ON'})
        data['device_online'] = 1
        with self.assertRaises(ValueError): validate_control(data,'ON')
    def test_inconsistent_result(self):
        g = SimulatedGateway(); data = g.request('POST','/api/device/control',{'state':'ON'})
        data['result'] = 'already_in_state'
        with self.assertRaises(ValueError): validate_control(data,'ON')
