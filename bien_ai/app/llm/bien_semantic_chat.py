"""9.9B: voice semantic preview adapter. No device tools or persistent writes."""
from .bien_chat import BienChat, known_answer, preview_reply
from .bien_intent_v2 import BienIntentV2


class SemanticPreviewChat(BienChat):
    """Preserve local identity/history; route remaining turns through V2.

    Explicit preview replies never call device APIs. Shared voice entry point
    supplies EmptyMemory. This adapter is not an actuation authorization layer.
    """
    def __init__(self, root, store, opener=None, classifier=None):
        super().__init__(root, store, opener=opener)
        self.classifier = classifier if classifier is not None else BienIntentV2(root)
        self.last_intent = None
        self.last_intent_status = None
        self.last_intent_latency = None

    def reset(self):
        super().reset()
        self.last_route = None
        self.last_timings = {}
        self.last_intent = None
        self.last_intent_status = None
        self.last_intent_latency = None

    def _reply(self, question, answer, route):
        self.last_route = route
        self._remember_turn(question, answer)
        return answer

    def ask(self, question):
        if not isinstance(question, str) or not question.strip() or len(question.strip()) > 600:
            raise ValueError('Question must contain 1-600 characters.')
        question = question.strip()
        self.last_route = None
        self.last_timings = {}
        self.last_intent = None
        self.last_intent_status = None
        self.last_intent_latency = None
        # Exact local context/identity queries are not control instructions.
        old = preview_reply(question, self.history)
        if old is not None and old[1] == 'local_context':
            return self._reply(question, old[0], old[1])
        fact = known_answer(question, self.profile, self.identity, self.store.list())
        if fact is not None:
            return self._reply(question, fact, 'local_fact')
        # Never use the legacy control regex as a shortcut around V2.
        try:
            d = self.classifier.classify(question)
            label, status, latency = d.intent, d.status, d.latency
        except Exception:
            label, status, latency = 'CLARIFY', 'CLASSIFIER_ERROR', None
        if status in {'MODEL_ERROR', 'INVALID_INPUT', 'CLASSIFIER_ERROR'} or label not in {'ON','OFF','NO_ACTION','CHAT','CLARIFY'}:
            label = 'CLARIFY'
        # Defensive check even if a custom/injected classifier returns an invalid action.
        if label in {'ON', 'OFF'} and (status != 'OK' or getattr(d, 'raw_intent', None) != label):
            label, status = 'CLARIFY', 'ACTION_NOT_AGREED'
        self.last_intent, self.last_intent_status, self.last_intent_latency = label, status, latency
        if label in {'ON','OFF'}:
            verb = 'bật' if label == 'ON' else 'tắt'
            return self._reply(question, f'Tôi hiểu bạn muốn {verb} đèn. Đây là chế độ thử nghiệm, tôi chưa gửi lệnh.', 'semantic_control_preview')
        if label == 'NO_ACTION':
            return self._reply(question, 'Được, tôi sẽ không gửi lệnh điều khiển đèn.', 'semantic_no_action')
        if label == 'CLARIFY' or old is not None:
            # No fallback from a veto to legacy preview or to an action.
            return self._reply(question, 'Tôi chưa hiểu rõ yêu cầu. Bạn có thể nói lại cụ thể hơn không?', 'semantic_clarify')
        return super().ask(question)
