"""9.9C.3A: single-turn RAM-only experiment. No physical device adapter."""
from app.llm.bien_intent_v2 import norm, guard_v2
from app.llm.bien_semantic_chat import SemanticPreviewChat
from app.tools.mock_light import MockLight
from app.tools.voice_mock import VoiceMockChat


class AutoMockChat(VoiceMockChat):
    def __init__(self, *args, **kwargs):
        self.baseline = None
        super().__init__(*args, **kwargs)

    def reset(self):
        self.baseline = None
        super().reset()

    def ask(self, question):
        try:
            return super().ask(question)
        finally:
            self.baseline = None
            self.tool.pending = None

    def _reply(self, question, answer, route):
        if route != 'semantic_control_preview':
            return super()._reply(question, answer, route)
        d = self.captured.last
        baseline = self.baseline
        self.baseline = None
        if (type(self.device) is not MockLight or self.tool.device is not self.device
                or not isinstance(baseline, str) or not baseline.strip()
                or norm(baseline) != norm(question)
                or d is None or guard_v2(baseline, d.raw_intent) != (d.intent, 'OK')):
            self.captured.last = None
            return self._tool_reply(question, 'Tôi nghe chưa rõ yêu cầu. Bạn vui lòng nói lại. Tôi chưa gửi lệnh giả lập.', 'ASR_DISAGREEMENT')
        self.cached.decision = d
        try:
            result = self.tool.propose(question)
            if result.status == 'PENDING_SIM_CONFIRM':
                # Internal authorization for RAM mock only; no user confirmation.
                result = self.tool.confirm('/confirm')
        finally:
            self.cached.decision = self.captured.last = None
            self.tool.pending = None
        self.last_tool_status = result.status
        if result.status == 'SIM_CONFIRMED':
            answer = f'Đèn giả lập đã xác nhận {"bật" if result.state == "ON" else "tắt"}.'
        elif result.status == 'SIM_UNCONFIRMED':
            answer = 'Không xác nhận được trạng thái đèn giả lập. Tôi không thử lại. Phiên kết thúc.'
        else:
            answer = 'Không gửi lệnh giả lập. Bạn vui lòng nói lại yêu cầu.'
        return SemanticPreviewChat._reply(self, question, answer, 'mock_tool')
