"""9.6C: hotwords-first wake preview; no training, recording files, LLM or IoT calls.
Requires test_qwen_asr_context.py beside this file and the existing ASR venv.
"""
import argparse
import re
import time
import unicodedata
import unittest
from collections import deque

from test_qwen_asr_context import (
    SAMPLE_RATE, MODEL_PATH, HOTWORDS, transcribe, audio_levels,
)

FRAME = 512
PRE_ROLL_FRAMES = 32  # 1024 ms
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


def classify(a, b):
    """Exact hotwords prefix may wake the preview, never authorize control.
    Only agreed suffixes are returned as verified preview text.
    """
    suffix_a, suffix_b = wake_suffix(a), wake_suffix(b)
    if suffix_b is None:
        return ('WAKE_DISAGREEMENT' if suffix_a is not None else 'IGNORED'), None
    if suffix_a is None:
        return 'WAKE_DETECTED_HOTWORDS_ONLY', None
    if comparable(suffix_a) != comparable(suffix_b):
        return 'WAKE_ONLY_SUFFIX_UNCERTAIN', None
    return 'WAKE_DETECTED', suffix_a


def preview(audio, infer, show_transcripts=False):
    a, t_a = infer(audio, None)
    b, t_b = infer(audio, HOTWORDS)
    if show_transcripts:
        print('A (baseline):', repr(a))
        print('B (hotwords):', repr(b))
    state, suffix = classify(a, b)
    return state, suffix, t_a + t_b


def audio_gate(audio, detect):
    """Report exact rejection cause; never forward clipped/no-speech audio."""
    import numpy as np
    x = np.asarray(audio, dtype=np.float32).reshape(-1)
    if not x.size or not np.isfinite(x).all():
        return 'DISCARDED_INVALID_AUDIO', [], None, None
    rms, peak = audio_levels(x)
    if peak >= 0.99:
        return 'DISCARDED_NEAR_CLIPPING', [], rms, peak
    spans = detect(x)
    if not spans:
        return 'DISCARDED_NO_SPEECH_RECHECK', [], rms, peak
    return None, spans, rms, peak


def capture(iterator, sd, device=None):
    """Capture one VAD-delimited utterance; close mic during inference.
    On overflow or excessively long speech discard entire utterance, not its tail.
    """
    import numpy as np
    import torch
    ring = deque(maxlen=PRE_ROLL_FRAMES)
    frames = None
    discard = False
    iterator.reset_states()
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype='float32', blocksize=FRAME, device=device) as stream:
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


