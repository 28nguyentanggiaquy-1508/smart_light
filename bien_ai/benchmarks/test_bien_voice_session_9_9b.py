"""9.9B: offline voice conversation with V2 semantic intent preview; no device control.
Run with .venv_asr. Optional --wake-preview is experimental.
TTS runs in the existing .venv_tts through a persistent JSON-lines child.
"""
import argparse
import json
import re
import subprocess
import sys
import time
import unicodedata
import unittest
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
FRAME = 512
RATE = 16000
PRE_ROLL = 32
MAX_FRAMES = 375
TIMEOUT = 30.0
END_PHRASES = {'kết thúc cuộc trò chuyện', 'thôi kết thúc cuộc trò chuyện',
               'thôi biển kết thúc cuộc trò chuyện', 'biển nghỉ đi',
               'thôi biển nghỉ đi', 'thôi nghỉ đi', 'dừng cuộc trò chuyện',
               'biển ơi kết thúc cuộc trò chuyện', 'biển ơi nghỉ đi', 'nghỉ đi'}


def normalized(text):
    return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFC', text).casefold()))


def end_requested(text):
    return normalized(text) in END_PHRASES


class EmptyMemory:
    """Shared voice interface must not expose the personal SQLite profile."""
    def list(self):
        return {}


class Session:
    def __init__(self, chat, clock=time.monotonic):
        self.chat = chat
        self.clock = clock
        self.deadline = None

    def start(self):
        self.chat.reset()
        self.touch()

    def touch(self):
        self.deadline = self.clock() + TIMEOUT

    def close(self):
        self.deadline = None
        self.chat.reset()

    def expired(self):
        return self.deadline is None or self.clock() >= self.deadline


def capture(iterator, sd, device=None, deadline=None):
    """Start deadline applies to waiting for speech; finish bounded utterance.
    Microphone is closed on every return, including timeout or invalid audio.
    Long speech closes the session rather than allowing a tail to become a command.
    """
    import numpy as np
    import torch
    ring = deque(maxlen=PRE_ROLL)
    frames = None
    iterator.reset_states()
    with sd.InputStream(samplerate=RATE, channels=1, dtype='float32',
                        blocksize=FRAME, device=device) as stream:
        while True:
            if frames is None and deadline is not None and time.monotonic() >= deadline:
                return 'TIMEOUT', None
            raw, overflow = stream.read(FRAME)
            if overflow:
                return 'INVALID', None
            x = np.asarray(raw, dtype=np.float32).reshape(-1).copy()
            if x.size != FRAME or not np.isfinite(x).all():
                return 'INVALID', None
            if frames is None and deadline is not None and time.monotonic() >= deadline:
                return 'TIMEOUT', None
            ring.append(x)
            event = iterator(torch.from_numpy(x), return_seconds=False) or {}
            if 'start' in event and frames is None:
                frames = list(ring)
            elif frames is not None:
                frames.append(x)
            if frames is not None and len(frames) > MAX_FRAMES:
                return 'TOO_LONG', None
            if 'end' in event:
                if frames is None:
                    return 'INVALID', None
                return 'SPEECH', np.concatenate(frames)


class TTS:
    def __init__(self):
        python = ROOT / '.venv_tts' / 'Scripts' / 'python.exe'
        self.child = subprocess.Popen([str(python), '-X', 'utf8', '-u', str(Path(__file__).resolve()), '--tts-worker'],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      encoding='utf-8', text=True, bufsize=1)
        try:
            self._response()
        except BaseException:
            self.close()
            raise

    def _response(self):
        line = self.child.stdout.readline()
        if not line:
            raise RuntimeError('TTS worker stopped')
        result = json.loads(line)
        if not result.get('ok'):
            raise RuntimeError('TTS worker error')
        return result

    def speak(self, text):
        self.child.stdin.write(json.dumps({'text': text}, ensure_ascii=False) + '\n')
        self.child.stdin.flush()
        return self._response()

    def close(self):
        if self.child.poll() is None:
            self.child.terminate()
            try:
                self.child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait()
        for pipe in (self.child.stdin, self.child.stdout):
            if pipe:
                pipe.close()


def tts_worker():
    import contextlib
    # Keep stdout reserved for the local protocol, not dependency diagnostics.
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from app.tts.bien_tts import BienTTS
            voice = BienTTS()
        print(json.dumps({'ok': True}), flush=True)
        for line in sys.stdin:
            try:
                text = json.loads(line)['text']
                if not isinstance(text, str) or not 0 < len(text) <= 1000:
                    raise ValueError('invalid text')
                with contextlib.redirect_stdout(sys.stderr):
                    metrics = voice.speak(text)
                print(json.dumps({'ok': True, 'metrics': metrics}), flush=True)
            except Exception:
                print(json.dumps({'ok': False}), flush=True)
                return
    except Exception:
        print(json.dumps({'ok': False}), flush=True)


