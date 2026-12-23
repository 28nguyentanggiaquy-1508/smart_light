"""Interactive simulated tool calling. Local Qwen only; no hardware."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.llm.bien_intent_v2 import BienIntentV2
from app.tools.mock_light import MockLight, PreviewToolSession


def main():
    device = MockLight()
    session = PreviewToolSession(BienIntentV2(ROOT), device)
    print('9.9C.1 | RAM ONLY | no real device calls')
    print('/start: open session; /end: close; /confirm: accept mock action; /cancel: cancel; /state: mock state')
    print('/fault normal|offline|timeout|reject|wrong_id|wrong_state; /reset: new mock; /quit: exit')
    session.start()
    try:
        while True:
            text = input('\nBạn: ').strip()
            if text == '/quit': break
            if text == '/start': session.start(); print('SESSION_ACTIVE'); continue
            if text == '/end': session.close(); print('SESSION_CLOSED'); continue
            if text == '/reset':
                session.close(); device = MockLight()
                session = PreviewToolSession(BienIntentV2(ROOT), device)
                session.start(); print('NEW MOCK | OFF'); continue
            if text == '/state':
                print(f'MOCK INTERNAL ONLY: {device.state} revision={device.revision} calls={device.calls}'); continue
            if text.startswith('/fault '):
                mode = text.split(maxsplit=1)[1]
                if mode in {'normal','offline','timeout','reject','wrong_id','wrong_state'}:
                    session.pending = None; device.mode = mode; print('MOCK MODE:', mode)
                else: print('INVALID MODE')
                continue
            if text in {'/confirm','/cancel'}:
                result = session.confirm(text)
            else:
                result = session.propose(text)
            print(result)
            if result.status == 'PENDING_SIM_CONFIRM':
                print('Mô phỏng yêu cầu:', result.state, '| nhập /confirm trong 10 giây hoặc /cancel')
            elif result.status == 'SIM_CONFIRMED':
                print('Đèn GIẢ LẬP đã xác nhận trạng thái:', result.state)
            elif result.status == 'SIM_UNCONFIRMED':
                print('Không xác nhận được trạng thái. Không thử lại. /reset để tạo thiết bị giả lập mới.')
            elif result.status == 'CHAT':
                print('Hội thoại ngoài phạm vi bài thử tool; không điều khiển.')
    except (KeyboardInterrupt, EOFError):
        print('\nStopped.')
    finally:
        session.close()

if __name__ == '__main__': main()
