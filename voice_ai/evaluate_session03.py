"""Frozen V3 independent Session 03 evaluation. Run from voice_ai with its .venv.
Uses the existing Gipformer environment via a subprocess; no training or device commands.
"""
import os
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
import argparse
import csv
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from extract_whisper_features_fixed import read_audio, sha256, hash_model_files, EXPECTED
from compare_voice_v1_v2 import decide, metrics, LABELS, ACTIVE

BASE = Path(__file__).resolve().parent
TEST = BASE / 'independent_test'
ROOT = (TEST / 'dataset/formal_v2').resolve()
RUN = BASE / 'runs/whisper_finetune_v3'
CONF, MARGIN = .95, .45


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def write_csv(path, rows):
    with path.open('x', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


def load_clips(accept_warnings):
    rows = read_csv(ROOT/'metadata.csv')
    if len(rows) != 70 or any(r['session'] != 'session03' for r in rows):
        raise ValueError('Independent folder must contain exactly 70 Session 03 rows')
    if Counter((r['label'], r['language']) for r in rows) != EXPECTED:
        raise ValueError('Unexpected Session 03 class/language counts')
    paths = {r['path'] for r in rows}
    if len(paths) != 70 or paths != {p.relative_to(ROOT).as_posix() for p in ROOT.rglob('*.wav')}:
        raise ValueError('Metadata/WAV mismatch')
    qa = read_csv(TEST/'reports/formal_v2_session03_qa.csv')
    index = {r['path']:r for r in qa}
    if len(qa)!=70 or set(index)!=paths:
        raise ValueError('QA report mismatch')
    warnings = 0
    with np.load(BASE/'features/whisper_tiny_formal_v2_aug_v2.npz', allow_pickle=False) as z:
        seen = set(z['pcm_sha256'].tolist())
    clips=[]
    for r in sorted(rows,key=lambda r:r['path']):
        q=index[r['path']]
        if any(q[k]!=r[k] for k in ('label','language','phrase')) or q['status'] not in ('PASS','WARNING'):
            raise ValueError('Unresolved QA: '+r['path'])
        warnings += q['status']=='WARNING'
        audio,digest=read_audio(ROOT,r)
        if digest in seen:
            raise ValueError('Duplicate PCM in development/test: '+r['path'])
        seen.add(digest); clips.append((r,audio,digest))
    if warnings and not accept_warnings:
        raise SystemExit(f'{warnings} QA warnings. Listen to all warned files first; only if accepted, rerun with --accept-reviewed-warnings.')
    return clips, warnings


def gip_stage(out, clips):
    import sherpa_onnx
    from test_gipformer_vad import detect_speech, VAD_MODEL
    from test_gipformer_benchmark import MODEL, intent
    if sha256(VAD_MODEL) != '9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6':
        raise ValueError('Silero VAD differs from development model')
    c=sherpa_onnx.VadModelConfig()
    c.silero_vad.model=str(VAD_MODEL)
    c.silero_vad.threshold=.3; c.silero_vad.min_speech_duration=.15
    c.silero_vad.min_silence_duration=.25; c.silero_vad.max_speech_duration=5.
    c.sample_rate=16000
    vad=sherpa_onnx.VoiceActivityDetector(c,buffer_size_in_seconds=30)
    rec=sherpa_onnx.OfflineRecognizer.from_transducer(encoder=str(MODEL/'encoder.int8.onnx'),decoder=str(MODEL/'decoder.int8.onnx'),joiner=str(MODEL/'joiner.int8.onnx'),tokens=str(MODEL/'tokens.txt'),num_threads=4,sample_rate=16000,feature_dim=80,decoding_method='modified_beam_search',max_active_paths=4)
    rows=[]
    for i,(r,audio,digest) in enumerate(clips,1):
        speech,dur,_=detect_speech(vad,audio,c.silero_vad.window_size)
        # Decode all clips for diagnostics, even if VAD would reject them.
        stream=rec.create_stream(); stream.accept_waveform(16000,audio); rec.decode_stream(stream)
        transcript=stream.result.text.strip()
        rows.append(dict(path=r['path'],pcm_sha256=digest,speech=int(speech),speech_seconds=dur,transcript=transcript,gipformer=intent(transcript)))
        if i%10==0: print(f'VAD/Gipformer: {i}/70',flush=True)
    write_csv(out/'gipformer_vad.csv',rows)


def summarize(rows, mode):
    decisions=[decide(r,mode,CONF,MARGIN) for r in rows]
    m=metrics(rows,decisions)
    for label in LABELS[:2]:
        subset=[(r,d) for r,d in zip(rows,decisions) if r['expected']==label]
        m[label+'_correct']=sum(d==label for r,d in subset)
        m[label+'_total']=len(subset)
    m['silence_accepted']=sum(d in ACTIVE for r,d in zip(rows,decisions) if r['expected']=='silence')
    m['negation_accepted']=sum(d in ACTIVE for r,d in zip(rows,decisions) if r['expected']=='unknown' and r['phrase'].casefold().startswith(('đừng ','do not ')))
    m['meets_command_targets']=(m['wrong_direction']==m['false_activation']==0 and all(m[k+'_correct']>=.95*m[k+'_total'] for k in ('command','vi','en','turn_on','turn_off') if k!='command') and m['correct']>=.95*m['command_total'])
    return m,decisions


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--accept-reviewed-warnings',action='store_true')
    p.add_argument('--output',type=Path,default=TEST/'runs/v3_session03')
    p.add_argument('--gip-stage',action='store_true',help=argparse.SUPPRESS)
    a=p.parse_args(); out=a.output.resolve()
    clips,warnings=load_clips(a.accept_reviewed_warnings)
    if a.gip_stage:
        gip_stage(out,clips); return
    if out.exists(): raise SystemExit(f'Output exists: {out}. Preserve results; use a new --output only for an intentional rerun.')
    import torch
    import transformers
    from transformers import WhisperProcessor, WhisperForConditionalGeneration
    from train_whisper_head_v2 import IntentHead
    from train_whisper_head import metrics as raw_metrics
    from finetune_whisper_v3 import logits
    torch.set_num_threads(8)
    report=json.loads((RUN/'metrics.json').read_text(encoding='utf-8'))
    prov=report['provenance']; model_dir=BASE/'models/whisper-tiny'
    if report['cache_sha256']!=sha256(BASE/'features/whisper_tiny_formal_v2_aug_v2.npz') or hash_model_files(model_dir)!=prov['model_sha256'] or sha256(BASE/'dataset/formal_v2/metadata.csv')!=prov['metadata_sha256']:
        raise ValueError('Development cache/model/metadata changed')
    if str(torch.__version__)!=prov['torch_version'] or transformers.__version__!=prov['transformers_version']:
        raise ValueError('Whisper runtime changed')
    state=torch.load(RUN/'head_state_dict.pt',map_location='cpu',weights_only=True)
    head=IntentHead(state['mean'],state['scale']); head.load_state_dict(state); head.eval()
    processor=WhisperProcessor.from_pretrained(model_dir,local_files_only=True)
    model=WhisperForConditionalGeneration.from_pretrained(model_dir,local_files_only=True,use_safetensors=True)
    encoder=model.get_encoder().eval().requires_grad_(False); del model
    encoder.layers[-1].load_state_dict(torch.load(RUN/'encoder_last_layer_state_dict.pt',map_location='cpu',weights_only=True))
    # Check loaded V3 reproduces frozen Session 02 predictions before test.
    val=read_csv(RUN/'validation_predictions.csv')
    def predict(audio):
        mel=processor.feature_extractor(audio,sampling_rate=16000,return_tensors='pt',padding='max_length').input_features.float()
        with torch.inference_mode(): probs=logits(encoder,head,mel).softmax(1)[0].numpy()
        if not np.isfinite(probs).all(): raise ValueError('Non-finite model output')
        return probs
    # Validate three pre-existing examples, not used for selecting test thresholds.
    old_root=(BASE/'dataset/formal_v2').resolve()
    old_index={r['path']:r for r in read_csv(old_root/'metadata.csv')}
    for r in (val[0],val[len(val)//2],val[-1]):
        audio,_=read_audio(old_root,old_index[r['path']]); prob=predict(audio)
        expected=np.array([float(r['p_'+k]) for k in LABELS])
        if not np.allclose(prob,expected,atol=.003,rtol=0): raise ValueError('V3 development prediction parity failed')
    print('V3 checkpoint parity: PASS; Session 03 PCM separation: PASS',flush=True)
    out.mkdir(parents=True,exist_ok=False)
    gip_python=BASE/'.venv_gipformer/Scripts/python.exe'
    args=[str(gip_python),str(Path(__file__).resolve()),'--gip-stage','--output',str(out)]
    if a.accept_reviewed_warnings: args.append('--accept-reviewed-warnings')
    subprocess.run(args,check=True)
    gip={r['path']:r for r in read_csv(out/'gipformer_vad.csv')}
    rows=[]
    for i,(r,audio,digest) in enumerate(clips,1):
        g=gip[r['path']]
        if g['pcm_sha256']!=digest: raise ValueError('Cross-process PCM mismatch')
        probs=predict(audio); order=np.argsort(-probs)
        rows.append(dict(path=r['path'],expected=r['label'],language=r['language'],phrase=r['phrase'],whisper=LABELS[order[0]],confidence=float(probs[order[0]]),margin=float(probs[order[0]]-probs[order[1]]),gipformer=g['gipformer'],speech=g['speech']=='1',transcript=g['transcript'],pcm_sha256=digest,**{'p_'+k:float(probs[j]) for j,k in enumerate(LABELS)}))
        if i%10==0: print(f'Whisper V3: {i}/70',flush=True)
    raw=raw_metrics(np.array([LABELS.index(r['expected']) for r in rows]),np.array([LABELS.index(r['whisper']) for r in rows]))
    summary=dict(status='independent_same_speaker_known_phrases',confidence=CONF,margin=MARGIN,qa_warnings_reviewed=warnings,raw_whisper=raw,model_hashes={k:sha256(RUN/k) for k in ('head_state_dict.pt','encoder_last_layer_state_dict.pt')},test_metadata_sha256=sha256(ROOT/'metadata.csv'))
    for mode in ('personal','language_routed'):
        m,ds=summarize(rows,mode); summary[mode]=m
        for r,d in zip(rows,ds): r[mode]=d
        print(mode+': '+json.dumps(m),flush=True)
    speech=[r for r in rows if r['expected']!='silence']; silent=[r for r in rows if r['expected']=='silence']
    summary['vad']={'speech_detected':sum(r['speech'] for r in speech),'speech_total':len(speech),'silence_rejected':sum(not r['speech'] for r in silent),'silence_total':len(silent)}
    print('VAD:',summary['vad']); print('Raw Whisper:',raw)
    write_csv(out/'predictions.csv',rows)
    (out/'metrics.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print('RESULT: SESSION 03 INDEPENDENT EVALUATION COMPLETE'); print('Output:',out)
    print('No training, device commands or automatic language detection. Regional, unseen-phrase and mobile acceptance remain separate.')

if __name__=='__main__': main()
