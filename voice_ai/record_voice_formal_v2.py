"""Local-only formal voice dataset recorder for Exercise202 (Phase 9.8)."""
import argparse
import csv
import math
import random
import re
import io
import winsound
from collections import Counter
import uuid
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd
from scipy.signal import resample_poly

RATE = 16000
SECONDS = 5
LEAD_SECONDS = 1
ROOT = Path(__file__).resolve().parent / 'dataset'
PHRASES = {
    'turn_on': [('vi', s) for s in ['Bật đèn', 'Mở đèn', 'Bật đèn lên', 'Mở đèn lên', 'Bật đèn giúp mình', 'Cho đèn sáng']] + [('en', s) for s in ['Turn on the light', 'Switch on the light', 'Lights on', 'Turn the light on']],
    'turn_off': [('vi', s) for s in ['Tắt đèn', 'Tắt đèn đi', 'Tắt đèn giúp mình', 'Tắt cái đèn', 'Cho đèn tắt', 'Tắt đèn nhé']] + [('en', s) for s in ['Turn off the light', 'Switch off the light', 'Lights off', 'Turn the light off']],
    'unknown': [('vi', s) for s in ['Xin chào', 'Mở cửa', 'Bật quạt', 'Tắt quạt', 'Đừng bật đèn', 'Đừng tắt đèn']] + [('en', s) for s in ['Hello', 'Open the door', 'Do not turn on the light', 'Do not turn off the light']],
}
FIELDS = ['path', 'label', 'language', 'phrase', 'session', 'sample_rate', 'duration_seconds']


