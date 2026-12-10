"""Paired V1/V2 development-only decision sweep on cached Session 02 predictions.
No inference, network, training or device commands. Language is supplied by
metadata ONLY to simulate a user-selected language mode, not detected.
"""
import csv
import math
from pathlib import Path
from itertools import product

ROOT = Path(__file__).resolve().parent
LABELS = ('turn_on', 'turn_off', 'unknown', 'silence')
ACTIVE = set(LABELS[:2])


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def load_rows(version):
    if version not in ('v1', 'v2'):
        raise ValueError('Unknown model version')
    pred = read_csv(ROOT / 'runs' / ('whisper_head_' + version) / 'validation_predictions.csv')
    vad = [r for r in read_csv(ROOT / 'reports/silero_vad_tuning_details.csv')
           if math.isclose(float(r['threshold']), .3) and math.isclose(float(r['min_speech']), .15)
           and r['session'] == 'session02']
    lookup = {r['path']: r for r in vad}
    if len(pred) != 70 or len(vad) != 70 or len(lookup) != 70 or len({r['path'] for r in pred}) != 70:
        raise ValueError('Expected 70 unique Session 02 rows in each report')
    rows = []
    for p in pred:
        g = lookup[p['path']]
        if p['expected'] != g['expected'] or p['language'] != g['language']:
            raise ValueError('Metadata mismatch: ' + p['path'])
        probs = [float(p['p_' + k]) for k in LABELS]
        if not all(math.isfinite(v) and 0 <= v <= 1 for v in probs) or abs(sum(probs)-1) > 1e-4:
            raise ValueError('Invalid probabilities: ' + p['path'])
        order = sorted(range(4), key=lambda i: probs[i], reverse=True)
        if LABELS[order[0]] != p['predicted'] or not math.isclose(probs[order[0]], float(p['max_softmax']), abs_tol=1e-6):
            raise ValueError('Prediction mismatch: ' + p['path'])
        if g['has_speech'] not in ('0','1') or p['expected'] not in LABELS or g['raw_intent'] not in LABELS:
            raise ValueError('Invalid label or VAD: ' + p['path'])
        rows.append(dict(path=p['path'], language=p['language'], phrase=p['phrase'], expected=p['expected'],
                         whisper=p['predicted'], confidence=probs[order[0]], margin=probs[order[0]]-probs[order[1]],
                         gipformer=g['raw_intent'], speech=g['has_speech']=='1'))
    if set(lookup) != {r['path'] for r in rows}:
        raise ValueError('Path mismatch')
    return rows


def decide(r, mode, confidence, margin):
    if not r['speech']:
        return 'reject'
    if mode == 'language_routed' and r['language'] == 'vi':
        return r['gipformer'] if r['gipformer'] in ACTIVE else 'reject'
    if mode == 'language_routed' and r['language'] != 'en':
        return 'reject'
    if r['whisper'] in ACTIVE and r['confidence'] >= confidence and r['margin'] >= margin:
        return r['whisper']
    return 'reject'


def metrics(rows, decisions):
    pairs = list(zip(rows, decisions))
    cmds = [(r,d) for r,d in pairs if r['expected'] in ACTIVE]
    neg = [(r,d) for r,d in pairs if r['expected'] not in ACTIVE]
    out = dict(command_total=len(cmds), correct=sum(d==r['expected'] for r,d in cmds),
               wrong_direction=sum(d in ACTIVE and d!=r['expected'] for r,d in cmds),
               rejected_commands=sum(d=='reject' for r,d in cmds), noncommand_total=len(neg),
               false_activation=sum(d in ACTIVE for r,d in neg))
    for lang in ('vi','en'):
        group = [(r,d) for r,d in cmds if r['language']==lang]
        out[lang+'_total'] = len(group)
        out[lang+'_correct'] = sum(d==r['expected'] for r,d in group)
    return out


