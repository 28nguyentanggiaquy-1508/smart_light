"""Bounded offline V3 experiment. Last Whisper encoder block + existing V2 head.
Only Session 01 trains; Session 02 is development validation, never a final test.
No WAV modifications, model downloads or device commands.
"""
import os
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
import argparse
import copy
import json
import random
from itertools import product
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset
from extract_whisper_features_fixed import prepare_rows, read_audio, sha256, hash_model_files
from augment_whisper_features import augment, METHODS
from train_whisper_head_v2 import load_cache, ORIGINAL, CACHE, IntentHead, LABELS, metrics, write_csv
from compare_voice_v1_v2 import load_rows, decide, metrics as decision_metrics

BASE = Path(__file__).resolve().parent
V2 = BASE / 'runs' / 'whisper_head_v2'


def logits(encoder, head, mel):
    h = encoder(input_features=mel, return_dict=True).last_hidden_state
    if tuple(h.shape[1:]) != (1500, 384):
        raise ValueError(f'Unexpected encoder shape: {h.shape}')
    return head(h[:, :250].mean(dim=1))


def evaluate(encoder, head, x, y, batch=2):
    encoder.eval(); head.eval()
    with torch.inference_mode():
        scores = torch.cat([logits(encoder, head, b) for b in x.split(batch)])
        loss = float(nn.functional.cross_entropy(scores, y))
        probs = scores.softmax(1).numpy()
    if not np.isfinite(loss) or not np.isfinite(probs).all():
        raise RuntimeError('Non-finite validation')
    return loss, probs, metrics(y.numpy(), probs.argmax(1))


