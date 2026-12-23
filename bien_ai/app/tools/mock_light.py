"""9.9C.1: RAM-only tool simulator; no network, GPIO, or real device access."""
from dataclasses import dataclass
import time
import uuid


@dataclass(frozen=True)
class Result:
    status: str
    state: str | None = None
    revision: int | None = None


class MockLight:
    def __init__(self):
        self.state = 'OFF'
        self.revision = 0
        self.calls = 0
        self.mode = 'normal'

    def set_state(self, desired, request_id):
        self.calls += 1
        if self.mode == 'offline':
            raise ConnectionError('simulated disconnect')
        if self.mode == 'timeout':
            # Uncertain delivery: the state may have changed before ACK was lost.
            self._apply(desired)
            raise TimeoutError('simulated lost ACK')
        if self.mode == 'reject':
            return {'id': request_id, 'ok': False}
        self._apply(desired)
        return {'id': 'wrong-id' if self.mode == 'wrong_id' else request_id,
                'ok': True, 'state': ('OFF' if desired == 'ON' else 'ON')
                if self.mode == 'wrong_state' else self.state,
                'revision': self.revision}

    def _apply(self, desired):
        if self.state != desired:
            self.state = desired
            self.revision += 1


class PreviewToolSession:
    """One pending simulated action at a time; require explicit typed confirmation.
    A new utterance cancels pending action; no retries or replay on errors.
    Never use this module as authorization for a real device.
    """
    def __init__(self, classifier, device, clock=time.monotonic):
        self.classifier = classifier
        self.device = device
        self.clock = clock
        self.deadline = None
        self.pending = None
        self.blocked = False

    def start(self):
        self.pending = None
        self.deadline = self.clock() + 30
        # Starting a new conversation does not clear a device fault.

    def close(self):
        self.deadline = None
        self.pending = None

    def active(self):
        return self.deadline is not None and self.clock() < self.deadline

    def propose(self, text):
        self.pending = None
        if not self.active():
            self.close()
            return Result('SESSION_CLOSED')
        if self.blocked:
            return Result('SIM_FAULT_LATCHED')
        if not isinstance(text, str) or not text.strip() or len(text) > 600:
            return Result('CLARIFY')
        try:
            d = self.classifier.classify(text)
            label = d.intent
            if not self.active():
                self.close()
                return Result('SESSION_CLOSED')
            if label not in {'ON', 'OFF'}:
                if label not in {'CHAT', 'NO_ACTION', 'CLARIFY'}:
                    label = 'CLARIFY'
                self.deadline = self.clock() + 30
                return Result(label)
            # Model and V2 guard must agree; also rerun guard independently.
            from app.llm.bien_intent_v2 import guard_v2
            if (d.status != 'OK' or d.raw_intent != label or
                    guard_v2(text, d.raw_intent) != (label, 'OK')):
                return Result('CLARIFY')
        except Exception:
            return Result('CLARIFY')
        self.deadline = self.clock() + 30
        self.pending = (label, uuid.uuid4().hex, self.clock() + 10)
        return Result('PENDING_SIM_CONFIRM', label)

    def confirm(self, text):
        # Consume first: duplicate confirmations cannot trigger another call.
        pending, self.pending = self.pending, None
        if not self.active():
            self.close()
            return Result('SESSION_CLOSED')
        if self.blocked or pending is None:
            return Result('NO_PENDING')
        desired, request_id, expires = pending
        if self.clock() >= expires:
            return Result('CONFIRM_EXPIRED')
        if text != '/confirm':
            return Result('CANCELLED')
        try:
            ack = self.device.set_state(desired, request_id)
            if (not isinstance(ack, dict) or ack.get('id') != request_id or
                    ack.get('ok') is not True or ack.get('state') != desired or
                    type(ack.get('revision')) is not int or ack['revision'] < 0):
                raise ValueError('unconfirmed')
            if not self.active() or self.clock() >= expires:
                raise TimeoutError('late ACK')
        except Exception:
            self.blocked = True
            self.close()
            return Result('SIM_UNCONFIRMED')
        self.deadline = self.clock() + 30
        return Result('SIM_CONFIRMED', ack['state'], ack['revision'])
