"""Offline tests using a simulated MQTT client, no hardware needed."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import mqtt_service as m


class ControlTests(unittest.TestCase):
    def setUp(self):
        with patch.object(m.mqtt, 'Client'):
            self.service = m.MqttService('localhost', 1884, 'test', 'test')
        self.service.connected = self.service.ready = True
        self.state = 'OFF'
        self.commands = []
        self.respond = True
        self.apply = True
        self.service.client.publish.side_effect = self.publish

    def publish(self, topic, payload, qos, retain):
        self.assertEqual(qos, 0)
        self.assertFalse(retain)
        if topic == m.CONTROL_TOPIC:
            self.commands.append(payload)
            if self.apply:
                self.state = payload
        elif topic == m.SYNC_REQUEST and self.respond:
            self.service.on_message(None, None, SimpleNamespace(
                topic=m.SYNC_RESPONSE, retain=False,
                payload=f'{payload}|{self.state}'.encode('ascii')))
        return SimpleNamespace(rc=m.mqtt.MQTT_ERR_SUCCESS)

    def test_on_then_off(self):
        for target in ('ON', 'OFF'):
            result = self.service.control(target, timeout=0.1)
            self.assertEqual(result['state'], target)
            self.assertEqual(result['result'], 'state_confirmed')
        self.assertEqual(self.commands, ['ON', 'OFF'])

    def test_already_off(self):
        result = self.service.control('OFF', timeout=0.1)
        self.assertFalse(result['command_sent'])
        self.assertEqual(self.commands, [])

    def test_no_device_response(self):
        self.respond = False
        with self.assertRaisesRegex(m.GatewayError, 'sync_timeout'):
            self.service.control('ON', timeout=0.01)
        self.assertEqual(self.commands, [])

    def test_no_confirmation(self):
        self.apply = False
        with self.assertRaisesRegex(m.GatewayError, 'control_unconfirmed'):
            self.service.control('ON', timeout=0.01)
        self.assertEqual(self.commands, ['ON'])

    def test_busy(self):
        with self.service.sync_lock:
            with self.assertRaisesRegex(m.GatewayError, 'control_busy'):
                self.service.control('ON')
        self.assertEqual(self.commands, [])

    def test_not_ready(self):
        self.service.ready = False
        with self.assertRaisesRegex(m.GatewayError, 'broker_not_ready'):
            self.service.control('ON')
        self.assertEqual(self.commands, [])

    def test_offline_after_command(self):
        original = self.publish
        def publish(*args, **kwargs):
            info = original(*args, **kwargs)
            if args[0] == m.CONTROL_TOPIC:
                self.service.on_message(None, None, SimpleNamespace(
                    topic=m.DEVICE_TOPIC, retain=False, payload=b'OFFLINE'))
            return info
        self.service.client.publish.side_effect = publish
        with self.assertRaisesRegex(m.GatewayError, 'control_unconfirmed'):
            self.service.control('ON', timeout=0.1)
        self.assertEqual(self.commands, ['ON'])

    def test_retained_state_ignored(self):
        self.service.on_message(None, None, SimpleNamespace(
            topic=m.STATE_TOPIC, retain=True, payload=b'ON'))
        self.assertFalse(self.service.snapshot()['device_online'])

    def test_sync_regression(self):
        self.assertEqual(self.service.sync(timeout=0.1)['state'], 'OFF')
        self.assertEqual(self.commands, [])

    def test_wrong_id_not_accepted(self):
        original = self.publish
        def wrong(topic, payload, qos, retain):
            self.service.on_message(None, None, SimpleNamespace(
                topic=m.SYNC_RESPONSE, retain=False, payload=b'wrong|ON'))
            return SimpleNamespace(rc=m.mqtt.MQTT_ERR_SUCCESS)
        self.service.client.publish.side_effect = wrong
        with self.assertRaisesRegex(m.GatewayError, 'sync_timeout'):
            self.service.control('ON', timeout=0.01)
        self.assertEqual(self.commands, [])

if __name__ == '__main__':
    unittest.main()