def sweep(rows, version):
    result = []
    for mode in ('personal', 'language_routed'):
        group = []
        for c, m in product((0., .6, .7, .8, .9, .95), (0., .15, .30, .45)):
            r = dict(version=version, mode=mode, threshold=c, margin=m,
                     **decision_metrics(rows, [decide(row, mode, c, m) for row in rows]))
            group.append(r)
        valid = [r for r in group if r['wrong_direction'] == r['false_activation'] == 0]
        best = max(valid, key=lambda r:(r['correct'], r['threshold'], r['margin'])) if valid else None
        print(f'{version} {mode} development candidate: {best}', flush=True)
        result.extend(group)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--epochs', type=int, default=6, choices=range(1, 7))
    p.add_argument('--threads', type=int, default=8, choices=range(1, 15))
    p.add_argument('--output', type=Path, default=BASE / 'runs' / 'whisper_finetune_v3')
    a = p.parse_args()
    if a.output.exists():
        raise SystemExit(f'Output exists: {a.output}; choose a new --output directory.')
    random.seed(42); np.random.seed(42); torch.manual_seed(42)
    torch.set_num_threads(a.threads)
    d, tr, va, prov = load_cache(CACHE, ORIGINAL)
    root, rows = prepare_rows(BASE)
    model_dir = BASE / 'models' / 'whisper-tiny'
    import transformers
    from transformers import WhisperProcessor, WhisperForConditionalGeneration
    if hash_model_files(model_dir) != prov['model_sha256'] or sha256(root/'metadata.csv') != prov['metadata_sha256']:
        raise ValueError('Model or metadata differs from V2 cache')
    if str(torch.__version__) != prov['torch_version'] or transformers.__version__ != prov['transformers_version']:
        raise ValueError('Runtime differs from V2 cache')
    v2_report = json.loads((V2/'metrics.json').read_text(encoding='utf-8'))
    if v2_report['cache_sha256'] != sha256(CACHE) or tuple(v2_report['labels']) != LABELS:
        raise ValueError('V2 checkpoint report/cache mismatch')
    state = torch.load(V2/'head_state_dict.pt', map_location='cpu', weights_only=True)
    head = IntentHead(state['mean'], state['scale'])
    head.load_state_dict(state)
    original = {r['path']: r for r in rows}
    original_indices = np.flatnonzero(d['augmentation']=='original')
    if set(original) != set(d['path'][original_indices]):
        raise ValueError('Original path mismatch')
    gain_index = {str(d['source_path'][i]): i for i in np.flatnonzero(d['augmentation']=='gain')}
    processor = WhisperProcessor.from_pretrained(model_dir, local_files_only=True)
    full = WhisperForConditionalGeneration.from_pretrained(model_dir, local_files_only=True, use_safetensors=True)
    encoder = full.get_encoder().eval().requires_grad_(False)
    del full
    if len(encoder.layers) != 4:
        raise ValueError('Expected 4 Whisper Tiny encoder layers')
    # Full sequence and identical mean-pooling: no change to audio frontend.
    # Only final transformer block trains; layer norm and earlier blocks frozen.
    encoder.layers[-1].requires_grad_(True)
    trainable = [p for p in encoder.parameters() if p.requires_grad]
    print(f'V3: {sum(p.numel() for p in trainable):,} trainable encoder parameters + head', flush=True)
    def mel(audio):
        f = processor.feature_extractor(audio, sampling_rate=16000, return_tensors='pt', padding='max_length').input_features[0]
        if tuple(f.shape) != (80,3000) or not torch.isfinite(f).all():
            raise ValueError('Invalid mel features')
        return f.float()
    # Reproduce V2 augment RNG sequence (all 4 draws per original) but keep only gain.
    rng = np.random.default_rng(42)
    train_x=[]; train_y=[]; val_x=[]; val_y=[]; val_ids=[]
    for i in original_indices:
        path = str(d['path'][i]); row = original[path]
        audio, digest = read_audio(root,row)
        if digest != d['pcm_sha256'][i] or LABELS[int(d['y'][i])] != row['label']:
            raise ValueError('Original PCM/label mismatch: '+path)
        y=int(d['y'][i]); f=mel(audio)
        if tr[i]:
            train_x.append(f); train_y.append(y)
            for method in METHODS:
                variant, h, _ = augment(audio,LABELS[y],method,rng)
                if method=='gain':
                    j=gain_index[path]
                    if h!=d['pcm_sha256'][j]:
                        raise ValueError('Gain variant does not reproduce V2: '+path)
                    train_x.append(mel(variant)); train_y.append(y)
        else:
            val_x.append(f); val_y.append(y); val_ids.append(path)
    xt, yt = torch.stack(train_x), torch.tensor(train_y,dtype=torch.long)
    xv, yv = torch.stack(val_x), torch.tensor(val_y,dtype=torch.long)
    if len(xt)!=140 or len(xv)!=70 or val_ids!=list(d['path'][va]):
        raise ValueError('Unexpected split')
    print('PCM and augmentation parity: PASS | train=140 (70 original + 70 gain), validation=70',flush=True)
    # V2 parity before changing any weight.
    v2_rows = load_rows('v2'); lookup = {r['path']:r for r in v2_rows}
    loss0, probs0, m0 = evaluate(encoder,head,xv,yv)
    expected_pred = [lookup[path]['whisper'] for path in val_ids]
    if [LABELS[i] for i in probs0.argmax(1)] != expected_pred or abs(loss0-v2_report['best_validation_loss']) > .01:
        raise RuntimeError('V2 live inference parity failed; stop before training')
    print(f'V2 live parity: PASS | loss={loss0:.4f} | accuracy={m0["accuracy"]:.2%}',flush=True)
    optimizer=torch.optim.AdamW([{'params':trainable,'lr':1e-5},{'params':head.parameters(),'lr':1e-4}],weight_decay=.01)
    loader=DataLoader(TensorDataset(xt,yt),batch_size=2,shuffle=True,generator=torch.Generator().manual_seed(42))
    best_loss=float('inf'); best_epoch=0; best=None; history=[]
    for epoch in range(1,a.epochs+1):
        # eval() disables encoder dropout but does not disable gradients.
        encoder.eval(); head.train(); optimizer.zero_grad(set_to_none=True)
        train_loss=0.; group_n=0
        for step,(bx,by) in enumerate(loader,1):
            loss=nn.functional.cross_entropy(logits(encoder,head,bx),by,reduction='sum')
            if not torch.isfinite(loss): raise RuntimeError('Non-finite training loss')
            loss.backward(); train_loss+=float(loss.detach()); group_n+=len(by)
            if step%8==0 or step==len(loader):
                for param in list(trainable)+list(head.parameters()):
                    if param.grad is not None: param.grad.div_(group_n)
                torch.nn.utils.clip_grad_norm_(list(trainable)+list(head.parameters()),1.,error_if_nonfinite=True)
                optimizer.step(); optimizer.zero_grad(set_to_none=True); group_n=0
            if step==1 and not any(p.grad is not None and p.grad.abs().max()>0 for p in trainable):
                raise RuntimeError('No gradient in final encoder block')
            if step%20==0: print(f'Epoch {epoch} | batch {step}/{len(loader)}',flush=True)
        vl,probs,vm=evaluate(encoder,head,xv,yv)
        history.append(dict(epoch=epoch,train_loss=train_loss/len(xt),validation_loss=vl,validation_accuracy=vm['accuracy'],validation_macro_f1=vm['macro_f1'],command_correct=vm['command_correct'],wrong_direction=vm['wrong_direction'],false_activation=vm['false_activation']))
        print(f'Epoch {epoch:02d} | val loss={vl:.4f} acc={vm["accuracy"]:.2%} F1={vm["macro_f1"]:.4f} | commands={vm["command_correct"]}/40 wrong={vm["wrong_direction"]} false={vm["false_activation"]}',flush=True)
        if vl<best_loss-1e-5:
            best_loss=vl; best_epoch=epoch
            best=(copy.deepcopy(encoder.layers[-1].state_dict()),copy.deepcopy(head.state_dict()))
        if epoch-best_epoch>=3: break
    encoder.layers[-1].load_state_dict(best[0]); head.load_state_dict(best[1])
    vl,probs,vm=evaluate(encoder,head,xv,yv)
    pred=probs.argmax(1); truth=yv.numpy(); report=[]; routed=[]
    for i,path in enumerate(val_ids):
        row=lookup[path]; order=np.argsort(-probs[i]); confidence=float(probs[i,order[0]]); margin=float(probs[i,order[0]]-probs[i,order[1]])
        report.append(dict(path=path,language=row['language'],phrase=row['phrase'],expected=LABELS[truth[i]],predicted=LABELS[pred[i]],correct=bool(pred[i]==truth[i]),max_softmax=confidence,**{f'p_{k}':float(probs[i,j]) for j,k in enumerate(LABELS)}))
        routed.append(dict(row,whisper=LABELS[pred[i]],confidence=confidence,margin=margin))
    print(f'Best V3 epoch: {best_epoch} | loss={vl:.4f} | accuracy={vm["accuracy"]:.2%} | F1={vm["macro_f1"]:.4f}')
    print('Confusion matrix:', LABELS); print(np.asarray(vm['confusion_matrix']))
    lang_metrics={}
    for lang in ('vi','en','none'):
        mask=np.asarray([r['language']==lang for r in report]); r=metrics(truth[mask],pred[mask]); lang_metrics[lang]=r
        print(f'{lang}: commands={r["command_correct"]}/{r["command_total"]} wrong={r["wrong_direction"]} false={r["false_activation"]}')
    sweeps=sweep(load_rows('v1'),'v1')+sweep(v2_rows,'v2')+sweep(routed,'v3')
    # Primary route is explicit Vietnamese/English mode. On equal performance,
    # prefer existing baseline over extra encoder complexity; not a final test.
    safe=[s for s in sweeps if s['mode']=='language_routed' and s['wrong_direction']==s['false_activation']==0]
    chosen=max(safe,key=lambda s:(s['correct'], {'v1':0,'v2':1,'v3':-1}[s['version']],s['threshold'],s['margin'])) if safe else None
    print('ROUTED DEVELOPMENT CANDIDATE:',chosen)
    a.output.mkdir(parents=True,exist_ok=False)
    torch.save(encoder.layers[-1].state_dict(),a.output/'encoder_last_layer_state_dict.pt')
    torch.save(head.state_dict(),a.output/'head_state_dict.pt')
    write_csv(a.output/'training_history.csv',history); write_csv(a.output/'validation_predictions.csv',report); write_csv(a.output/'decision_sweep.csv',sweeps)
    (a.output/'metrics.json').write_text(json.dumps(dict(status='development_only',best_epoch=best_epoch,best_validation_loss=vl,validation=vm,validation_by_language=lang_metrics,initial_v2=m0,candidate=chosen,provenance=prov,source_head_sha256=sha256(V2/'head_state_dict.pt'),cache_sha256=sha256(CACHE),train_samples=140,seed=42,encoder_lr=1e-5,head_lr=1e-4),ensure_ascii=False,indent=2),encoding='utf-8')
    print('Output:',a.output)
    print('RESULT: V3 BOUNDED FINE-TUNING COMPLETE (development only)')
    print('Independent test required. No network or device commands.')

if __name__=='__main__': main()
