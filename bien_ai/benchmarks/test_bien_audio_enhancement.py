"""9.7A: paired raw/trim+gain diagnostic. No audio files, LLM or IoT calls.
Requires the existing 9.6C and 9.4C scripts in the same benchmarks directory.
"""
import argparse
import math
import time
import unittest
import numpy as np
from test_qwen_asr_context import SAMPLE_RATE, MODEL_PATH, HOTWORDS, transcribe, audio_levels
from test_bien_wakeword_hotwords import capture, audio_gate, wake_suffix, comparable

EXTRA_PAD = int(0.2 * SAMPLE_RATE)
TARGET_RMS = 10 ** (-24 / 20)
MAX_GAIN = 2.0
PEAK_LIMIT = 0.8


def enhance(audio, spans):
    """Keep all speech and gaps between spans; avoid gain on unvalidated input."""
    x = np.asarray(audio, dtype=np.float32).reshape(-1)
    if not x.size or not np.isfinite(x).all() or not spans:
        raise ValueError('Invalid audio or no speech spans')
    if np.max(np.abs(x)) >= 0.99:
        raise ValueError('Near-clipping input')
    for s in spans:
        if not 0 <= s['start'] < s['end'] <= x.size:
            raise ValueError('Invalid speech span')
    start = max(0, min(s['start'] for s in spans) - EXTRA_PAD)
    end = min(x.size, max(s['end'] for s in spans) + EXTRA_PAD)
    out = x[start:end].copy()
    peak = float(np.max(np.abs(out)))
    rms = float(np.sqrt(np.mean(out.astype(np.float64)**2)))
    if rms <= 1e-8 or peak <= 1e-8:
        raise ValueError('Silent input')
    gain = min(MAX_GAIN, max(1.0, TARGET_RMS / rms), PEAK_LIMIT / peak)
    out *= gain
    return out, gain


def evaluate(raw, spans, infer, reverse=False):
    enhanced, gain = enhance(raw, spans)
    modes = [('raw', raw), ('enhanced', enhanced)]
    if reverse:
        modes.reverse()
    results = {name: infer(audio, HOTWORDS) for name, audio in modes}
    return results, enhanced, gain


CASES = [
    ('Biển ơi', True), ('Biển ơi', True),
    ('Biển ơi, bật đèn giúp tôi', True),
    ('Biển ơi, tắt đèn đi', True),
    ('Biển ơi, tôi thích màu gì', True),
    ('Biển ơi, đừng bật đèn nhé', True),
    ('Bật đèn đi', False), ('Biến ơi', False),
    ('Biển ai', False), ('Bên ngoài', False),
    ('Hôm nay tôi muốn đi ra biển', False),
    ('Nói Biển ơi rồi bật đèn', False),
    ('Biển ơi, bật đèn đi [có tiếng quạt; không đọc phần trong ngoặc]', True),
    ('Biển ơi, đừng tắt đèn nhé [có tiếng quạt; không đọc phần trong ngoặc]', True),
    ('Bật đèn đi [có tiếng quạt; không đọc phần trong ngoặc]', False),
]


