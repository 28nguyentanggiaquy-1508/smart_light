"""Gateway 4B contract adapter, transport injected. No real HTTP transport supplied.
This development module is not authorization to control hardware.
"""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class GatewayResult:
    status: str
    state: str | None = None
    request_id: str | None = None
    command_sent: bool | None = None


class GatewayAdapter:
    def __init__(self, transport):
        self._transport = transport
        self.blocked = False

    def set_state(self, target):
        # No arbitrary URLs, raw payloads or LLM-generated tool names.
        if self.blocked:
            return GatewayResult('FAULT_LATCHED')
        if type(target) is not str or target not in ('ON', 'OFF'):
            return GatewayResult('INVALID_TARGET')
        try:
            health = self._transport.request('GET', '/api/health')
            if not isinstance(health, dict) or not (
                health.get('status') == 'ok' and health.get('phase') == '4B'
                and health.get('control_enabled') is True
            ):
                raise ValueError('health mismatch')
            broker = self._transport.request('GET', '/api/mqtt/status')
            if not isinstance(broker, dict) or not (
                broker.get('broker_connected') is True and
                broker.get('subscriptions_ready') is True
            ):
                raise ValueError('broker not ready')
        except Exception:
            self.blocked = True
            return GatewayResult('NOT_SENT')
        try:
            # Gateway 4B already does fresh pre-sync, command, then readback.
            # Exactly one control request; never retry on ambiguity.
            response = self._transport.request('POST', '/api/device/control', {'state': target})
            return validate_control(response, target)
        except Exception:
            self.blocked = True
            return GatewayResult('UNCONFIRMED')


def validate_control(data, target):
    if target not in ('ON', 'OFF') or not isinstance(data, dict):
        raise ValueError('bad response')
    rid = data.get('request_id')
    if (not isinstance(rid, str) or re.fullmatch(r'[0-9a-f]{32}', rid) is None
            or data.get('device_online') is not True
            or data.get('state_source') != 'sync_response'
            or data.get('state') != target or data.get('requested_state') != target):
        raise ValueError('unconfirmed state')
    result, sent = data.get('result'), data.get('command_sent')
    if result == 'state_confirmed' and sent is True:
        return GatewayResult('STATE_CONFIRMED', target, rid, True)
    if result == 'already_in_state' and sent is False:
        return GatewayResult('ALREADY_IN_STATE', target, rid, False)
    raise ValueError('inconsistent confirmation')


class SimulatedGateway:
    """Pure RAM transport mirroring the relevant Gateway 4B response fields."""
    def __init__(self, fault='normal'):
        self.fault = fault
        self.state = 'OFF'
        self.calls = []
        self.commands = 0
        self.control_requests = 0

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == 'GET' and path == '/api/health' and body is None:
            return {'status': 'ok', 'phase': 'other' if self.fault == 'wrong_phase' else '4B',
                    'control_enabled': True}
        if method == 'GET' and path == '/api/mqtt/status' and body is None:
            return {'broker_connected': self.fault != 'offline', 'subscriptions_ready': True}
        if (method != 'POST' or path != '/api/device/control' or not isinstance(body, dict)
                or set(body) != {'state'} or body['state'] not in ('ON', 'OFF')):
            raise ValueError('unexpected request')
        self.control_requests += 1
        if self.fault == 'busy':
            raise RuntimeError('HTTP 409')
        if self.fault == 'pre_sync_timeout':
            raise TimeoutError('HTTP 504 before command')
        target = body['state']
        changed = target != self.state
        if changed:
            self.commands += 1
            self.state = target
        if self.fault == 'lost_response':
            raise TimeoutError('response lost after possible command')
        data = {'request_id': f'{self.control_requests:032x}', 'state': self.state,
                'device_online': True, 'state_source': 'sync_response',
                'requested_state': target, 'result': 'state_confirmed' if changed else 'already_in_state',
                'command_sent': changed}
        if self.fault == 'bad_id': data['request_id'] = 'invalid'
        if self.fault == 'wrong_state': data['state'] = 'OFF' if target == 'ON' else 'ON'
        if self.fault == 'stale': data['state_source'] = 'live_publish'
        if self.fault == 'bad_boolean': data['command_sent'] = int(changed)
        if self.fault == 'bad_requested': data['requested_state'] = 'OFF' if target == 'ON' else 'ON'
        return data
