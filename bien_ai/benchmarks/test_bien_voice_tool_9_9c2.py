"""9.9C.2 voice tool benchmark. Only the RAM mock can be changed."""
import argparse
import sys
import time
from test_bien_voice_session_9_9b import (ROOT, RATE, EmptyMemory, Session as BaseSession,
    TTS, capture, normalized, spoken_reply, handle_turn, end_requested)

class Session(BaseSession):
    def start(self):
        super().start()
        self.chat.start_tool()
        self.chat.sync_deadline(self.deadline)

    def touch(self):
        super().touch()
        self.chat.sync_deadline(self.deadline)


def handle_mock_turn(session, tts, question):
    # No turn may execute after the current session expires.
    if session.expired():
        session.close()
        return 'END'
    if not question.strip() or len(question.strip()) > 600:
        session.chat.tool.pending = None
        return 'RETRY'
    result = handle_turn(session, tts, question)
    chat = session.chat
    if chat.last_tool_status is not None:
        print('Tool:', chat.last_tool_status, flush=True)
        print(f'MOCK INTERNAL ONLY: {chat.device.state} revision={chat.device.revision} calls={chat.device.calls}', flush=True)
    if chat.tool.blocked or chat.last_tool_status == 'SESSION_CLOSED':
        session.close()
        return 'END'
    return result

def main(args):
    import numpy as np
    import sounddevice as sd
    import torch
    from silero_vad import load_silero_vad, VADIterator, get_speech_timestamps
    from test_qwen_asr_context import MODEL_PATH, HOTWORDS, transcribe
    from test_bien_wakeword_hotwords import audio_gate, classify, wake_suffix
    from test_bien_audio_enhancement import enhance
    from transformers import AutoProcessor, AutoModelForMultimodalLM
    from app.tools.voice_mock import VoiceMockChat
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
    chat = VoiceMockChat(ROOT, EmptyMemory(), fault=args.fault)
    session = Session(chat)
    print('Loading TTS worker...', flush=True)
    tts = TTS()
    print('9.9C.2 | RAM-only voice mock | no personal memory, audio files or real device commands', flush=True)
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
                    chat.tool.pending = None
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
                    chat.tool.pending = None
                    print('ASR_EMPTY_OR_PROMPT_ECHO', flush=True); continue
                result = handle_mock_turn(session, tts, question)
                if result == 'END': break
            session.close()
            print('SESSION_CLOSED', flush=True)
            if chat.tool.blocked:
                print('SIM_FAULT_LATCHED | restart benchmark to reset mock', flush=True); break
    except (KeyboardInterrupt, EOFError):
        print('\nStopped.')
    finally:
        session.close()
        sd.stop()
        tts.close()

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--device', type=int)
    p.add_argument('--wake-preview', action='store_true')
    p.add_argument('--enhance', action='store_true')
    p.add_argument('--fault', choices=['normal','offline','timeout','reject','wrong_id','wrong_state'], default='normal')
    args = p.parse_args()
    main(args)
