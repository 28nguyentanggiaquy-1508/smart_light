"""Manual single-action USB LED voice integration. Read-only preview by default.
No wake preview for hardware, no recordings, no persistent personal memory.
"""
import argparse
import getpass
import time
from test_bien_voice_session_9_9b import (ROOT, RATE, EmptyMemory, Session, TTS,
    capture, normalized, spoken_reply, end_requested)
from test_bien_gateway_live_9_9c3b3 import LocalTransport, ReadOnlyView, preflight, verify_snapshot
from app.tools.voice_gateway import VoiceGatewayChat
from app.llm.bien_semantic_chat import SemanticPreviewChat


def main(args):
    import torch
    import sounddevice as sd
    from silero_vad import load_silero_vad, VADIterator, get_speech_timestamps
    from transformers import AutoProcessor, AutoModelForMultimodalLM
    from test_qwen_asr_context import MODEL_PATH, HOTWORDS, transcribe
    from test_bien_wakeword_hotwords import audio_gate
    transport = None
    if args.usb_led:
        print('USB low-voltage LED lab only. No mains loads. One action per manually armed session.')
        transport = LocalTransport(getpass.getpass('Gateway token (not displayed): '))
        preflight(ReadOnlyView(transport))
        chat = VoiceGatewayChat(ROOT, EmptyMemory(), transport, verify_snapshot)
    else:
        chat = SemanticPreviewChat(ROOT, EmptyMemory())
    torch.set_num_threads(6)
    print('Loading local VAD + ASR...', flush=True)
    vad = load_silero_vad(onnx=False)
    check = load_silero_vad(onnx=False)
    iterator = VADIterator(vad, threshold=.5, sampling_rate=RATE,
                           min_silence_duration_ms=800, speech_pad_ms=200)
    def detect(audio):
        return get_speech_timestamps(torch.from_numpy(audio), check, sampling_rate=RATE,
            threshold=.5, min_speech_duration_ms=150, speech_pad_ms=200, return_seconds=False)
    processor = AutoProcessor.from_pretrained(str(MODEL_PATH), local_files_only=True)
    model = AutoModelForMultimodalLM.from_pretrained(str(MODEL_PATH), dtype=torch.float32,
                 local_files_only=True).to('cpu').eval()
    session = Session(chat)
    tts = TTS()
    try:
        print('9.9C.3B.4 | '+('USB LED ONE ACTION LAB' if args.usb_led else 'PREVIEW ONLY | no Gateway requests'))
        while True:
            cmd = input('Type LED to arm one USB LED session; q to quit: ' if args.usb_led else 'Enter: open preview; q: quit: ').strip()
            if cmd.lower() == 'q': break
            if cmd != ('LED' if args.usb_led else ''): continue
            session.start()
            spoken_reply(chat, tts, 'Tôi đang lắng nghe bạn.')
            session.touch()
            if args.usb_led:
                chat.arm(session.deadline)
            while not session.expired():
                print('ACTIVE | microphone listening', flush=True)
                state, audio = capture(iterator, sd, args.device, session.deadline)
                if state != 'SPEECH':
                    print(state, '| session closed', flush=True)
                    break
                reject, spans, _, _ = audio_gate(audio, detect)
                if reject:
                    print(reject); continue
                print('PROCESSING | microphone closed', flush=True)
                a, ta = transcribe(processor, model, audio, None)
                b, tb = transcribe(processor, model, audio, HOTWORDS)
                del audio
                print(f'ASR A+B: {ta+tb:.2f}s | agreement={normalized(a)==normalized(b)}')
                if session.expired():
                    print('SESSION_TIMEOUT'); break
                if not b.strip() or len(b.strip()) > 600 or normalized(b) in {normalized(HOTWORDS), normalized(HOTWORDS.split(':',1)[-1])}:
                    print('ASR_EMPTY_OR_PROMPT_ECHO'); continue
                print('Bạn:', b)
                if end_requested(b):
                    spoken_reply(chat, tts, 'Được, cuộc trò chuyện kết thúc tại đây.'); break
                answer = chat.ask_pair(a,b) if args.usb_led else chat.ask(b)
                print('Intent:', chat.last_intent, '| Status:', chat.last_intent_status, '| Route:', chat.last_route)
                result = chat.last_result if args.usb_led else None
                if result is not None:
                    print(f'ADAPTER: {result.status} | state={result.state} | command_sent={result.command_sent}', flush=True)
                spoken_reply(chat, tts, answer)
                if args.usb_led and chat.used:
                    print('ONE_ACTION_COMPLETE | verify LED visually; session closed'); break
                # Fixed 30s live authorization; chat does not extend the armed window.
                if not args.usb_led: session.touch()
            session.close()
            print('SESSION_CLOSED')
            if args.usb_led and chat.fault:
                print('FAULT_LATCHED | stop; inspect controller before any new test'); break
    except (KeyboardInterrupt, EOFError):
        print('STOPPED | no replay; inspect controller if interrupted during request')
    except Exception as exc:
        print('STOP |', type(exc).__name__, '| no retry; inspect controller before further tests')
    finally:
        session.close()
        sd.stop()
        tts.close()

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--usb-led', action='store_true')
    p.add_argument('--device', type=int)
    main(p.parse_args())
