"""Exercise202: diagnostic Silero VAD vs legacy RMS gate; no device commands."""
import argparse
import csv
import time
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from test_gipformer_benchmark import ROOT, MODEL, ACTIVE, LABELS, RMS_THRESHOLD, read_rows, intent

VAD_MODEL = ROOT / 'models' / 'vad' / 'silero_vad.onnx'
RATE = 16000


def detect_speech(vad, audio, window):
    vad.reset()
    duration = 0
    segments = 0
    for offset in range(0, len(audio), window):
        chunk = audio[offset:offset + window]
        if len(chunk) < window:
            chunk = np.pad(chunk, (0, window - len(chunk)))
        vad.accept_waveform(np.ascontiguousarray(chunk, dtype=np.float32))
        while not vad.empty():
            duration += len(vad.front.samples)
            segments += 1
            vad.pop()
    vad.flush()
    while not vad.empty():
        duration += len(vad.front.samples)
        segments += 1
        vad.pop()
    return segments > 0, min(duration, len(audio)) / RATE, segments


def summarize(title, rows):
    if not rows:
        return
    commands = [r for r in rows if r['expected'] in ACTIVE]
    negatives = [r for r in rows if r['expected'] not in ACTIVE]
    speech = [r for r in rows if r['expected'] != 'silence']
    silence = [r for r in rows if r['expected'] == 'silence']
    def ratio(n, d):
        return f'{n}/{d} ({n/d:.1%})' if d else 'N/A'
    print('\n' + '=' * 65)
    print(title, f'({len(rows)} samples)')
    print('VAD speech recall:', ratio(sum(r['vad_has_speech'] for r in speech), len(speech)))
    print('VAD silence rejection:', ratio(sum(not r['vad_has_speech'] for r in silence), len(silence)))
    for field in ('raw_intent', 'legacy_predicted', 'vad_predicted'):
        print(f'-- {field} --')
        print('  Intent accuracy:', ratio(sum(r[field] == r['expected'] for r in rows), len(rows)))
        print('  Command recall:', ratio(sum(r[field] == r['expected'] for r in commands), len(commands)))
        for label in LABELS:
            subset = [r for r in rows if r['expected'] == label]
            if subset:
                print(f'  {label}:', ratio(sum(r[field] == label for r in subset), len(subset)))
        print('  False activation:', ratio(sum(r[field] in ACTIVE for r in negatives), len(negatives)))
        print('  Wrong ON/OFF:', sum(r[field] in ACTIVE and r[field] != r['expected'] for r in commands))
    print('Correct raw commands blocked by VAD:', sum(r['raw_intent'] == r['expected'] and not r['vad_has_speech'] for r in commands))
    print('Correct commands recovered vs legacy:', sum(r['vad_predicted'] == r['expected'] and r['legacy_predicted'] != r['expected'] for r in commands))
    print(f'Mean VAD time: {np.mean([r["vad_seconds"] for r in rows]):.4f}s')
    print(f'Mean ASR time: {np.mean([r["asr_seconds"] for r in rows]):.4f}s')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', choices=['pilot_v2', 'formal_v2'], default='formal_v2')
    parser.add_argument('--include-english', action='store_true')
    args = parser.parse_args()
    root, rows = read_rows(args.dataset, args.include_english)
    if not VAD_MODEL.is_file() or VAD_MODEL.stat().st_size == 0:
        raise FileNotFoundError(VAD_MODEL)
    import sherpa_onnx
    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = str(VAD_MODEL)
    config.silero_vad.threshold = 0.5
    config.silero_vad.min_silence_duration = 0.25
    config.silero_vad.min_speech_duration = 0.25
    config.silero_vad.max_speech_duration = 5.0
    config.sample_rate = RATE
    window = config.silero_vad.window_size
    vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=30)
    recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(MODEL / 'encoder.int8.onnx'), decoder=str(MODEL / 'decoder.int8.onnx'),
        joiner=str(MODEL / 'joiner.int8.onnx'), tokens=str(MODEL / 'tokens.txt'),
        num_threads=4, sample_rate=RATE, feature_dim=80,
        decoding_method='modified_beam_search', max_active_paths=4,
    )
    print('SMART LIGHT - GIPFORMER + SILERO VAD DIAGNOSTIC')
    print(f'Dataset: {args.dataset} | {len(rows)} clips | VAD threshold=0.5 | window={window}')
    print('Same full WAV for ASR, only gate changes. No trimming, gain or device commands.')
    results = []
    for i, row in enumerate(rows, 1):
        rate, pcm = wavfile.read(root / row['path'])
        if rate != RATE or pcm.dtype != np.int16 or pcm.shape != (80000,):
            raise ValueError(f'Invalid 5s PCM16 mono WAV: {row["path"]}')
        audio = pcm.astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(audio ** 2)))
        start = time.perf_counter()
        speech, duration, segments = detect_speech(vad, audio, window)
        vad_seconds = time.perf_counter() - start
        # Always decode the original clip for a paired diagnostic comparison.
        start = time.perf_counter()
        stream = recognizer.create_stream()
        stream.accept_waveform(rate, audio)
        recognizer.decode_stream(stream)
        text = stream.result.text.strip()
        asr_seconds = time.perf_counter() - start
        raw = intent(text)
        legacy = 'silence' if rms < RMS_THRESHOLD else raw
        proposed = raw if speech else 'silence'
        results.append(dict(path=row['path'], session=row['session'], language=row['language'],
                            reference=row['phrase'], expected=row['label'], transcript=text,
                            rms=rms, raw_intent=raw, legacy_predicted=legacy,
                            vad_has_speech=int(speech), vad_speech_seconds=duration,
                            vad_segments=segments, vad_predicted=proposed,
                            vad_seconds=vad_seconds, asr_seconds=asr_seconds))
        print(f'[{i}/{len(rows)}] {row["language"]} | {row["phrase"]} -> {text!r}')
        print(f'  Expected={row["label"]} | Raw={raw} | RMS={legacy} | VAD={proposed} | Speech={duration:.2f}s')
    summarize('PRIMARY: VIETNAMESE + SILENCE', [r for r in results if r['language'] != 'en'])
    summarize('VIETNAMESE SPEECH ONLY', [r for r in results if r['language'] == 'vi'])
    if args.include_english:
        summarize('ENGLISH EXPLORATORY', [r for r in results if r['language'] == 'en'])
        summarize('ALL SAMPLES', results)
    for session in sorted({r['session'] for r in results}):
        summarize(session.upper() + ' VIETNAMESE + SILENCE', [r for r in results if r['session'] == session and r['language'] != 'en'])
    suffix = 'all_languages' if args.include_english else 'vi_silence'
    out = ROOT / 'reports' / f'gipformer_vad_{args.dataset}_{suffix}.csv'
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    print('\nReport:', out)
    print('RESULT: VAD DIAGNOSTIC COMPLETED (not final acceptance)')
    print('No commands sent to MQTT or BLE.')


if __name__ == '__main__':
    main()
