"""9.9C.3B.1: local Gateway readback only. No control endpoint, no AI."""
import argparse
import getpass
import json
import re
import sys
import time
import unittest
import urllib.error
import urllib.request

BASE = 'http://127.0.0.1:8090'
PATHS = {'/api/health': 'GET', '/api/mqtt/status': 'GET',
         '/api/device/state': 'GET', '/api/device/sync': 'POST'}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class PreflightError(Exception):
    pass

def require(condition, reason):
    if not condition:
        raise PreflightError(reason)

class Gateway:
    def __init__(self, token):
        require(isinstance(token, str) and len(token) >= 32 and
                token.isascii() and all(33 <= ord(c) <= 126 for c in token),
                'Invalid token format')
        self.token = token
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect())

    def request(self, path):
        require(path in PATHS, 'Endpoint not permitted')
        headers = {'Accept': 'application/json', 'Cache-Control': 'no-cache'}
        if path != '/api/health':
            headers['Authorization'] = 'Bearer ' + self.token
        method = PATHS[path]
        req = urllib.request.Request(BASE + path, headers=headers,
                                     data=b'' if method == 'POST' else None,
                                     method=method)
        try:
            with self.opener.open(req, timeout=8) as response:
                require(response.status == 200, 'Unexpected HTTP status')
                require(response.headers.get_content_type() == 'application/json',
                        'Expected JSON')
                body = response.read(16385)
                require(len(body) <= 16384, 'Response too large')
                data = json.loads(body)
                require(isinstance(data, dict), 'Expected JSON object')
                return data
        except urllib.error.HTTPError as exc:
            raise PreflightError(f'{path}: HTTP {exc.code}') from None
        except (OSError, ValueError) as exc:
            raise PreflightError(f'{path}: {type(exc).__name__}') from None

def verify_health(data):
    require(data.get('status') == 'ok' and data.get('phase') == '4B'
            and data.get('control_enabled') is True, 'Gateway 4B contract mismatch')

def verify_broker(data):
    require(data.get('broker_connected') is True and
            data.get('subscriptions_ready') is True, 'MQTT broker not ready')

def verify_sync(data):
    require(isinstance(data.get('request_id'), str) and
            re.fullmatch('[0-9a-f]{32}', data['request_id']) is not None,
            'Invalid sync request ID')
    require(data.get('device_online') is True and
            data.get('state_source') == 'sync_response' and
            data.get('state') in ('ON', 'OFF'), 'No valid device readback')
    return data['state']

def verify_snapshot(data, target):
    verify_broker(data)
    age = data.get('state_age_seconds')
    require(data.get('device_online') is True and type(age) in (int, float)
            and 0 <= age <= 12 and data.get('state') == target
            and data.get('state_source') in ('sync_response', 'live_publish'),
            'Stale, missing or changed device state')


def preflight(gateway, emit=print):
    verify_health(gateway.request('/api/health'))
    emit('HEALTH: OK (4B)')
    verify_broker(gateway.request('/api/mqtt/status'))
    emit('MQTT: READY')
    start = time.perf_counter()
    result = gateway.request('/api/device/sync')
    state = verify_sync(result)
    emit(f'SYNC: {state} | {time.perf_counter()-start:.3f}s')
    verify_snapshot(gateway.request('/api/device/state'), state)
    emit('PREFLIGHT_PASS | fresh controller state | no actuation')
    return state


class FakeGateway:
    def __init__(self):
        self.calls = []
        self.responses = {
            '/api/health': {'status':'ok','phase':'4B','control_enabled':True},
            '/api/mqtt/status': {'broker_connected':True,'subscriptions_ready':True},
            '/api/device/sync': {'request_id':'a'*32,'device_online':True,'state_source':'sync_response','state':'OFF'},
            '/api/device/state': {'broker_connected':True,'subscriptions_ready':True,'device_online':True,'state_source':'sync_response','state':'OFF','state_age_seconds':0.1},
        }
    def request(self, path):
        self.calls.append(path)
        return self.responses[path]

class Tests(unittest.TestCase):
    def setUp(self):
        self.g = FakeGateway()
    def run_check(self):
        return preflight(self.g, lambda _: None)
    def test_success(self):
        self.assertEqual(self.run_check(), 'OFF')
        self.assertEqual(self.g.calls, ['/api/health','/api/mqtt/status','/api/device/sync','/api/device/state'])
    def test_on(self):
        self.g.responses['/api/device/sync']['state'] = 'ON'
        self.g.responses['/api/device/state']['state'] = 'ON'
        self.assertEqual(self.run_check(), 'ON')
    def test_health(self):
        self.g.responses['/api/health']['phase'] = 'unknown'
        with self.assertRaises(PreflightError): self.run_check()
        self.assertEqual(len(self.g.calls), 1)
    def test_broker(self):
        self.g.responses['/api/mqtt/status']['broker_connected'] = False
        with self.assertRaises(PreflightError): self.run_check()
        self.assertEqual(len(self.g.calls), 2)
    def test_bad_id(self):
        self.g.responses['/api/device/sync']['request_id'] = 'bad'
        with self.assertRaises(PreflightError): self.run_check()
    def test_offline(self):
        self.g.responses['/api/device/sync']['device_online'] = False
        with self.assertRaises(PreflightError): self.run_check()
    def test_stale(self):
        self.g.responses['/api/device/state']['state_age_seconds'] = 13
        with self.assertRaises(PreflightError): self.run_check()
    def test_state_changed(self):
        self.g.responses['/api/device/state']['state'] = 'ON'
        with self.assertRaises(PreflightError): self.run_check()
    def test_endpoint_blocked(self):
        with self.assertRaises(PreflightError): Gateway('a'*32).request('/api/device/control')
    def test_invalid_token(self):
        with self.assertRaises(PreflightError): Gateway('bad')
    def test_no_retry(self):
        self.g.responses['/api/device/sync']['state'] = 'UNKNOWN'
        with self.assertRaises(PreflightError): self.run_check()
        self.assertEqual(self.g.calls.count('/api/device/sync'), 1)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        unittest.main(argv=[sys.argv[0]], verbosity=2)
    else:
        try:
            token = getpass.getpass('Gateway token (not displayed): ')
            preflight(Gateway(token))
        except (PreflightError, KeyboardInterrupt, EOFError) as exc:
            print('PREFLIGHT_FAILED:', str(exc) or 'Cancelled')
            sys.exit(1)
