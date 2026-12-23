"""9.9C.2: spoken confirmation for RAM-only mock, never a real device adapter."""
import time
from app.llm.bien_intent_v2 import BienIntentV2, norm
from app.llm.bien_semantic_chat import SemanticPreviewChat
from app.tools.mock_light import MockLight, PreviewToolSession


class CapturedClassifier:
    def __init__(self, classifier):
        self.source = classifier
        self.last = None

    def classify(self, text):
        self.last = None
        self.last = self.source.classify(text)
        return self.last


class CachedDecision:
    def __init__(self):
        self.decision = None

    def classify(self, text):
        return self.decision


class VoiceMockChat(SemanticPreviewChat):
    def __init__(self, root, store, opener=None, classifier=None, clock=time.monotonic, fault='normal'):
        self.captured = CapturedClassifier(classifier if classifier is not None else BienIntentV2(root))
        self.cached = CachedDecision()
        self.device = MockLight()
        self.device.mode = fault
        self.tool = PreviewToolSession(self.cached, self.device, clock)
        self.last_tool_status = None
        super().__init__(root, store, opener=opener, classifier=self.captured)

    def reset(self):
        self.tool.close()
        self.cached.decision = self.captured.last = None
        self.last_tool_status = None
        super().reset()

    def start_tool(self):
        self.tool.start()

    def sync_deadline(self, deadline):
        if self.tool.deadline is not None and not self.tool.blocked:
            self.tool.deadline = deadline

    def _tool_reply(self, question, answer, status):
        self.last_tool_status = status
        self.last_intent = self.last_intent_status = self.last_intent_latency = None
        return super()._reply(question, answer, 'mock_tool')

    def ask(self, question):
        question = question.strip()
        if not question or len(question) > 600:
            self.tool.pending = None
            raise ValueError('invalid question')
        self.last_tool_status = None
        if not self.tool.active():
            self.tool.close()
            return self._tool_reply(question, 'Phiên đã hết hạn. Không gửi lệnh giả lập.', 'SESSION_CLOSED')
        q = norm(question)
        if self.tool.pending is not None:
            desired = self.tool.pending[0]
            expected = 'xác nhận bật đèn' if desired == 'ON' else 'xác nhận tắt đèn'
            # Every subsequent utterance consumes the pending action. No generic yes.
            matched = q == expected and not any(c in question for c in '"“”«»‘’?')
            result = self.tool.confirm('/confirm' if matched else '/cancel')
            if result.status == 'SIM_CONFIRMED':
                verb = 'bật' if result.state == 'ON' else 'tắt'
                reply = f'Đèn giả lập đã xác nhận {verb}. '
            elif result.status == 'SIM_UNCONFIRMED':
                reply = 'Không xác nhận được trạng thái đèn giả lập. Tôi không thử lại. Phiên kết thúc.'
            elif result.status == 'CONFIRM_EXPIRED':
                reply = 'Yêu cầu giả lập đã hết hạn. Không gửi lệnh.'
            else:
                reply = 'Đã hủy yêu cầu giả lập. Không gửi lệnh.'
            return self._tool_reply(question, reply.strip(), result.status)
        if q.startswith('xác nhận') or q in {'hủy', 'huỷ', 'hủy yêu cầu', 'huỷ yêu cầu'}:
            return self._tool_reply(question, 'Không có yêu cầu giả lập đang chờ.', 'NO_PENDING')
        if q == 'trạng thái đèn giả lập':
            if self.tool.blocked:
                return self._tool_reply(question, 'Trạng thái chưa được xác nhận. Khởi động lại bài thử.', 'SIM_FAULT_LATCHED')
            return self._tool_reply(question, f'Đèn giả lập đang {"bật" if self.device.state == "ON" else "tắt"}.', 'MOCK_STATE')
        self.captured.last = None
        return super().ask(question)

    def _reply(self, question, answer, route):
        if route != 'semantic_control_preview':
            return super()._reply(question, answer, route)
        # Reuse the exact decision of the current turn; no second LLM request.
        self.cached.decision = self.captured.last
        try:
            result = self.tool.propose(question)
        finally:
            self.cached.decision = self.captured.last = None
        self.last_tool_status = result.status
        if result.status == 'PENDING_SIM_CONFIRM':
            verb = 'bật' if result.state == 'ON' else 'tắt'
            answer = f'Để thử đèn giả lập, hãy nói xác nhận {verb} đèn.'
        else:
            answer = 'Không tạo được yêu cầu giả lập. Không gửi lệnh.'
        return super()._reply(question, answer, 'mock_tool')
