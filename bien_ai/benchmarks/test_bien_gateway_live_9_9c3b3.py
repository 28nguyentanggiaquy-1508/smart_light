"""9.9C.3B.3: one manually authorized USB low-voltage LED test.
No AI, no ambient audio, no retries, no remote addresses. Default read-only.
"""
import argparse
import getpass
import json
from pathlib import Path
import sys
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch
from email.message import Message
from io import BytesIO

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.tools.gateway_adapter import GatewayAdapter, GatewayResult, SimulatedGateway
from test_bien_gateway_preflight_9_9c3b import (
    BASE, Gateway, NoRedirect, PreflightError, preflight, verify_sync, verify_snapshot,
)


class LocalTransport(Gateway):
    """Fixed loopback HTTP contract. Exactly one request per call."""
    def request(self, method, path, body=None):
        read = {('GET', '/api/health'), ('GET', '/api/mqtt/status'),
                ('GET', '/api/device/state'), ('POST', '/api/device/sync')}
        control = (method, path) == ('POST', '/api/device/control')
        if not ((method, path) in read and body is None or
                control and type(body) is dict and set(body) == {'state'}
                and type(body['state']) is str and body['state'] in ('ON', 'OFF')):
            raise PreflightError('Request not permitted')
        headers = {'Accept': 'application/json', 'Cache-Control': 'no-cache'}
        if path != '/api/health':
            headers['Authorization'] = 'Bearer ' + self.token
        payload = None
        if control:
            headers['Content-Type'] = 'application/json'
            payload = json.dumps(body).encode('ascii')
        elif method == 'POST':
            payload = b''
        req = urllib.request.Request(BASE + path, data=payload, headers=headers, method=method)
        try:
            # Gateway 4B can spend up to 5s on each of pre-sync and readback.
            with self.opener.open(req, timeout=15 if control else 8) as response:
                if response.status != 200 or response.headers.get_content_type() != 'application/json':
                    raise PreflightError('Unexpected response format')
                raw = response.read(16385)
                if len(raw) > 16384:
                    raise PreflightError('Response too large')
                data = json.loads(raw, object_pairs_hook=unique_object)
                if type(data) is not dict:
                    raise PreflightError('Expected JSON object')
                return data
        except urllib.error.HTTPError as exc:
            raise PreflightError(f'{path}: HTTP {exc.code}') from None
        except (ValueError, OSError) as exc:
            raise PreflightError(f'{path}: {type(exc).__name__}') from None


def unique_object(pairs):
    obj = {}
    for key, val in pairs:
        if key in obj:
            raise ValueError('Duplicate JSON key')
        obj[key] = val
    return obj


class ReadOnlyView:
    def __init__(self, transport):
        self.transport = transport
    def request(self, path):
        methods = {'/api/health': 'GET', '/api/mqtt/status': 'GET',
                   '/api/device/state': 'GET', '/api/device/sync': 'POST'}
        if path not in methods:
            raise PreflightError('Read-only endpoint required')
        return self.transport.request(methods[path], path)


def one_test(transport, target, confirm, emit=print):
    """Explicit human approval; no action by default. One target per process."""
    initial = preflight(ReadOnlyView(transport), emit)
    if target is None:
        emit('READ_ONLY_PASS | no control request')
        return True
    if target not in ('ON', 'OFF'):
        raise PreflightError('Invalid target')
    emit(f'Current controller state: {initial}; requested: {target}')
    if confirm(f'USB low-voltage LED ONLY; type LED {target} to continue: ') != f'LED {target}':
        emit('CANCELLED | no control request')
        return False
    adapter = GatewayAdapter(transport)
    result = adapter.set_state(target)
    emit(f'ADAPTER: {result.status} | state={result.state} | command_sent={result.command_sent}')
    if result.status not in ('STATE_CONFIRMED', 'ALREADY_IN_STATE'):
        emit('STOP | no retry | actual state may be unknown; inspect manually')
        return False
    try:
        verify_snapshot(transport.request('GET', '/api/device/state'), target)
    except Exception:
        emit('POSTCHECK_UNCONFIRMED | no retry | inspect controller and LED manually')
        return False
    emit(f'CONTROLLER_PASS | {target} | verify physical LED visually')
    return True


class Response(BytesIO):
    status = 200
    def __init__(self, raw=b'{"ok":true}', content_type='application/json'):
        super().__init__(raw)
        self.headers = Message()
        self.headers['Content-Type'] = content_type