def main():
    print('SMART LIGHT - PAIRED V1/V2 DEVELOPMENT COMPARISON')
    print('Session 02 only. Known language simulates manual selection.')
    v1, v2 = load_rows('v1'), load_rows('v2')
    old = {r['path']: r for r in v1}
    if set(old) != {r['path'] for r in v2}:
        raise ValueError('V1/V2 path mismatch')
    paired = []
    for r in v2:
        a = old[r['path']]
        for k in ('expected','phrase','language','gipformer','speech'):
            if a[k] != r[k]:
                raise ValueError(f'V1/V2 {k} mismatch: {r["path"]}')
        paired.append(dict(path=r['path'], language=r['language'], phrase=r['phrase'], expected=r['expected'],
                           v1=a['whisper'], v1_confidence=a['confidence'], v1_margin=a['margin'],
                           v2=r['whisper'], v2_confidence=r['confidence'], v2_margin=r['margin'],
                           gipformer=r['gipformer'], has_speech=int(r['speech'])))
    def show(s):
        print(f'  correct={s["correct"]}/{s["command_total"]} | VI={s["vi_correct"]}/{s["vi_total"]} '
              f'EN={s["en_correct"]}/{s["en_total"]} | wrong={s["wrong_direction"]} '
              f'false={s["false_activation"]} rejected={s["rejected_commands"]}')
    print('\nPaired errors (either model):')
    for r in paired:
        if r['v1'] != r['expected'] or r['v2'] != r['expected']:
            print(f'{r["language"]} | {r["phrase"]} | expected={r["expected"]} | '
                  f'V1={r["v1"]} ({r["v1_confidence"]:.3f}) | '
                  f'V2={r["v2"]} ({r["v2_confidence"]:.3f}, margin={r["v2_margin"]:.3f}) | '
                  f'Gip={r["gipformer"]} | speech={r["has_speech"]} | {r["path"]}')
    print('Fixed: ',sum(r['v1']!=r['expected'] and r['v2']==r['expected'] for r in paired))
    print('New errors: ',sum(r['v1']==r['expected'] and r['v2']!=r['expected'] for r in paired))
    summaries=[]
    for version, rows in [('v1',v1),('v2',v2)]:
        for mode,c,m in [('personal',.8,.45),('language_routed',0,.15)]:
            s=dict(version=version, kind='fixed_v1_gate', mode=mode, threshold=c, margin=m,
                   **metrics(rows,[decide(r,mode,c,m) for r in rows]))
            summaries.append(s)
            print(f'\nFixed V1 configuration: {version} {mode} conf={c:.2f} margin={m:.2f}')
            show(s)
    for mode in ('personal','language_routed'):
        print('\nV2 development sweep:',mode)
        group=[]
        for c,m in product((0,.6,.7,.8,.9,.95),(0,.15,.30,.45)):
            s=dict(version='v2',kind='sweep',mode=mode,threshold=c,margin=m,
                   **metrics(v2,[decide(r,mode,c,m) for r in v2]))
            group.append(s)
        summaries.extend(group)
        candidates=[s for s in group if s['wrong_direction']==s['false_activation']==0]
        if candidates:
            best=max(candidates,key=lambda s:(s['correct'],s['threshold'],s['margin']))
            print('DEVELOPMENT CANDIDATE:',best)
        else:
            print('NO ZERO-ERROR DEVELOPMENT CANDIDATE')
    outputs=[(ROOT/'reports'/'voice_v1_v2_paired_errors_session02.csv',paired),
             (ROOT/'reports'/'voice_v2_decision_sweep_session02.csv',summaries)]
    if any(path.exists() for path,_ in outputs):
        raise FileExistsError('Comparison output already exists; move it before rerunning.')
    for path, data in outputs:
        with path.open('x',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(data[0]))
            writer.writeheader(); writer.writerows(data)
        print('Report:',path)
    print('RESULT: V1/V2 DEVELOPMENT COMPARISON COMPLETE')
    print('No training, inference, network or device commands. Independent testing required.')

if __name__=='__main__':
    main()