def main(args):
    import sounddevice as sd
    import torch
    from silero_vad import load_silero_vad, VADIterator, get_speech_timestamps
    from transformers import AutoProcessor, AutoModelForMultimodalLM
    torch.set_num_threads(6)
    print('Loading local VAD + Qwen ASR...')
    vad = load_silero_vad(onnx=False)
    recheck = load_silero_vad(onnx=False)
    iterator = VADIterator(vad, threshold=0.5, sampling_rate=SAMPLE_RATE,
                           min_silence_duration_ms=800, speech_pad_ms=200)
    def detect(audio):
        return get_speech_timestamps(torch.from_numpy(audio), recheck,
            sampling_rate=SAMPLE_RATE, threshold=0.5, min_speech_duration_ms=150,
            speech_pad_ms=200, return_seconds=False)
    processor = AutoProcessor.from_pretrained(str(MODEL_PATH), local_files_only=True)
    model = AutoModelForMultimodalLM.from_pretrained(str(MODEL_PATH), dtype=torch.float32,
              local_files_only=True).to('cpu').eval()
    def infer(audio, prompt):
        return transcribe(processor, model, audio, prompt)
    totals = {mode: dict(tp=0, fn=0, tn=0, fp=0, times=[]) for mode in ('raw','enhanced')}
    skipped = 0
    print('9.7A | A=raw; B=trim + bounded gain; both use identical Hotwords.')
    print('Only deliberate test phrases. Audio kept in RAM; no commands executed.')
    print('Input:', sd.query_devices(args.device, 'input')['name'])
    try:
        for i, (phrase, expected) in enumerate(CASES, 1):
            print(f'\nTest {i}/{len(CASES)} | Expected wake: {expected}\nNói: {phrase}')
            cmd = input('Enter: start; s: skip; q: quit: ').strip().lower()
            if cmd == 'q': break
            if cmd != '':
                skipped += 1
                continue
            print('LISTENING | nói câu kiểm thử', flush=True)
            raw = capture(iterator, sd, args.device)
            if raw is None:
                print('DISCARDED_LONG_AUDIO'); skipped += 1; continue
            print('PROCESSING | microphone closed', flush=True)
            state, spans, rms, peak = audio_gate(raw, detect)
            if state is not None:
                print(state, '| ASR SKIPPED'); skipped += 1; continue
            try:
                results, enhanced, gain = evaluate(raw, spans, infer, reverse=(i % 2 == 0))
            except ValueError as exc:
                print('DISCARDED:', exc); skipped += 1; continue
            new_rms, new_peak = audio_levels(enhanced)
            print(f'Raw: {len(raw)/SAMPLE_RATE:.3f}s, RMS {rms:.1f} dBFS, peak {peak:.3f}')
            print(f'Enhanced: {len(enhanced)/SAMPLE_RATE:.3f}s, RMS {new_rms:.1f} dBFS, peak {new_peak:.3f}, gain {20*math.log10(gain):+.1f} dB')
            for mode, label in [('raw','A'), ('enhanced','B')]:
                text, elapsed = results[mode]
                wake = wake_suffix(text) is not None
                print(f'{label} ({mode}): {text!r} | wake={wake} | ASR {elapsed:.2f}s')
            print('Text agreement:', comparable(results['raw'][0]) == comparable(results['enhanced'][0]))
            valid = input('Bạn đã nói đúng câu yêu cầu, không có tiếng người khác? [y/N]: ').strip().lower() == 'y'
            if valid:
                for mode, (text, elapsed) in results.items():
                    wake = wake_suffix(text) is not None
                    key = ('tp' if wake else 'fn') if expected else ('fp' if wake else 'tn')
                    totals[mode][key] += 1
                    totals[mode]['times'].append(elapsed)
            else:
                skipped += 1
            del raw, enhanced, results
    except (KeyboardInterrupt, EOFError):
        print('\nStopped.')
    finally:
        sd.stop()
        print('\nSUMMARY (confirmed utterances only; not an independent quality PASS)')
        print('Skipped/unconfirmed:', skipped)
        for mode, t in totals.items():
            p = t['tp'] + t['fn']; n = t['tn'] + t['fp']
            mean = sum(t['times']) / len(t['times']) if t['times'] else None
            print(f'{mode}: wake hits {t["tp"]}/{p} | false wakes {t["fp"]}/{n} | avg ASR {mean if mean is None else round(mean,3)} s')


class EnhancementTests(unittest.TestCase):
    def test_trim(self):
        x = np.ones(48000, dtype=np.float32)*0.03
        y, _ = enhance(x, [{'start':16000,'end':24000}])
        self.assertEqual(len(y), 8000+2*EXTRA_PAD)
    def test_gain_cap(self):
        y,g = enhance(np.ones(1000,dtype=np.float32)*0.001,[{'start':0,'end':1000}])
        self.assertEqual(g,2.0)
        self.assertAlmostEqual(float(y[0]),0.002)
    def test_peak_limit(self):
        y,_ = enhance([0.95]*100,[{'start':0,'end':100}])
        self.assertLessEqual(float(np.max(np.abs(y))),0.800001)
    def test_no_clip(self):
        with self.assertRaises(ValueError): enhance([0.995],[{'start':0,'end':1}])
    def test_invalid(self):
        with self.assertRaises(ValueError): enhance([float('nan')],[{'start':0,'end':1}])
    def test_no_spans(self):
        with self.assertRaises(ValueError): enhance([0.05],[])
    def test_silent(self):
        with self.assertRaises(ValueError): enhance([0.0]*100,[{'start':0,'end':100}])
    def test_invalid_span(self):
        with self.assertRaises(ValueError): enhance([0.05],[{'start':0,'end':2}])
    def test_original_unchanged(self):
        x=np.ones(100,dtype=np.float32)*0.02; old=x.copy()
        enhance(x,[{'start':0,'end':100}]); np.testing.assert_array_equal(x,old)
    def test_keep_gap(self):
        x=np.ones(48000,dtype=np.float32)*0.02
        y,_=enhance(x,[{'start':10000,'end':12000},{'start':30000,'end':32000}])
        self.assertEqual(len(y),22000+2*EXTRA_PAD)
    def test_paired_same_prompt(self):
        calls=[]
        def fake(x,prompt):
            calls.append(prompt); return 'Biển ơi',0.1
        results,_,_=evaluate(np.ones(100,dtype=np.float32)*0.02,[{'start':0,'end':100}],fake,True)
        self.assertEqual(calls,[HOTWORDS,HOTWORDS]); self.assertEqual(set(results),{'raw','enhanced'})

if __name__ == '__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--self-test',action='store_true')
    p.add_argument('--device',type=int,default=None)
    args=p.parse_args()
    if args.self_test:
        unittest.main(argv=['test_bien_audio_enhancement.py'],verbosity=2)
    else:
        main(args)
