"""9.9C.3B.4: one explicitly armed USB-LED lab action per manual session.
No wake-based authorization, arbitrary tools, persistent token, or retry.
"""
import time
from app.llm.bien_semantic_chat import SemanticPreviewChat
from app.llm.bien_intent_v2 import norm, guard_v2
from app.tools.gateway_adapter import GatewayAdapter, GatewayResult


class SessionTransport:
    def __init__(self, transport, permitted):
        self.transport = transport
        self.permitted = permitted

    def request(self, method, path, body=None):
        if not self.permitted():
            raise RuntimeError('Session no longer authorized')
        return self.transport.request(method, path, body)


class VoiceGatewayChat(SemanticPreviewChat):
    def __init__(self, root, store, transport, verify_snapshot, classifier=None,
                 opener=None, clock=time.monotonic):
        self.clock = clock
        self.transport = transport
        self.verify_snapshot = verify_snapshot
        self.deadline = None
        self.armed = False
        self.used = False
        self.fault = False
        self.baseline = None
        self.last_result = None
        self.adapter = GatewayAdapter(SessionTransport(transport, self._permitted))
        super().__init__(root, store, opener=opener, classifier=classifier)

    def reset(self):
        super().reset()
        self.deadline = None
        self.armed = self.used = False
        self.baseline = self.last_result = None
        # Fault latch survives every session reset.

    def arm(self, deadline):
        if self.fault or self.adapter.blocked or self.used or self.armed:
            raise RuntimeError('Cannot arm session')
        self.deadline = deadline
        self.armed = True

    def _permitted(self):
        return (self.armed and not self.fault and self.deadline is not None
                and self.clock() < self.deadline)

    def ask_pair(self, baseline, question):
        self.baseline = baseline
        try:
            return self.ask(question)
        finally:
            self.baseline = None

    def ask(self, question):
        self.last_result = None
        if not self._permitted() or self.used:
            return self._reply(question, 'Phiên thử nghiệm không còn được phép điều khiển.', 'gateway_disarmed')
        return super().ask(question)

    def _reply(self, question, answer, route):
        if route != 'semantic_control_preview':
            return super()._reply(question, answer, route)
        baseline, self.baseline = self.baseline, None
        target = self.last_intent
        if (not self._permitted() or self.used or not isinstance(baseline, str)
                or not baseline.strip() or norm(baseline) != norm(question)
                or target not in ('ON', 'OFF') or self.last_intent_status != 'OK'
                or guard_v2(baseline, target) != (target, 'OK')
                or guard_v2(question, target) != (target, 'OK')):
            return super()._reply(question, 'Tôi nghe chưa rõ yêu cầu. Tôi chưa gửi lệnh.', 'gateway_veto')
        self.used = True  # consume the one-action allowance BEFORE I/O
        result = self.adapter.set_state(target)
        if result.status in ('STATE_CONFIRMED', 'ALREADY_IN_STATE'):
            try:
                self.verify_snapshot(self.transport.request('GET', '/api/device/state'), target)
            except Exception:
                result = GatewayResult('POSTCHECK_UNCONFIRMED')
        self.last_result = result
        self.armed = False
        if result.status in ('STATE_CONFIRMED', 'ALREADY_IN_STATE'):
            verb = 'bật' if target == 'ON' else 'tắt'
            answer = (f'Bộ điều khiển đã ở trạng thái {verb}.' if result.status == 'ALREADY_IN_STATE'
                      else f'Bộ điều khiển đã xác nhận {verb} đèn.')
        else:
            self.fault = True
            answer = 'Không xác nhận được trạng thái. Tôi không thử lại. Phiên kết thúc.'
        return super()._reply(question, answer, 'gateway_tool')
