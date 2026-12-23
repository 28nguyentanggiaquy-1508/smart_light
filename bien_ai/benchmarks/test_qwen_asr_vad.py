"""9.4D: local Silero VAD gate + unchanged 9.4C ASR A/B.
Requires test_qwen_asr_context.py in the same directory. No audio is saved,
no automatic wake or device control. Self-test uses fake VAD/ASR only.
"""
import os
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'

import argparse
import time
import unittest
import numpy as np
from test_qwen_asr_context import (
    SAMPLE_RATE, DURATION, MODEL_PATH, HOTWORDS, audio_levels, transcribe,
)

THRESHOLD = 0.5
MIN_SPEECH_MS = 150
PAD_MS = 200


def gate(audio, detect):
    """Return validated speech spans in samples, fail closed on invalid data."""
    audio = np.asarray(audio, dtype=np.float32).reshape(-1)
    if not audio.size or not np.isfinite(audio).all():
        raise ValueError('Invalid audio')
    if not np.any(audio):
        return []
    spans = detect(audio)
    checked = []
    last_end = 0
    for item in spans:
        start, end = item['start'], item['end']
        if not isinstance(start, (int, np.integer)) or not isinstance(end, (int, np.integer)):
            raise ValueError('VAD must return sample indices')
        if not (0 <= last_end <= start < end <= audio.size):
            raise ValueError('Invalid speech span')
        checked.append((int(start), int(end)))
        last_end = end
    return checked


def evaluate(audio, detect, infer, index=1):
    started = time.perf_counter()
    spans = gate(audio, detect)
    vad_s = time.perf_counter() - started
    if not spans:
        return spans, vad_s, {}
    # Preserve the same complete recording as 9.4C. No trimming, gain changes,
    # or splitting here, so VAD is the only new variable.
    modes = [('A', None), ('B', HOTWORDS)]
    if index % 2 == 0:
        modes.reverse()
    outputs = {name: infer(audio, prompt) for name, prompt in modes}
    return spans, vad_s, outputs


class GateTests(unittest.TestCase):
    def setUp(self):
        self.audio = np.full(SAMPLE_RATE, 0.01, dtype=np.float32)
        self.calls = []

    def infer(self, audio, prompt):
        self.calls.append(prompt)
        self.assertTrue(np.array_equal(audio, self.audio))
        return 'fake transcript', 0.1

    def test_digital_silence(self):
        spans, _, outputs = evaluate(np.zeros(SAMPLE_RATE), lambda _: self.fail('VAD called'), self.infer)
        self.assertEqual((spans, outputs, self.calls), ([], {}, []))

    def test_no_speech(self):
        spans, _, outputs = evaluate(self.audio, lambda _: [], self.infer)
        self.assertEqual((spans, outputs, self.calls), ([], {}, []))

    def test_valid_speech(self):
        spans, _, outputs = evaluate(self.audio, lambda _: [{'start': 100, 'end': 9000}], self.infer)
        self.assertEqual(spans, [(100, 9000)])
        self.assertEqual(set(outputs), {'A', 'B'})
        self.assertEqual(self.calls, [None, HOTWORDS])

    def test_invalid_span(self):
        with self.assertRaises(ValueError):
            evaluate(self.audio, lambda _: [{'start': 0, 'end': SAMPLE_RATE+1}], self.infer)
        self.assertEqual(self.calls, [])

    def test_invalid_audio(self):
        with self.assertRaises(ValueError):
            evaluate(np.array([np.nan]), lambda _: [], self.infer)
        self.assertEqual(self.calls, [])

    def test_detector_failure(self):
        def broken(_):
            raise RuntimeError('VAD unavailable')
        with self.assertRaises(RuntimeError):
            evaluate(self.audio, broken, self.infer)
        self.assertEqual(self.calls, [])

    def test_alternating_order(self):
        evaluate(self.audio, lambda _: [{'start': 0, 'end': SAMPLE_RATE}], self.infer, 2)
        self.assertEqual(self.calls, [HOTWORDS, None])


def main():
    import sounddevice as sd
    import torch
    from silero_vad import load_silero_vad, get_speech_timestamps
    from transformers import AutoProcessor, AutoModelForMultimodalLM

    torch.set_num_threads(6)
    print('Loading bundled Silero VAD (CPU)...')
    vad = load_silero_vad(onnx=False)
    def detect(audio):
        return get_speech_timestamps(
            torch.from_numpy(audio), vad, sampling_rate=SAMPLE_RATE,
            threshold=THRESHOLD, min_speech_duration_ms=MIN_SPEECH_MS,
            speech_pad_ms=PAD_MS, return_seconds=False,
        )
    # Check actual detector before any microphone recording.
    if detect(np.zeros(SAMPLE_RATE, dtype=np.float32)):
        raise RuntimeError('VAD returned speech for digital silence')
    print('Loading Qwen ASR (local files only)...')
    processor = AutoProcessor.from_pretrained(str(MODEL_PATH), local_files_only=True)
    model = AutoModelForMultimodalLM.from_pretrained(
        str(MODEL_PATH), dtype=torch.float32, local_files_only=True,
    ).to('cpu').eval()
    def infer(audio, prompt):
        return transcribe(processor, model, audio, prompt)
    print(f'VAD threshold={THRESHOLD}, min speech={MIN_SPEECH_MS} ms, pad={PAD_MS} ms')
    print('Enter: thu âm 6 giây; q: thoát. Không lưu âm thanh, không điều khiển đèn.')
    index = blocked = forwarded = 0
    try:
        while True:
            cmd = input('\nSẵn sàng: ').strip().lower()
            if cmd == 'q':
                break
            if cmd:
                continue
            print('Đang thu âm...')
            audio = sd.rec(int(SAMPLE_RATE * DURATION), samplerate=SAMPLE_RATE,
                           channels=1, dtype='float32')
            sd.wait()
            audio = np.asarray(audio).reshape(-1)
            index += 1
            rms_db, peak = audio_levels(audio)
            print(f'Test {index} | RMS: {rms_db:.1f} dBFS | Peak: {peak:.3f}')
            if peak >= 0.99:
                print('WARNING: có khả năng clipping.')
            spans, vad_s, results = evaluate(audio, detect, infer, index)
            print(f'VAD latency: {vad_s*1000:.1f} ms')
            if not spans:
                blocked += 1
                print('VAD: NO_SPEECH | ASR: SKIPPED (0 requests)')
                continue
            forwarded += 1
            print('VAD: SPEECH | Spans (s):', [(round(a/SAMPLE_RATE, 3), round(b/SAMPLE_RATE, 3)) for a,b in spans])
            for name, label in [('A', 'baseline'), ('B', 'hotwords')]:
                text, seconds = results[name]
                print(f'{name} ({label}): {text!r}')
                print(f'Latency: {seconds:.2f}s | RTF: {seconds / DURATION:.3f}')
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        sd.stop()
        print(f'Completed clips: {blocked+forwarded} | Blocked: {blocked} | Passed to ASR: {forwarded}')
        print('No device actions. Manual semantic review required.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        unittest.main(argv=['test_qwen_asr_vad.py'], verbosity=2)
    else:
        main()
