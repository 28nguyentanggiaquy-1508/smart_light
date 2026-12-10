"""Exercise202: local Gipformer INT8 benchmark. No device commands or training."""
import os
os.environ['HF_HUB_OFFLINE'] = '1'
import argparse
import csv
import re
import time
import unicodedata
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.io import wavfile

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / 'models' / 'gipformer1.5-int8'
LABELS = ('turn_on', 'turn_off', 'unknown', 'silence')
ACTIVE = {'turn_on', 'turn_off'}
RMS_THRESHOLD = 0.005  # unchanged from the Whisper pilot; diagnostic only
COMMANDS = {
    'turn_on': ['Bật đèn', 'Mở đèn', 'Bật đèn lên', 'Mở đèn lên',
                'Bật đèn giúp mình', 'Cho đèn sáng', 'Turn on the light',
                'Switch on the light', 'Lights on', 'Turn the light on'],
    'turn_off': ['Tắt đèn', 'Tắt đèn đi', 'Tắt đèn giúp mình', 'Tắt cái đèn',
                 'Cho đèn tắt', 'Tắt đèn nhé', 'Turn off the light',
                 'Switch off the light', 'Lights off', 'Turn the light off'],
}


def normalize(text):
    text = unicodedata.normalize('NFC', text).casefold()
    return ' '.join(re.sub(r'[^\w\s]', ' ', text).split())


ALLOWLIST = {normalize(p): label for label, phrases in COMMANDS.items() for p in phrases}


def intent(text):
    return ALLOWLIST.get(normalize(text), 'unknown')


def read_rows(dataset, include_english):
    root = (ROOT / 'dataset' / dataset).resolve()
    with (root / 'metadata.csv').open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if not {'path', 'label', 'language', 'phrase', 'session'}.issubset(reader.fieldnames or []):
            raise ValueError('Unexpected metadata schema')
        rows = list(reader)
    if dataset == 'formal_v2':
        rows = [r for r in rows if r['session'] in ('session01', 'session02')]
        expected = Counter({(l, lang): n for l in LABELS[:3] for lang, n in [('vi', 12), ('en', 8)]})
        expected[('silence', 'none')] = 10
        for session in ('session01', 'session02'):
            actual = Counter((r['label'], r['language']) for r in rows if r['session'] == session)
            if actual != expected:
                raise ValueError(f'Unexpected counts in {session}: {actual}')
    else:
        if Counter(r['label'] for r in rows) != Counter({l: 3 for l in LABELS}):
            raise ValueError('Expected exactly 12 pilot V2 samples')
        if Counter(r['language'] for r in rows) != Counter({'vi': 6, 'en': 3, 'none': 3}):
            raise ValueError('Unexpected pilot language distribution')
    paths = set()
    for row in rows:
        path = (root / row['path']).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path in paths:
            raise ValueError(f'Invalid or duplicate path: {path}')
        if path.relative_to(root).parts[:2] != (row['label'], row['session']):
            raise ValueError(f'Path/metadata mismatch: {path}')
        paths.add(path)
    return root, [r for r in rows if include_english or r['language'] != 'en']


