"""9.6: local wake-phrase preview; no training, recording files, LLM or IoT calls.
Requires test_qwen_asr_context.py beside this file and the existing ASR venv.
"""
import argparse
import re
import time
import unicodedata
import unittest
from collections import deque

from test_qwen_asr_context import (
    SAMPLE_RATE, MODEL_PATH, HOTWORDS, transcribe,
)

FRAME = 512
PRE_ROLL_FRAMES = 20  # 640 ms
MAX_FRAMES = 375      # 12 seconds including pre-roll
WAKE = re.compile(r'^\s*biển\s+ơi(?=$|[\s,.:;!?…])', re.IGNORECASE)


def wake_suffix(text):
    """None = not a wake prefix; empty string = name only."""
    if not isinstance(text, str):
        return None
    text = unicodedata.normalize('NFC', text)
    match = WAKE.match(text)
    if not match:
        return None
    return text[match.end():].lstrip(' ,.:;!?…\t\r\n').strip()


def comparable(text):
    return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFC', text).casefold()))


def preview(audio, infer):
    """Hotwords cannot initiate a wake on their own. No fuzzy substitutions."""
    a, t_a = infer(audio, None)
    suffix_a = wake_suffix(a)
    if suffix_a is None:
        return 'IGNORED', None, t_a
    b, t_b = infer(audio, HOTWORDS)
    suffix_b = wake_suffix(b)
    if suffix_b is None:
        return 'WAKE_DISAGREEMENT', None, t_a+t_b
    if comparable(suffix_a) != comparable(suffix_b):
        return 'WAKE_ONLY_SUFFIX_UNCERTAIN', None, t_a+t_b
    return 'WAKE_DETECTED', suffix_a, t_a+t_b


def capture(iterator, sd):
    """Capture one VAD-delimited utterance; close mic during inference.
    On overflow or excessively long speech discard entire utterance, not its tail.
    """
    import numpy as np
    import torch
    ring = deque(maxlen=PRE_ROLL_FRAMES)
    frames = None
    discard = False
    iterator.reset_states()
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype='float32', blocksize=FRAME) as stream:
        while True:
            raw, overflow = stream.read(FRAME)
            if overflow:
                # Stop instead of treating a damaged recording as a command.
                raise RuntimeError('Microphone overflow; restart test')
            x = np.asarray(raw, dtype=np.float32).reshape(-1).copy()
            if x.size != FRAME or not np.isfinite(x).all():
                raise RuntimeError('Invalid microphone frame')
            ring.append(x)
            event = iterator(torch.from_numpy(x), return_seconds=False) or {}
            if 'start' in event:
                frames = list(ring)
                discard = False
            elif frames is not None:
                frames.append(x)
            if frames is not None and len(frames) > MAX_FRAMES:
                discard = True
                frames = None  # release audio; wait for the actual end event
            if 'end' in event:
                if discard or frames is None:
                    return None
                audio = np.concatenate(frames)
                return audio


def main():
    import numpy as np
    import sounddevice as sd
    import torch
    from silero_vad import load_silero_vad, VADIterator, get_speech_timestamps
    from transformers import AutoProcessor, AutoModelForMultimodalLM
    torch.set_num_threads(6)
    print('Loading Silero VAD and Qwen ASR locally...')
    vad = load_silero_vad(onnx=False)
    iterator = VADIterator(vad, threshold=0.5, sampling_rate=SAMPLE_RATE,
                           min_silence_duration_ms=500, speech_pad_ms=200)
    processor = AutoProcessor.from_pretrained(str(MODEL_PATH), local_files_only=True)
    model = AutoModelForMultimodalLM.from_pretrained(
        str(MODEL_PATH), dtype=torch.float32, local_files_only=True,
    ).to('cpu').eval()
    def infer(audio, prompt):
        return transcribe(processor, model, audio, prompt)
    print('9.6 Wake preview | Ctrl+C: stop microphone and exit')
    print('No recordings saved. No LLM, TTS or device commands. Non-wake text is not printed.')
    counts = {}
    try:
        while True:
            print('\nSTANDBY | microphone listening', flush=True)
            audio = capture(iterator, sd)
            if audio is None:
                state = 'DISCARDED_LONG_AUDIO'
                print(state)
            else:
                print('PROCESSING | microphone closed; wait for STANDBY before next phrase', flush=True)
                # Recheck with the already tested min-speech gate; do not trim audio.
                started = time.perf_counter()
                spans = get_speech_timestamps(torch.from_numpy(audio), vad,
                    sampling_rate=SAMPLE_RATE, threshold=0.5,
                    min_speech_duration_ms=150, speech_pad_ms=200,
                    return_seconds=False)
                if not spans or float(np.max(np.abs(audio))) >= 0.99:
                    state = 'DISCARDED_AUDIO'
                    print(state)
                else:
                    state, suffix, elapsed = preview(audio, infer)
                    print(f'{state} | ASR: {elapsed:.2f}s | Total processing: {time.perf_counter()-started:.2f}s')
                    if state == 'WAKE_DETECTED':
                        print('Payload (preview only):', repr(suffix) if suffix else '(wake only)')
                    elif state == 'WAKE_ONLY_SUFFIX_UNCERTAIN':
                        print('Both recognize wake phrase; command text differs, not forwarded.')
                del audio
            counts[state] = counts.get(state, 0) + 1
    except KeyboardInterrupt:
        print('\nStopped.')
    finally:
        sd.stop()
        print('Summary:', counts)


class WakeTests(unittest.TestCase):
    def test_exact(self): self.assertEqual(wake_suffix('Biển ơi'), '')
    def test_suffix(self): self.assertEqual(wake_suffix('Biển ơi, bật đèn đi.'), 'bật đèn đi.')
    def test_case_unicode(self): self.assertEqual(wake_suffix(unicodedata.normalize('NFD','BIỂN ƠI!')), '')
    def test_not_prefix(self): self.assertIsNone(wake_suffix('Hôm nay tôi đi ra biển.'))
    def test_embedded(self): self.assertIsNone(wake_suffix('Nói Biển ơi rồi bật đèn'))
    def test_near_word(self): self.assertIsNone(wake_suffix('Biến ơi'))
    def test_not_boundary(self): self.assertIsNone(wake_suffix('Biển ơiii'))
    def test_hotwords_cannot_trigger(self):
        calls=[]
        def infer(_, prompt):
            calls.append(prompt)
            return ('Biến ơi' if prompt is None else 'Biển ơi', 0.1)
        self.assertEqual(preview(None, infer)[0], 'IGNORED')
        self.assertEqual(calls, [None])
    def test_agreement(self):
        def infer(_, prompt): return ('Biển ơi bật đèn đi' if prompt is None else 'Biển ơi, bật đèn đi.', 0.1)
        self.assertEqual(preview(None, infer)[:2], ('WAKE_DETECTED','bật đèn đi'))
    def test_negation_disagreement(self):
        def infer(_, prompt): return ('Biển ơi đừng bật đèn' if prompt is None else 'Biển ơi bật đèn', 0.1)
        self.assertEqual(preview(None, infer)[:2], ('WAKE_ONLY_SUFFIX_UNCERTAIN',None))
    def test_wake_disagreement(self):
        def infer(_, prompt): return ('Biển ơi' if prompt is None else 'Biển ai', 0.1)
        self.assertEqual(preview(None, infer)[:2], ('WAKE_DISAGREEMENT',None))

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--self-test', action='store_true')
    args = p.parse_args()
    if args.self_test:
        unittest.main(argv=['test_bien_wakeword.py'], verbosity=2)
    else:
        main()
