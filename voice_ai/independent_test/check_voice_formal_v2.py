"""Read-only technical QA for Exercise202 formal_v2 recordings."""
import argparse
import csv
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.io import wavfile

ROOT = Path(__file__).resolve().parent / 'dataset' / 'formal_v2'
EXPECTED = {'turn_on': 20, 'turn_off': 20, 'unknown': 20, 'silence': 10}
FIELDS = {'path', 'label', 'language', 'phrase', 'session', 'sample_rate', 'duration_seconds'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--session', default='session01', choices=[f'session{i:02d}' for i in range(1, 6)])
    args = parser.parse_args()
    root = ROOT.resolve()
    with (root / 'metadata.csv').open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if not FIELDS.issubset(reader.fieldnames or []):
            raise SystemExit('FAIL: unexpected metadata schema')
        all_rows = list(reader)
    rows = [r for r in all_rows if r['session'] == args.session]
    paths = [r['path'] for r in all_rows]
    structural = []
    if len(paths) != len(set(paths)):
        structural.append('Duplicate metadata paths')
    disk = {p.relative_to(root).as_posix() for p in root.rglob('*.wav')}
    if set(paths) != disk:
        structural.append(f'Metadata/disk mismatch: {len(set(paths)-disk)} missing, {len(disk-set(paths))} orphan WAVs')
    counts = Counter(r['label'] for r in rows)
    if counts != Counter(EXPECTED):
        structural.append(f'Unexpected label counts: {dict(counts)}')
    lang_counts = Counter((r['label'], r['language']) for r in rows)
    expected_lang = Counter({(label, lang): n for label in ('turn_on', 'turn_off', 'unknown') for lang, n in [('vi', 12), ('en', 8)]})
    expected_lang[('silence', 'none')] = 10
    if lang_counts != expected_lang:
        structural.append('Unexpected language distribution')
    phrases = Counter((r['label'], r['language'], r['phrase']) for r in rows if r['label'] != 'silence')
    if len(phrases) != 30 or any(n != 2 or not key[2].strip() for key, n in phrases.items()):
        structural.append('Expected 30 distinct labelled speech prompts, twice each')
    status_counts = Counter()
    report = []
    for r in rows:
        issues = []
        metrics = {}
        try:
            p = (root / r['path']).resolve()
            if not p.is_relative_to(root) or p.relative_to(root).parts[:2] != (r['label'], args.session):
                raise ValueError('Invalid audio path/label/session')
            if int(r['sample_rate']) != 16000 or float(r['duration_seconds']) != 5:
                raise ValueError('Invalid metadata format')
            sr, audio = wavfile.read(p)
            if sr != 16000 or audio.dtype != np.int16 or audio.shape != (80000,):
                raise ValueError('Expected 16 kHz mono PCM16, exactly 5s')
            signal = audio.astype(np.float64) / 32768.0
            peak = float(np.max(np.abs(signal)))
            rms = float(np.sqrt(np.mean(signal ** 2)))
            clip = float(np.mean(np.abs(signal) >= 0.99))
            metrics = dict(peak=round(peak, 6), rms=round(rms, 6), clipping_fraction=round(clip, 6))
            if r['label'] != 'silence' and rms < 0.005:
                issues.append('Low speech level: listen again')
            if r['label'] == 'silence' and rms > 0.03:
                issues.append('Loud background: review')
            if peak >= 0.99:
                issues.append('Near full scale: review clipping')
            if r['label'] != 'silence':
                tail = float(np.sqrt(np.mean(signal[-1600:] ** 2)))
                if tail > max(0.005, rms * 0.5):
                    issues.append('Signal near end: check for cut-off or noise')
            status = 'WARNING' if issues else 'PASS'
        except Exception as exc:
            status = 'FAIL'
            issues.append(str(exc))
        status_counts[status] += 1
        print(f"[{status}] {r['path']} | RMS={metrics.get('rms', '-')}", ' | '.join(issues))
        report.append(dict(path=r['path'], label=r['label'], language=r['language'], phrase=r['phrase'], status=status, peak=metrics.get('peak',''), rms=metrics.get('rms',''), clipping_fraction=metrics.get('clipping_fraction',''), issues='; '.join(issues)))
    out = root.parent.parent / 'reports' / f'formal_v2_{args.session}_qa.csv'
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['path','label','language','phrase','status','peak','rms','clipping_fraction','issues'])
        writer.writeheader(); writer.writerows(report)
    print('\n' + '=' * 60)
    print(f'Session: {args.session}')
    for label in EXPECTED:
        print(f'{label}: {counts[label]}')
    for lang in ('vi','en','none'):
        print(f'Language {lang}: {sum(n for (l,k),n in lang_counts.items() if k==lang)}')
    print(f'Total: {len(rows)}')
    for s in ('PASS','WARNING','FAIL'):
        print(f'{s}: {status_counts[s]}')
    for issue in structural:
        print('STRUCTURE FAIL:', issue)
    result = 'REWORK REQUIRED' if structural or status_counts['FAIL'] else 'MANUAL REVIEW REQUIRED' if status_counts['WARNING'] else 'SESSION TECHNICAL QA PASSED'
    print('RESULT:', result)
    print('Report:', out)
    print('Technical checks cannot verify spoken words or completeness; listen to recordings.')
    return 1 if structural or status_counts['FAIL'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
