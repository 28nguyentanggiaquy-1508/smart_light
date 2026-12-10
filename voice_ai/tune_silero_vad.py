"""Exercise202: VAD development sweep using cached ASR results; no device commands."""
import csv
import hashlib
import time
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from test_gipformer_benchmark import ROOT, ACTIVE, read_rows
from test_gipformer_vad import VAD_MODEL, RATE, detect_speech

CONFIGS = [(0.5, 0.25), (0.4, 0.25), (0.3, 0.25),
           (0.5, 0.15), (0.4, 0.15), (0.3, 0.15)]


def metrics(rows):
    speech = [r for r in rows if r['expected'] != 'silence']
    silent = [r for r in rows if r['expected'] == 'silence']
    vi = [r for r in speech if r['language'] == 'vi']
    en = [r for r in speech if r['language'] == 'en']
    commands = [r for r in vi if r['expected'] in ACTIVE]
    negatives = [r for r in rows if r['expected'] not in ACTIVE]
    blocked = [r for r in commands if r['raw_intent'] == r['expected'] and not r['has_speech']]
    return dict(speech_detected=sum(r['has_speech'] for r in speech), speech_total=len(speech),
                vi_detected=sum(r['has_speech'] for r in vi), vi_total=len(vi),
                en_detected=sum(r['has_speech'] for r in en), en_total=len(en),
                silence_rejected=sum(not r['has_speech'] for r in silent), silence_total=len(silent),
                vi_commands_correct=sum(r['predicted'] == r['expected'] for r in commands),
                vi_commands_total=len(commands), correct_commands_blocked=len(blocked),
                false_activation=sum(r['predicted'] in ACTIVE for r in negatives),
                wrong_direction=sum(r['predicted'] in ACTIVE and r['predicted'] != r['expected']
                                    for r in rows if r['expected'] in ACTIVE),
                mean_vad_ms=round(1000*np.mean([r['vad_seconds'] for r in rows]), 3))


def write_csv(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    import sherpa_onnx
    root, rows = read_rows('formal_v2', True)
    source = ROOT / 'reports' / 'gipformer_vad_formal_v2_all_languages.csv'
    with source.open(encoding='utf-8-sig', newline='') as f:
        cached_rows = list(csv.DictReader(f))
    cached = {r['path']: r for r in cached_rows}
    if len(cached_rows) != 140 or len(cached) != 140 or set(cached) != {r['path'] for r in rows}:
        raise ValueError('Cached ASR report and current dataset paths differ')
    clips = []
    for r in rows:
        old = cached[r['path']]
        for a, b in [('session','session'), ('language','language'), ('label','expected'), ('phrase','reference')]:
            if r[a] != old[b]:
                raise ValueError(f'Metadata changed: {r["path"]}, {a}')
        rate, pcm = wavfile.read(root / r['path'])
        if rate != RATE or pcm.dtype != np.int16 or pcm.shape != (80000,):
            raise ValueError(f'Invalid WAV: {r["path"]}')
        audio = pcm.astype(np.float32) / 32768.0
        if abs(float(np.sqrt(np.mean(audio**2))) - float(old['rms'])) > 1e-7:
            raise ValueError(f'RMS changed since cached report: {r["path"]}')
        clips.append((r, old, audio))
    if not VAD_MODEL.is_file():
        raise FileNotFoundError(VAD_MODEL)
    print('SMART LIGHT - SILERO VAD DEVELOPMENT SWEEP')
    print('140 clips; cached ASR predictions, unchanged full audio; no network/device commands.')
    print('Source report SHA256:', hashlib.sha256(source.read_bytes()).hexdigest())
    print('VAD model SHA256:', hashlib.sha256(VAD_MODEL.read_bytes()).hexdigest())
    summaries, details = [], []
    for threshold, min_speech in CONFIGS:
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = str(VAD_MODEL)
        config.silero_vad.threshold = threshold
        config.silero_vad.min_speech_duration = min_speech
        config.silero_vad.min_silence_duration = 0.25
        config.silero_vad.max_speech_duration = 5.0
        config.sample_rate = RATE
        vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=30)
        run = []
        for r, old, audio in clips:
            start = time.perf_counter()
            speech, duration, segments = detect_speech(vad, audio, config.silero_vad.window_size)
            elapsed = time.perf_counter() - start
            run.append(dict(threshold=threshold, min_speech=min_speech, path=r['path'],
                            session=r['session'], language=r['language'], expected=r['label'],
                            reference=r['phrase'], raw_intent=old['raw_intent'],
                            has_speech=int(speech), speech_seconds=duration, segments=segments,
                            predicted=old['raw_intent'] if speech else 'silence', vad_seconds=elapsed))
        m = metrics(run)
        summaries.append(dict(threshold=threshold, min_speech=min_speech, **m))
        details.extend(run)
        print(f'\nthreshold={threshold:.2f} | min_speech={min_speech:.2f}s')
        print(f'  Speech: {m["speech_detected"]}/{m["speech_total"]} | VI: {m["vi_detected"]}/{m["vi_total"]} | EN: {m["en_detected"]}/{m["en_total"]}')
        print(f'  Silence rejected: {m["silence_rejected"]}/{m["silence_total"]}')
        print(f'  VI commands: {m["vi_commands_correct"]}/{m["vi_commands_total"]} | Correct commands blocked: {m["correct_commands_blocked"]}')
        print(f'  False activations: {m["false_activation"]} | Wrong direction: {m["wrong_direction"]} | VAD: {m["mean_vad_ms"]:.1f}ms')
        if (threshold, min_speech) == CONFIGS[0]:
            changed = sum(r['has_speech'] != int(cached[r['path']]['vad_has_speech']) for r in run)
            print('  Baseline VAD decisions changed:', changed)
            if changed:
                print('  WARNING: baseline differs; investigate before choosing configuration.')
    out = ROOT / 'reports'
    write_csv(out / 'silero_vad_tuning_summary.csv', summaries)
    write_csv(out / 'silero_vad_tuning_details.csv', details)
    eligible = [m for m in summaries if m['silence_rejected']==m['silence_total'] and
                m['false_activation']==0 and m['wrong_direction']==0 and m['correct_commands_blocked']==0]
    print('\n' + '='*65)
    if eligible:
        best = max(eligible, key=lambda m: (m['speech_detected'], m['threshold'], m['min_speech']))
        print('Development candidate:', best['threshold'], best['min_speech'])
    else:
        print('No configuration meets development gate criteria.')
    print('RESULT: VAD TUNING COMPLETED (development only)')
    print('Reports:', out / 'silero_vad_tuning_summary.csv', out / 'silero_vad_tuning_details.csv', sep='\n')
    print('No dataset changes or device commands. Independent testing required.')


if __name__ == '__main__':
    main()