def spoken_reply(chat, tts, text):
    print('Biển:', text, flush=True)
    result = tts.speak(text)  # blocking: microphone remains closed
    print('TTS:', result.get('metrics', {}), flush=True)
    # Leave a brief quiet gap after playback before reopening mic.
    time.sleep(0.25)


def handle_turn(session, tts, question):
    """No device APIs or memory writes; only existing text preview API."""
    question = question.strip()
    if not question or len(question) > 600:
        return 'RETRY'
    if end_requested(question):
        session.close()
        spoken_reply(session.chat, tts, 'Được, cuộc trò chuyện kết thúc tại đây.')
        return 'END'
    print('Bạn:', question, flush=True)
    started = time.perf_counter()
    try:
        answer = session.chat.ask(question)
    except Exception as exc:
        # Do not print request, headers, or key. No replay.
        session.close()
        print('LLM ERROR:', type(exc).__name__, flush=True)
        spoken_reply(session.chat, tts, 'Tôi chưa nhận được phản hồi hợp lệ. Phiên đã kết thúc.')
        return 'END'
    intent = getattr(session.chat, 'last_intent', None)
    if intent is not None:
        latency = getattr(session.chat, 'last_intent_latency', None)
        elapsed = f'{latency:.3f}s' if isinstance(latency, (float, int)) else 'n/a'
        print(f'Intent: {intent} | Status: {session.chat.last_intent_status} | Classifier: {elapsed}', flush=True)
    print(f'Route: {session.chat.last_route} | Chat: {time.perf_counter()-started:.2f}s', flush=True)
    spoken_reply(session.chat, tts, answer)
    session.touch()
    return 'CONTINUE'


def main(args):
    import numpy as np
    import sounddevice as sd
    import torch
    from silero_vad import load_silero_vad, VADIterator, get_speech_timestamps
    from test_qwen_asr_context import MODEL_PATH, HOTWORDS, transcribe
    from test_bien_wakeword_hotwords import audio_gate, classify, wake_suffix
    from test_bien_audio_enhancement import enhance
    from transformers import AutoProcessor, AutoModelForMultimodalLM
    from app.llm.bien_semantic_chat import SemanticPreviewChat
    torch.set_num_threads(6)
    print('Loading local VAD + ASR...', flush=True)
    vad = load_silero_vad(onnx=False)
    check = load_silero_vad(onnx=False)
    iterator = VADIterator(vad, threshold=0.5, sampling_rate=RATE,
                           min_silence_duration_ms=800, speech_pad_ms=200)
    def detect(audio):
        return get_speech_timestamps(torch.from_numpy(audio), check, sampling_rate=RATE,
              threshold=0.5, min_speech_duration_ms=150, speech_pad_ms=200, return_seconds=False)
    processor = AutoProcessor.from_pretrained(str(MODEL_PATH), local_files_only=True)
    model = AutoModelForMultimodalLM.from_pretrained(str(MODEL_PATH), dtype=torch.float32,
                       local_files_only=True).to('cpu').eval()
    chat = SemanticPreviewChat(ROOT, EmptyMemory())
    session = Session(chat)
    print('Loading TTS worker...', flush=True)
    tts = TTS()
    print('9.9B | hybrid semantic voice preview | no personal memory, audio files or device commands', flush=True)
    print('Ctrl+C: stop. Mic closed during inference and playback.', flush=True)
    print('Mode:', 'experimental wake preview' if args.wake_preview else 'manual start')
    try:
        while True:
            if args.wake_preview:
                print('STANDBY | call Biển ơi', flush=True)
                state, audio = capture(iterator, sd, args.device)
                if state != 'SPEECH':
                    print(state)
                    if state == 'INVALID': break
                    if state == 'TOO_LONG': break
                    continue
                reject, spans, _, _ = audio_gate(audio, detect)
                if reject:
                    print(reject); continue
                a, _ = transcribe(processor, model, audio, None)
                b, _ = transcribe(processor, model, audio, HOTWORDS)
                decision, _ = classify(a, b)
                del a, b, audio
                if decision not in {'WAKE_DETECTED', 'WAKE_DETECTED_HOTWORDS_ONLY', 'WAKE_ONLY_SUFFIX_UNCERTAIN'}:
                    print('IGNORED', flush=True); continue
                print(decision, '| wake only, suffix discarded', flush=True)
                # All inline wake commands are deliberately discarded for this prototype.
            else:
                cmd = input('\nEnter: mở phiên; q: thoát: ').strip().lower()
                if cmd == 'q': break
                if cmd: continue
            session.start()
            spoken_reply(chat, tts, 'Tôi đang lắng nghe bạn.')
            session.touch()
            while not session.expired():
                print('ACTIVE | microphone listening', flush=True)
                state, audio = capture(iterator, sd, args.device, session.deadline)
                if state == 'TIMEOUT':
                    print('SESSION_TIMEOUT', flush=True); break
                if state != 'SPEECH':
                    print(state, '| session closed; restart to continue', flush=True); return
                print('PROCESSING | microphone closed', flush=True)
                reject, spans, _, _ = audio_gate(audio, detect)
                if reject:
                    print(reject); continue
                if args.enhance:
                    audio, _ = enhance(audio, spans)
                # One ASR pass for conversation. No text can execute physical actions.
                question, elapsed = transcribe(processor, model, audio, HOTWORDS)
                del audio
                print(f'ASR: {elapsed:.2f}s', flush=True)
                # Strip repeated explicit wake prefix inside active session.
                suffix = wake_suffix(question)
                if suffix is not None:
                    question = suffix
                # Reject empty output and exact prompt echo observed on silence.
                if not question.strip() or normalized(question) in {normalized(HOTWORDS), normalized(HOTWORDS.split(':',1)[-1])}:
                    print('ASR_EMPTY_OR_PROMPT_ECHO', flush=True); continue
                result = handle_turn(session, tts, question)
                if result == 'END': break
            session.close()
            print('SESSION_CLOSED', flush=True)
    except (KeyboardInterrupt, EOFError):
        print('\nStopped.')
    finally:
        session.close()
        sd.stop()
        tts.close()


