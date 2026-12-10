"""Development-only decision sweep on cached Session 02 predictions.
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


def load_rows():
    pred = read_csv(ROOT / 'runs/whisper_head_v1/validation_predictions.csv')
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
    rows = load_rows()
    print('SMART LIGHT - DEVELOPMENT DECISION SWEEP (SESSION 02)')
    print('Known language simulates manual mode selection; not automatic routing.')
    summaries = []
    for mode in ('personal','language_routed'):
        print('\nMode:',mode)
        for c,m in product((0,.6,.7,.8,.9,.95),(0,.15,.30,.45)):
            decisions = [decide(r,mode,c,m) for r in rows]
            s = dict(mode=mode, threshold=c, margin=m, **metrics(rows,decisions))
            summaries.append(s)
            print(f'  conf={c:.2f} margin={m:.2f} | correct={s["correct"]}/{s["command_total"]} '
                  f'| VI={s["vi_correct"]}/{s["vi_total"]} EN={s["en_correct"]}/{s["en_total"]} '
                  f'| wrong={s["wrong_direction"]} false={s["false_activation"]} rejected={s["rejected_commands"]}')
        candidates = [s for s in summaries if s['mode']==mode and s['wrong_direction']==s['false_activation']==0]
        if candidates:
            best = max(candidates,key=lambda s:(s['correct'],s['threshold'],s['margin']))
            print('DEVELOPMENT CANDIDATE:',best)
        else:
            print('NO ZERO-ERROR DEVELOPMENT CANDIDATE')
    out=ROOT/'reports'/'voice_decision_sweep_session02.csv'
    with out.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(summaries[0]))
        writer.writeheader(); writer.writerows(summaries)
    print('\nReport:',out)
    print('RESULT: DEVELOPMENT DECISION SWEEP COMPLETE')
    print('Independent evaluation required. No device commands.')

if __name__=='__main__':
    main()