def main(args):
    import numpy as np
    import sounddevice as sd
    import torch
    from silero_vad import load_silero_vad, VADIterator, get_speech_timestamps
    from transformers import AutoProcessor, AutoModelForMultimodalLM
    torch.set_num_threads(6)
    print('Loading Silero VAD and Qwen ASR locally...')
    vad = load_silero_vad(onnx=False)
    # Separate recurrent state for streaming and offline recheck.
    vad_recheck = load_silero_vad(onnx=False)
    iterator = VADIterator(vad, threshold=0.5, sampling_rate=SAMPLE_RATE,
                           min_silence_duration_ms=800, speech_pad_ms=200)
    def detect(audio):
        return get_speech_timestamps(torch.from_numpy(audio), vad_recheck,
            sampling_rate=SAMPLE_RATE, threshold=0.5,
            min_speech_duration_ms=150, speech_pad_ms=200,
            return_seconds=False)
    processor = AutoProcessor.from_pretrained(str(MODEL_PATH), local_files_only=True)
    model = AutoModelForMultimodalLM.from_pretrained(
        str(MODEL_PATH), dtype=torch.float32, local_files_only=True,
    ).to('cpu').eval()
    def infer(audio, prompt):
        return transcribe(processor, model, audio, prompt)
    print('9.6C Hotwords-first wake preview | Ctrl+C: stop microphone and exit')
    print('Input:', sd.query_devices(args.device, 'input')['name'])
    print('No recordings saved. No LLM, TTS or device commands.')
    print('Transcript display:', 'ON - use only deliberate test phrases' if args.show_transcripts else 'OFF')
    counts = {}
    try:
        while True:
            print('\nSTANDBY | microphone listening', flush=True)
            audio = capture(iterator, sd, args.device)
            if audio is None:
                state = 'DISCARDED_LONG_AUDIO'
                print(state)
            else:
                print('PROCESSING | microphone closed; wait for STANDBY before next phrase', flush=True)
                started = time.perf_counter()
                state, spans, rms, peak = audio_gate(audio, detect)
                if rms is not None:
                    print(f'Audio: {len(audio)/SAMPLE_RATE:.3f}s | RMS: {rms:.1f} dBFS | Peak: {peak:.4f}')
                if state is not None:
                    print(state, '| ASR: SKIPPED')
                else:
                    print('VAD recheck spans (s):', [(round(x['start']/SAMPLE_RATE,3), round(x['end']/SAMPLE_RATE,3)) for x in spans])
                    state, suffix, elapsed = preview(audio, infer, args.show_transcripts)
                    print(f'{state} | ASR: {elapsed:.2f}s | Total processing: {time.perf_counter()-started:.2f}s')
                    if state == 'WAKE_DETECTED':
                        print('Payload (preview only):', repr(suffix) if suffix else '(wake only)')
                    elif state == 'WAKE_ONLY_SUFFIX_UNCERTAIN':
                        print('Wake preview accepted; command text differs, say request again later.')
                    elif state == 'WAKE_DETECTED_HOTWORDS_ONLY':
                        print('Wake preview accepted via hotwords; suffix unverified, not forwarded.')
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
    def test_hotwords_can_wake_preview_only(self):
        calls=[]
        def infer(_, prompt):
            calls.append(prompt)
            return ('Biến ơi' if prompt is None else 'Biển ơi', 0.1)
        self.assertEqual(preview(None, infer)[:2], ('WAKE_DETECTED_HOTWORDS_ONLY', None))
        self.assertEqual(calls, [None, HOTWORDS])
    def test_agreement(self):
        def infer(_, prompt): return ('Biển ơi bật đèn đi' if prompt is None else 'Biển ơi, bật đèn đi.', 0.1)
        self.assertEqual(preview(None, infer)[:2], ('WAKE_DETECTED','bật đèn đi'))
    def test_negation_disagreement(self):
        def infer(_, prompt): return ('Biển ơi đừng bật đèn' if prompt is None else 'Biển ơi bật đèn', 0.1)
        self.assertEqual(preview(None, infer)[:2], ('WAKE_ONLY_SUFFIX_UNCERTAIN',None))
    def test_wake_disagreement(self):
        def infer(_, prompt): return ('Biển ơi' if prompt is None else 'Biển ai', 0.1)
        self.assertEqual(preview(None, infer)[:2], ('WAKE_DISAGREEMENT',None))

    def test_both_nonwake(self):
        self.assertEqual(classify('Bật đèn', 'Bật đèn'), ('IGNORED', None))
    def test_hotword_false_positive_limitation(self):
        # A biased transcript can still falsely wake this preview. Never return a command.
        self.assertEqual(classify('Bên ngoài', 'Biển ơi'), ('WAKE_DETECTED_HOTWORDS_ONLY', None))
    def test_gate_invalid(self):
        self.assertEqual(audio_gate([float('nan')], lambda _: self.fail('VAD called'))[0], 'DISCARDED_INVALID_AUDIO')
    def test_gate_near_clip(self):
        self.assertEqual(audio_gate([0.995], lambda _: self.fail('VAD called'))[0], 'DISCARDED_NEAR_CLIPPING')
    def test_gate_no_speech(self):
        self.assertEqual(audio_gate([0.001], lambda _: [])[0], 'DISCARDED_NO_SPEECH_RECHECK')
    def test_gate_valid(self):
        spans = [{'start': 0, 'end': 100}]
        state, out, rms, peak = audio_gate([0.02]*100, lambda _: spans)
        self.assertIsNone(state)
        self.assertEqual(out, spans)
        self.assertAlmostEqual(peak, 0.02)

    def test_hotwords_only_suffix_not_forwarded(self):
        self.assertEqual(classify('Bí ngời tắt đèn đi', 'Biển ơi tắt đèn đi'),
                         ('WAKE_DETECTED_HOTWORDS_ONLY', None))
    def test_near_phrase_not_accepted(self):
        for phrase in ('Biển ai bật đèn', 'Biến ơi', 'Bên ngoài', 'Biển ơiii'):
            self.assertEqual(classify(phrase, phrase), ('IGNORED', None))
    def test_embedded_phrase_not_accepted(self):
        self.assertEqual(classify('Nói Biển ơi', 'Nói Biển ơi'), ('IGNORED', None))
    def test_no_speech_prevents_inference(self):
        # Gate remains a prerequisite in the main loop, even with relaxed wake policy.
        self.assertEqual(audio_gate([0.0]*512, lambda _: [])[0], 'DISCARDED_NO_SPEECH_RECHECK')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--self-test', action='store_true')
    p.add_argument('--show-transcripts', action='store_true', help='Display local A/B test text; do not use for ambient conversations.')
    p.add_argument('--list-devices', action='store_true')
    p.add_argument('--device', type=int, default=None, help='Optional sounddevice input device index.')
    args = p.parse_args()
    if args.self_test:
        unittest.main(argv=['test_bien_wakeword_hotwords.py'], verbosity=2)
    elif args.list_devices:
        import sounddevice as sd
        print(sd.query_devices())
    else:
        main(args)