class Tests(unittest.TestCase):
    class Chat:
        def __init__(self): self.reset_count=0; self.questions=[]; self.last_route='local_fact'
        def reset(self): self.reset_count+=1
        def ask(self, q): self.questions.append(q); return 'Tôi tên là Biển.'
    def test_timeout(self):
        now=[10.0]; chat=self.Chat(); s=Session(chat,lambda:now[0]); s.start()
        self.assertFalse(s.expired()); now[0]=40.0; self.assertTrue(s.expired())
    def test_extend(self):
        now=[10.0]; s=Session(self.Chat(),lambda:now[0]); s.start(); now[0]=39; s.touch()
        self.assertEqual(s.deadline,69)
    def test_close(self):
        c=self.Chat(); s=Session(c); s.start(); s.close(); self.assertTrue(s.expired()); self.assertEqual(c.reset_count,2)
    def test_start_resets(self):
        c=self.Chat(); s=Session(c); s.start(); s.start(); self.assertEqual(c.reset_count,2)
    def test_end_exact(self): self.assertTrue(end_requested('Thôi, Biển, nghỉ đi!'))
    def test_end_after_wake_prefix(self): self.assertTrue(end_requested('Nghỉ đi.'))
    def test_end_not_quote(self): self.assertFalse(end_requested('Nếu tôi nói kết thúc cuộc trò chuyện thì sao?'))
    def test_end_does_not_call_chat(self):
        from unittest.mock import patch
        c=self.Chat(); s=Session(c); s.start()
        with patch(__name__+'.spoken_reply'):
            self.assertEqual(handle_turn(s,None,'Kết thúc cuộc trò chuyện.'),'END')
        self.assertEqual(c.questions,[]); self.assertTrue(s.expired())
    def test_turn(self):
        from unittest.mock import patch
        c=self.Chat(); s=Session(c); s.start()
        with patch(__name__+'.spoken_reply') as speak:
            self.assertEqual(handle_turn(s,None,'Bạn tên gì?'),'CONTINUE')
            speak.assert_called_once_with(c,None,'Tôi tên là Biển.')
        self.assertEqual(c.questions,['Bạn tên gì?'])
    def test_empty(self):
        c=self.Chat(); s=Session(c); s.start(); deadline=s.deadline
        self.assertEqual(handle_turn(s,None,'   '),'RETRY'); self.assertEqual(s.deadline,deadline); self.assertEqual(c.questions,[])
    def test_failure_closes(self):
        from unittest.mock import patch
        c=self.Chat(); s=Session(c); s.start()
        with patch.object(c,'ask',side_effect=OSError), patch(__name__+'.spoken_reply'):
            self.assertEqual(handle_turn(s,None,'Bạn tên gì?'),'END')
        self.assertTrue(s.expired())
    def test_no_private_memory(self): self.assertEqual(EmptyMemory().list(),{})


if __name__ == '__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--self-test',action='store_true')
    p.add_argument('--tts-worker',action='store_true',help=argparse.SUPPRESS)
    p.add_argument('--device',type=int)
    p.add_argument('--wake-preview',action='store_true')
    p.add_argument('--enhance',action='store_true')
    args=p.parse_args()
    if args.tts_worker: tts_worker()
    elif args.self_test: unittest.main(argv=[sys.argv[0]],verbosity=2)
    else: main(args)