class FakeTransport(SimulatedGateway):
    def request(self, method, path, body=None):
        if path == '/api/device/sync' and method == 'POST':
            self.calls.append((method, path, body))
            return {'state': self.state, 'state_source': 'sync_response',
                    'device_online': True, 'request_id': 'a'*32}
        if path == '/api/device/state' and method == 'GET':
            self.calls.append((method, path, body))
            return {'state': self.state, 'state_source': 'live_publish',
                    'device_online': True, 'broker_connected': True,
                    'subscriptions_ready': True, 'state_age_seconds': 0.2}
        return super().request(method, path, body)


class Tests(unittest.TestCase):
    def setUp(self):
        self.t = LocalTransport('a'*32)
        self.f = FakeTransport()
        self.messages = []
    def run_flow(self, target=None, answer='LED ON'):
        return one_test(self.f, target, lambda _: answer, self.messages.append)
    def test_read_only(self):
        self.assertTrue(self.run_flow())
        self.assertEqual(self.f.control_requests, 0)
    def test_cancel(self):
        self.assertFalse(self.run_flow('ON', 'yes'))
        self.assertEqual(self.f.control_requests, 0)
    def test_on(self):
        self.assertTrue(self.run_flow('ON'))
        self.assertEqual((self.f.state, self.f.commands, self.f.control_requests), ('ON',1,1))
    def test_off(self):
        self.f.state = 'ON'
        self.assertTrue(self.run_flow('OFF', 'LED OFF'))
        self.assertEqual((self.f.state,self.f.commands), ('OFF',1))
    def test_already(self):
        self.f.state = 'ON'
        self.assertTrue(self.run_flow('ON'))
        self.assertEqual(self.f.commands, 0)
    def test_lost_response(self):
        self.f.fault = 'lost_response'
        self.assertFalse(self.run_flow('ON'))
        self.assertEqual(self.f.control_requests, 1)
        self.assertEqual(self.f.state, 'ON')
    def test_offline(self):
        self.f.fault = 'offline'
        with self.assertRaises(PreflightError): self.run_flow('ON')
        self.assertEqual(self.f.control_requests, 0)
    def test_postcheck(self):
        original = self.f.request
        def request(method,path,body=None):
            result = original(method,path,body)
            if path == '/api/device/state' and self.f.control_requests:
                result['state_age_seconds'] = 99
            return result
        self.f.request = request
        self.assertFalse(self.run_flow('ON'))
        self.assertEqual(self.f.control_requests, 1)
    def test_http_contract(self):
        with patch.object(self.t.opener, 'open', return_value=Response()) as p:
            self.t.request('POST','/api/device/control',{'state':'ON'})
            req = p.call_args.args[0]
            self.assertEqual(req.full_url, BASE+'/api/device/control')
            self.assertEqual(req.get_method(), 'POST')
            self.assertEqual(json.loads(req.data), {'state':'ON'})
            self.assertEqual(req.get_header('Authorization'), 'Bearer '+'a'*32)
            self.assertEqual(p.call_args.kwargs['timeout'], 15)
            self.assertEqual(p.call_count, 1)
    def test_block_paths(self):
        with patch.object(self.t.opener,'open') as p:
            for m,path,body in [('GET','http://example.org',None),('GET','/api/device/control',None),('POST','/api/device/control',{'state':'TOGGLE'}),('POST','/api/device/control',{'state':'ON','extra':1})]:
                with self.assertRaises(PreflightError): self.t.request(m,path,body)
            p.assert_not_called()
    def test_http_error_no_retry(self):
        error = urllib.error.HTTPError(BASE,504,'timeout',None,None)
        with patch.object(self.t.opener,'open',side_effect=error) as p:
            with self.assertRaises(PreflightError): self.t.request('POST','/api/device/control',{'state':'ON'})
            p.assert_called_once()
    def test_duplicate_json(self):
        with patch.object(self.t.opener,'open',return_value=Response(b'{"state":"ON","state":"OFF"}')):
            with self.assertRaises(PreflightError): self.t.request('GET','/api/device/state')
    def test_redirect(self):
        self.assertIsNone(NoRedirect().redirect_request(None,None,302,None,None,'http://example.org'))
    def test_read_view_blocks_control(self):
        with self.assertRaises(PreflightError): ReadOnlyView(self.f).request('/api/device/control')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--target', choices=['ON','OFF'], help='One manual USB LED test; omit for read-only')
    args = parser.parse_args()
    if args.self_test:
        unittest.main(argv=[sys.argv[0]], verbosity=2)
        return
    try:
        token = getpass.getpass('Gateway token (not displayed): ')
        ok = one_test(LocalTransport(token), args.target, input)
        return 0 if ok else 1
    except (PreflightError, KeyboardInterrupt, EOFError) as exc:
        print('STOP:', str(exc) or 'Cancelled; inspect controller state before any new test')
        return 1


if __name__ == '__main__':
    sys.exit(main())