def summary(title, rows):
    if not rows:
        return
    print('\n' + '=' * 65)
    print(title, f'({len(rows)} samples)')
    speech = [r for r in rows if r['expected'] != 'silence']
    commands = [r for r in rows if r['expected'] in ACTIVE]
    negative = [r for r in rows if r['expected'] not in ACTIVE]
    silences = [r for r in rows if r['expected'] == 'silence']
    def ratio(n, d):
        return f'{n}/{d} ({n/d:.1%})' if d else 'N/A'
    print('Intent accuracy (with legacy gate):', ratio(sum(r['predicted'] == r['expected'] for r in rows), len(rows)))
    print('Exact speech transcript:', ratio(sum(r['exact_transcript'] for r in speech), len(speech)))
    print('Command recall without gate:', ratio(sum(r['raw_intent'] == r['expected'] for r in commands), len(commands)))
    print('Command recall with legacy gate:', ratio(sum(r['predicted'] == r['expected'] for r in commands), len(commands)))
    print('Commands correctly decoded but blocked by gate:', sum(r['raw_intent'] == r['expected'] and r['predicted'] == 'silence' for r in commands))
    for field in ('raw_intent', 'predicted'):
        print(f'-- {field} --')
        for label in LABELS:
            subset = [r for r in rows if r['expected'] == label]
            if subset:
                print(f'  {label}:', ratio(sum(r[field] == label for r in subset), len(subset)))
        print('False activation:', ratio(sum(r[field] in ACTIVE for r in negative), len(negative)))
        print('Wrong ON/OFF direction:', sum(r[field] in ACTIVE and r[field] != r['expected'] for r in commands))
    print('Silence with non-empty transcript:', ratio(sum(bool(r['transcript'].strip()) for r in silences), len(silences)))
    print(f'Mean inference: {np.mean([r["seconds"] for r in rows]):.3f}s')
    print(f'P95 inference: {np.percentile([r["seconds"] for r in rows], 95):.3f}s')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', choices=['pilot_v2', 'formal_v2'], default='pilot_v2')
    parser.add_argument('--include-english', action='store_true', help='Exploratory English results, reported separately')
    args = parser.parse_args()
    root, rows = read_rows(args.dataset, args.include_english)
    import sherpa_onnx
    print('SMART LIGHT - GIPFORMER INT8 BENCHMARK')
    print(f'Dataset: {args.dataset} | {len(rows)} samples')
    print('Raw ASR plus diagnostic legacy RMS gate; no network calls or device commands.')
    recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(MODEL / 'encoder.int8.onnx'),
        decoder=str(MODEL / 'decoder.int8.onnx'),
        joiner=str(MODEL / 'joiner.int8.onnx'),
        tokens=str(MODEL / 'tokens.txt'),
        num_threads=4, sample_rate=16000, feature_dim=80,
        decoding_method='modified_beam_search', max_active_paths=4,
    )
    results = []
    for i, row in enumerate(rows, 1):
        path = root / row['path']
        rate, pcm = wavfile.read(path)
        if rate != 16000 or pcm.dtype != np.int16 or pcm.shape != (80000,):
            raise ValueError(f'Expected 5s mono PCM16 16kHz: {path}')
        audio = pcm.astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(audio ** 2)))
        start = time.perf_counter()
        stream = recognizer.create_stream()
        stream.accept_waveform(rate, audio)
        recognizer.decode_stream(stream)
        text = stream.result.text.strip()
        seconds = time.perf_counter() - start
        raw = intent(text)
        predicted = 'silence' if rms < RMS_THRESHOLD else raw
        results.append(dict(path=row['path'], session=row['session'], language=row['language'],
                            reference=row['phrase'], transcript=text, expected=row['label'],
                            raw_intent=raw, predicted=predicted, correct=int(predicted == row['label']),
                            exact_transcript=int(normalize(text) == normalize(row['phrase'])),
                            rms=rms, seconds=seconds))
        print(f'[{i}/{len(rows)}] {row["language"]} | {row["phrase"] or "[silence]"} -> {text!r}')
        print(f'  Expected={row["label"]} | Raw={raw} | Legacy gate={predicted} | RMS={rms:.6f} | {seconds:.3f}s')
    summary('PRIMARY: VIETNAMESE + SILENCE', [r for r in results if r['language'] != 'en'])
    summary('VIETNAMESE SPEECH ONLY', [r for r in results if r['language'] == 'vi'])
    if args.include_english:
        summary('ENGLISH EXPLORATORY (not a supported-language claim)', [r for r in results if r['language'] == 'en'])
        summary('ALL SAMPLES (for pilot comparison)', results)
    if args.dataset == 'formal_v2':
        for session in ('session01', 'session02'):
            summary(session.upper() + ' VIETNAMESE + SILENCE', [r for r in results if r['session'] == session and r['language'] != 'en'])
    suffix = '_all_languages' if args.include_english else '_vi_silence'
    out = ROOT / 'reports' / f'gipformer_{args.dataset}{suffix}.csv'
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    print('\nReport:', out)
    print('RESULT: BENCHMARK COMPLETED (quality not yet accepted)')
    print('No commands sent to MQTT or BLE.')


if __name__ == '__main__':
    main()
