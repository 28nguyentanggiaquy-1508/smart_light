"""Patch only the known 9.10B audio peak gate; preserve HTTP and UI fixes."""
import argparse
import hashlib
from pathlib import Path

OLD = """            if not np.any(audio) or not self.detect(audio):
                return 422, {'error': 'no_speech'}
            if float(np.max(np.abs(audio))) >= .99:
                return 422, {'error': 'clipping'}
"""
NEW = """            # 9.10B.2: preview-only amplitude diagnostics; no audio persisted.
            amplitude = np.abs(audio)
            peak = float(np.max(amplitude))
            rms_dbfs = 20 * np.log10(max(float(np.sqrt(np.mean(audio.astype(np.float64) ** 2))), 1e-12))
            near_rail = amplitude >= .99
            active_count = max(1, int(np.count_nonzero(amplitude >= .01)))
            rail_count = int(np.count_nonzero(near_rail))
            rail_ratio = rail_count / active_count
            edges = np.flatnonzero(np.diff(np.r_[False, near_rail, False]))
            longest = int(np.max(edges[1::2] - edges[::2])) if edges.size else 0
            # Heuristic: reject substantial near-full-scale signal, not one peak.
            severe = rail_ratio >= .01 or longest >= 16
            gain = .8 / peak if peak >= .99 and not severe else 1.0
            print(f'AUDIO_DIAG | peak={peak:.4f} | RMS={rms_dbfs:.1f} dBFS | '
                  f'near_rail={rail_count}/{active_count} ({rail_ratio*100:.3f}%) | '
                  f'longest={longest} | gain={gain:.3f}', flush=True)
            if not np.any(audio) or not self.detect(audio):
                print('AUDIO_GATE | NO_SPEECH', flush=True)
                return 422, {'error': 'no_speech'}
            if severe:
                print('AUDIO_GATE | CLIPPING_REJECTED', flush=True)
                return 422, {'error': 'clipping'}
            if gain != 1.0:
                audio = (audio * gain).astype(np.float32, copy=False)
            print('AUDIO_GATE | ACCEPTED_PREVIEW', flush=True)
"""

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default='.')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    path = Path(args.root).resolve() / 'bien_ai/app/web/bien_audio_api.py'
    try:
        raw = path.read_bytes()
        text = raw.decode('utf-8-sig').replace('\r\n', '\n')
        if text.count(NEW) == 1 and OLD not in text:
            print('ALREADY_INSTALLED'); return
        if text.count(OLD) != 1 or NEW in text:
            raise ValueError('Unexpected audio gate; no changes made')
        updated = text.replace(OLD, NEW, 1)
        compile(updated, str(path), 'exec')
        backup = path.with_name(path.name + '.pre910b2.bak')
        if backup.exists() and backup.read_bytes() != raw:
            raise ValueError('Backup conflict; no changes made')
        print('MODIFY:', path)
        if not args.apply:
            print('DRY_RUN_PASS'); return
        if not backup.exists(): backup.write_bytes(raw)
        tmp = path.with_name(path.name + '.910b2.tmp')
        if tmp.exists(): raise ValueError('Temporary file already exists; no changes made')
        tmp.write_text(updated, encoding='utf-8')
        tmp.replace(path)
        print('APPLY_PASS')
    except (OSError, UnicodeError, ValueError, SyntaxError) as exc:
        parser.exit(1, f'STOP: {exc}\n')

if __name__ == '__main__': main()
