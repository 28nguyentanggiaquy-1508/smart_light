"""Compare offline English Zipformer to frozen Whisper V3; no device commands.
Run in .venv_gipformer. --download downloads only public pretrained weights.
Session 02/03 are now development data for this comparison, not fresh test data.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from collections import Counter

import numpy as np
from extract_whisper_features_fixed import read_audio, sha256

BASE = Path(__file__).resolve().parent
NAME = 'sherpa-onnx-zipformer-small-en-2023-06-26'
URL = f'https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{NAME}.tar.bz2'
MODEL = BASE / 'models' / NAME
FILES = ['encoder-epoch-99-avg-1.int8.onnx', 'decoder-epoch-99-avg-1.onnx',
         'joiner-epoch-99-avg-1.int8.onnx', 'tokens.txt']
LABELS = ('turn_on', 'turn_off', 'unknown', 'silence')
ACTIVE = set(LABELS[:2])
ALLOW = {p: label for label, phrases in {
    'turn_on': ['lights on', 'turn on the light', 'turn the light on', 'switch on the light'],
    'turn_off': ['lights off', 'turn off the light', 'turn the light off', 'switch off the light'],
}.items() for p in phrases}


def read_csv(p):
    with p.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def keyed(rows):
    result = {r['path']: r for r in rows}
    if len(result) != len(rows):
        raise ValueError('Duplicate CSV paths')
    return result


def install_model():
    if MODEL.exists():
        return
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='english-model-', dir=MODEL.parent) as tmp:
        tmp = Path(tmp)
        archive = tmp / 'model.tar.bz2'
        print('Downloading public English model only:', URL, flush=True)
        urllib.request.urlretrieve(URL, archive)
        print('Archive SHA256:', sha256(archive), flush=True)
        stage = tmp / 'stage'; stage.mkdir()
        allowed = set(FILES) | {'LICENSE', 'LICENSE.txt', 'README.md', 'README.txt'}
        with tarfile.open(archive, 'r:bz2') as tar:
            for m in tar:
                # Never extract arbitrary archive paths or symlinks.
                p = Path(m.name)
                if not m.isfile() or p.name not in allowed or len(p.parts) != 2 or p.parts[0] != NAME:
                    continue
                if m.size <= 0 or m.size > 200 * 1024 * 1024:
                    raise ValueError('Unexpected model archive file size')
                with tar.extractfile(m) as src, (stage / p.name).open('xb') as dst:
                    shutil.copyfileobj(src, dst)
        if not all((stage / f).is_file() for f in FILES):
            raise ValueError('Required model files missing; see official documentation')
        stage.rename(MODEL)


def exact_intent(text):
    # Normalize case/space and terminal punctuation only; never drop negations.
    text = ' '.join(text.strip().lower().split()).rstrip('.!?').strip()
    return ALLOW.get(text, 'reject')


def decisions(speech, text, p):
    order = np.argsort(-np.asarray(p))
    raw = LABELS[int(order[0])]
    conf, margin = float(p[order[0]]), float(p[order[0]] - p[order[1]])
    baseline = raw if speech and raw in ACTIVE and conf >= .95 and margin >= .45 else 'reject'
    asr = exact_intent(text) if speech else 'reject'
    agree = asr if asr in ACTIVE and asr == raw else 'reject'
    strict = asr if asr in ACTIVE and asr == baseline else 'reject'
    return dict(raw=raw, confidence=conf, margin=margin, baseline=baseline, asr=asr,
                agreement=agree, strict_agreement=strict)


def summary(rows, key):
    cmd = [r for r in rows if r['language'] == 'en' and r['expected'] in ACTIVE]
    # Wrong language is also a non-command for a manually selected English mode.
    other = [r for r in rows if r not in cmd]
    return dict(correct=sum(r[key] == r['expected'] for r in cmd), total=len(cmd),
                wrong=sum(r[key] in ACTIVE and r[key] != r['expected'] for r in cmd),
                rejected=sum(r[key] == 'reject' for r in cmd),
                false_activation=sum(r[key] in ACTIVE for r in other), noncommand_total=len(other))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--download', action='store_true')
    args = parser.parse_args()
    if args.download:
        install_model()
    if not all((MODEL / f).is_file() for f in FILES):
        raise SystemExit('Missing English model files. Run once with --download.')
    import sherpa_onnx
    print('Model file SHA256:', json.dumps({f: sha256(MODEL/f) for f in FILES}), flush=True)
    rec = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(MODEL/FILES[0]), decoder=str(MODEL/FILES[1]),
        joiner=str(MODEL/FILES[2]), tokens=str(MODEL/FILES[3]),
        num_threads=4, sample_rate=16000, feature_dim=80,
        decoding_method='modified_beam_search', max_active_paths=4)
    run = BASE/'runs/whisper_finetune_v3'
    test = BASE/'independent_test/runs/v3_session03'
    root2 = (BASE/'dataset/formal_v2').resolve()
    root3 = (BASE/'independent_test/dataset/formal_v2').resolve()
    test_metrics = json.loads((test/'metrics.json').read_text(encoding='utf-8'))
    if sha256(root3/'metadata.csv') != test_metrics['test_metadata_sha256']:
        raise ValueError('Session 03 metadata changed')
    for f, digest in test_metrics['model_hashes'].items():
        if sha256(run/f) != digest:
            raise ValueError('Whisper checkpoint changed')
    with np.load(BASE/'features/whisper_tiny_formal_v2_s01_s02.npz', allow_pickle=False) as z:
        digests = {str(p): str(h) for p,h,s in zip(z['path'],z['pcm_sha256'],z['split']) if s == 'validation'}
    vad2 = keyed([r for r in read_csv(BASE/'reports/silero_vad_tuning_details.csv')
                  if r['session']=='session02' and float(r['threshold'])==.3 and float(r['min_speech'])==.15])
    results=[]
    print('DEVELOPMENT ONLY: Session 02 + Session 03; no device commands')
    for sess,root,report in [('session02',root2,run/'validation_predictions.csv'),
                             ('session03',root3,test/'predictions.csv')]:
        meta=keyed([r for r in read_csv(root/'metadata.csv') if r['session']==sess])
        preds=keyed(read_csv(report))
        if len(meta)!=70 or set(meta)!=set(preds) or (sess=='session02' and (set(meta)!=set(digests) or set(meta)!=set(vad2))):
            raise ValueError('Missing/mismatched evaluation rows')
        rows=[]
        for path,r in sorted(meta.items()):
            old=preds[path]
            if any(old[k]!=r[k] for k in ('language','phrase')) or old['expected']!=r['label']:
                raise ValueError('Metadata mismatch '+path)
            audio,digest=read_audio(root,r)
            if digest != (digests[path] if sess=='session02' else old['pcm_sha256']):
                raise ValueError('Audio changed '+path)
            speech_value=vad2[path]['has_speech'] if sess=='session02' else old['speech']
            if speech_value.lower() not in ('0','1','false','true'):
                raise ValueError('Invalid VAD field')
            speech=speech_value.lower() in ('1','true')
            p=np.array([float(old['p_'+l]) for l in LABELS])
            if not np.isfinite(p).all() or np.any(p<0) or np.any(p>1) or abs(p.sum()-1)>1e-4:
                raise ValueError('Invalid probabilities')
            if LABELS[int(np.argmax(p))]!=old.get('predicted',old.get('whisper')):
                raise ValueError('Whisper probability mismatch')
            stream=rec.create_stream()
            stream.accept_waveform(16000,audio)
            rec.decode_stream(stream)
            text=stream.result.text.strip()
            row=dict(session=sess,path=path,language=r['language'],phrase=r['phrase'],expected=r['label'],
                     speech=int(speech),transcript=text,**decisions(speech,text,p))
            rows.append(row)
            if r['language']=='en' and r['label'] in ACTIVE:
                print(f'{sess}: {r["phrase"]} | ASR={text} | V3={row["raw"]} | agreement={row["agreement"]}',flush=True)
        for key in ('baseline','asr','agreement','strict_agreement'):
            print(sess,key,summary(rows,key),flush=True)
        results.extend(rows)
    out=BASE/'reports/english_asr_candidate.csv'
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(results[0])); w.writeheader(); w.writerows(results)
    print('RESULT: ENGLISH ASR CANDIDATE BENCHMARK COMPLETE (development only)')
    print('Report:',out)
    print('No automatic control authorized; fresh phone tests required.')

if __name__=='__main__':
    main()