def record(device, speaking=True):
    info = sd.query_devices(device, 'input')
    native = int(round(info['default_samplerate']))
    try:
        sd.check_input_settings(device=device, channels=1, dtype='float32', samplerate=RATE)
        rate = RATE
    except sd.PortAudioError:
        rate = native
    # Open and start the stream BEFORE telling the speaker to talk.
    with sd.InputStream(device=device, samplerate=rate, channels=1,
                        dtype='float32') as stream:
        print('Microphone active. Stay quiet...', flush=True)
        lead, overflow1 = stream.read(rate * LEAD_SECONDS)
        print('SPEAK NOW' if speaking else 'STAY QUIET', flush=True)
        rest, overflow2 = stream.read(rate * (SECONDS - LEAD_SECONDS))
    if overflow1 or overflow2:
        raise RuntimeError('Input overflow; please record again.')
    audio = np.concatenate((lead, rest), axis=0)[:, 0]
    if rate != RATE:
        g = math.gcd(rate, RATE)
        audio = resample_poly(audio, RATE // g, rate // g)
    audio = np.pad(audio, (0, max(0, RATE * SECONDS - len(audio))))[:RATE * SECONDS]
    return np.nan_to_num(audio, nan=0.0, posinf=1.0, neginf=-1.0)


def playback(audio):
    pcm = np.rint(np.clip(audio, -1, 1) * 32767).astype('<i2')
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(pcm.tobytes())
    winsound.PlaySound(buffer.getvalue(), winsound.SND_MEMORY)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--session', help='e.g. session01 through session05')
    parser.add_argument('--device', type=int, default=None, help='Microphone index')
    parser.add_argument('--list-devices', action='store_true')
    args = parser.parse_args()
    if args.list_devices:
        print(sd.query_devices())
        return
    if not args.session or not re.fullmatch(r'[A-Za-z0-9_-]{1,40}', args.session):
        parser.error('Provide a session ID using letters, numbers, underscores or hyphens.')
    if args.session not in {f'session{i:02d}' for i in range(1, 6)}:
        parser.error('Choose session01 through session05.')
    root = ROOT / 'formal_v2'
    root.mkdir(parents=True, exist_ok=True)
    manifest = root / 'metadata.csv'
    jobs = []
    for label, phrases in PHRASES.items():
        selected = phrases * 2
        jobs.extend((label, lang, text) for lang, text in selected)
    jobs.extend(('silence', 'none', '') for _ in range(10))
    expected = Counter(jobs)
    total = len(jobs)
    already_saved = 0
    if manifest.exists():
        with manifest.open(encoding='utf-8-sig', newline='') as f:
            existing = list(csv.DictReader(f))
        if any(not set(FIELDS).issubset(r) for r in existing):
            parser.error('Invalid metadata schema; review before proceeding.')
        paths = [r['path'] for r in existing]
        if len(paths) != len(set(paths)):
            parser.error('Duplicate metadata paths; review before proceeding.')
        for row in existing:
            path = (root / row['path']).resolve()
            if (not path.is_relative_to(root.resolve()) or not path.is_file()):
                parser.error('Metadata references invalid or missing audio; review before proceeding.')
            if row['session'] not in {f'session{i:02d}' for i in range(1, 6)}:
                parser.error('Unexpected session in metadata; review before proceeding.')
        for session in {r['session'] for r in existing}:
            session_rows = [r for r in existing if r['session'] == session]
            done = Counter((r['label'], r['language'], r['phrase']) for r in session_rows)
            if done - expected:
                parser.error('Unexpected or duplicate metadata rows; review before proceeding.')
        current = [r for r in existing if r['session'] == args.session]
        done = Counter((r['label'], r['language'], r['phrase']) for r in current)
        already_saved = len(current)
        jobs = list((expected - done).elements())
    else:
        paths = []
    disk_paths = {p.relative_to(root).as_posix() for p in root.rglob('*.wav')}
    if disk_paths != set(paths):
        parser.error('WAV files and metadata do not match. Review before proceeding; no files deleted.')
    print(f'Session progress: {already_saved}/{total} saved; {len(jobs)} remaining.')
    if not jobs:
        print('RESULT: SESSION ALREADY COMPLETE')
        return
    random.shuffle(jobs)
    print(f'Microphone: {sd.query_devices(args.device, "input")["name"]}')
    print(f'Session: {args.session} | {len(jobs)} clips | {SECONDS}s each')
    print('Wait for SPEAK NOW before talking. Each clip includes 1s of lead-in.')
    print('Enter = record, q = quit. After playback: Enter = save, p = replay, r = redo, s = skip, q = quit.')
    print('For silence, do not speak. Avoid recording other people or private conversations.')
    for index, (label, lang, phrase) in enumerate(jobs, 1):
        prompt = phrase or '[Stay quiet; record room background]'
        while True:
            print(f'\n[{index}/{len(jobs)}] {label} | {prompt}')
            if input('Enter to start (q to quit): ').strip().lower() == 'q':
                return
            try:
                audio = record(args.device, speaking=(label != 'silence'))
            except (sd.PortAudioError, RuntimeError) as error:
                print(f'Recording failed: {error}')
                continue
            peak = float(np.max(np.abs(audio)))
            rms = float(np.sqrt(np.mean(audio ** 2)))
            print(f'Done. Peak={peak:.3f}; RMS={rms:.4f}')
            if peak >= 0.99:
                print('Warning: possible clipping. Consider re-recording.')
            if label != 'silence' and rms < 0.003:
                print('Warning: very low level. Check microphone or re-record.')
            # Play each clip after the input stream closes, before saving.
            while True:
                try:
                    print('Playing back the recording. Listen for missing sounds...')
                    playback(audio)
                except RuntimeError as error:
                    print(f'Playback failed: {error}. Check Windows audio output.')
                    choice = 'r'
                    break
                choice = input('Enter=save, p=play again, r=redo, s=skip, q=quit: ').strip().lower()
                if choice != 'p':
                    break
            if choice == 'q':
                return
            if choice == 'r':
                continue
            if choice == 's':
                break
            if choice:
                print('Unrecognized choice; record again.')
                continue
            folder = root / label / args.session
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f'{uuid.uuid4().hex[:16]}.wav'
            pcm = np.rint(np.clip(audio, -1, 1) * 32767).astype('<i2')
            with wave.open(str(path), 'wb') as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(RATE)
                wav.writeframes(pcm.tobytes())
            new = not manifest.exists() or manifest.stat().st_size == 0
            with manifest.open('a', encoding='utf-8-sig', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=FIELDS)
                if new:
                    writer.writeheader()
                writer.writerow(dict(path=path.relative_to(root).as_posix(), label=label, language=lang, phrase=phrase, session=args.session, sample_rate=RATE, duration_seconds=SECONDS))
            already_saved += 1
            print(f'Saved: {path.name} | Session progress: {already_saved}/{total}')
            break
    print(f'Finished. Dataset: {root}')
    print(f'Session progress: {already_saved}/{total}')
    print('RESULT: SESSION COMPLETE' if already_saved == total else 'RESULT: SESSION INCOMPLETE - rerun same session to resume')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nStopped. Previously saved clips are preserved.')
