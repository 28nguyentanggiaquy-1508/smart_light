"""Phase 10.3C: training-only waveform augmentation and frozen Whisper feature cache."""
import os
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
import hashlib
import json
import time
from collections import Counter
from pathlib import Path
import numpy as np
from scipy.signal import resample_poly
from extract_whisper_features_fixed import prepare_rows, read_audio, sha256, hash_model_files

BASE = Path(__file__).resolve().parent
SOURCE = BASE / 'features' / 'whisper_tiny_formal_v2_s01_s02.npz'
OUTPUT = BASE / 'features' / 'whisper_tiny_formal_v2_aug_v2.npz'
METHODS = ('gain', 'shift', 'speed', 'noise')
SEED = 42


def augment(audio, label, method, rng):
    """Always preserve the 5 s window; do not normalize or trim utterances."""
    x = np.asarray(audio, dtype=np.float32)
    if x.shape != (80000,) or not np.isfinite(x).all():
        raise ValueError('Expected finite 5-second mono audio')
    if method == 'gain':
        gain = float(rng.uniform(0.45, 0.8))
        y = x * gain
        params = {'gain': gain}
    elif method == 'shift':
        # Compress very slightly to create space, then shift right without
        # dropping either end of the original utterance or wrapping audio.
        compressed = resample_poly(x, 49, 50).astype(np.float32)
        max_shift = len(x) - len(compressed)
        shift = int(rng.integers(max_shift // 2, max_shift + 1))
        y = np.zeros_like(x)
        y[shift:shift + len(compressed)] = compressed
        params = {'shift_samples': shift, 'resample_up': 49, 'resample_down': 50}
    elif method == 'speed':
        # Faster-only speed variant avoids cropping a slowed clip.
        down = int(rng.choice([105, 108, 110, 112]))
        compressed = resample_poly(x, 100, down).astype(np.float32)
        y = np.zeros_like(x)
        y[:len(compressed)] = compressed
        params = {'speed_factor': down / 100}
    elif method == 'noise':
        rms = float(np.sqrt(np.mean(x.astype(np.float64)**2)))
        snr = float(rng.uniform(18, 26))
        noise_rms = float(rng.uniform(0.0003, 0.001)) if label == 'silence' else rms * 10**(-snr/20)
        noise = rng.normal(size=x.shape).astype(np.float32)
        noise *= noise_rms / max(float(np.sqrt(np.mean(noise**2))), 1e-12)
        y = x + noise
        params = {'noise_type':'gaussian', 'noise_rms':noise_rms, 'snr_db_full_clip':None if label == 'silence' else snr}
    else:
        raise ValueError(method)
    # Prevent clipping without clipping individual samples.
    peak = float(np.max(np.abs(y)))
    if peak > 0.999:
        y = y * (0.999 / peak)
        params['peak_guard_gain'] = 0.999 / peak
    pcm = np.rint(y * 32768).clip(-32768,32767).astype('<i2')
    return pcm.astype(np.float32)/32768.0, hashlib.sha256(pcm.tobytes()).hexdigest(), params


def extract(encoder, processor, audio, torch):
    inputs = processor.feature_extractor(audio, sampling_rate=16000,
                                         return_tensors='pt', padding='max_length')
    if tuple(inputs.input_features.shape) != (1,80,3000):
        raise ValueError('Unexpected processor shape')
    with torch.inference_mode():
        h = encoder(input_features=inputs.input_features, return_dict=True).last_hidden_state
        if tuple(h.shape) != (1,1500,384):
            raise ValueError('Unexpected encoder shape')
        emb = h[:, :250].mean(dim=1).cpu().numpy()[0].astype(np.float32)
    if emb.shape != (384,) or not np.isfinite(emb).all():
        raise ValueError('Invalid embedding')
    return emb


def main():
    if OUTPUT.exists():
        raise SystemExit(f'Output exists: {OUTPUT}. Preserve it or rename it before rerun.')
    from train_whisper_head import load_cache, LABELS
    import torch
    import transformers
    from transformers import WhisperProcessor, WhisperForConditionalGeneration
    print('SMART LIGHT - TRAINING ONLY AUDIO AUGMENTATION', flush=True)
    source_digest = sha256(SOURCE)
    d, train, val, provenance = load_cache(SOURCE)
    root, rows = prepare_rows(BASE)
    model_dir = BASE / 'models' / 'whisper-tiny'
    if hash_model_files(model_dir) != provenance['model_sha256']:
        raise ValueError('Model differs from original feature cache')
    if sha256(root / 'metadata.csv') != provenance['metadata_sha256']:
        raise ValueError('Dataset metadata changed since original cache')
    if str(torch.__version__) != provenance['torch_version'] or transformers.__version__ != provenance['transformers_version']:
        raise ValueError('Runtime versions differ from original cache')
    index = {str(p): i for i,p in enumerate(d['path'])}
    if set(index) != {r['path'] for r in rows}:
        raise ValueError('Cache/metadata path mismatch')
    originals = {}
    for r in rows:
        i = index[r['path']]
        if any(str(d[k][i]) != r[k] for k in ('session','language','phrase')) or LABELS[int(d['y'][i])] != r['label']:
            raise ValueError(f'Cache metadata mismatch: {r["path"]}')
        audio, digest = read_audio(root,r)
        if digest != d['pcm_sha256'][i]:
            raise ValueError(f'Original audio changed: {r["path"]}')
        if train[i]:
            originals[i] = audio
    print('Original cache, model, QA and PCM integrity: PASS', flush=True)
    processor = WhisperProcessor.from_pretrained(model_dir,local_files_only=True)
    model = WhisperForConditionalGeneration.from_pretrained(model_dir,local_files_only=True,use_safetensors=True)
    model.eval()
    encoder = model.get_encoder().eval().requires_grad_(False)
    del model
    rng = np.random.default_rng(SEED)
    embeddings=[]; ids=[]; source_indices=[]; kinds=[]; hashes=[]; params=[]
    validation_hashes=set(d['pcm_sha256'][val])
    start=time.perf_counter()
    for i in sorted(originals):
        for method in METHODS:
            augmented,digest,settings=augment(originals[i],LABELS[int(d['y'][i])],method,rng)
            if digest in validation_hashes:
                raise ValueError('Augmented PCM exactly matches validation PCM')
            embeddings.append(extract(encoder,processor,augmented,torch))
            ids.append(f'aug/{method}/{d["path"][i]}')
            source_indices.append(i); kinds.append(method); hashes.append(digest)
            params.append(json.dumps(settings,sort_keys=True))
            print(f'[{len(ids)}/280] {LABELS[int(d["y"][i])]} | {method} | PASS',flush=True)
    idx=np.asarray(source_indices,dtype=np.int64)
    if len(idx)!=280 or not np.all(train[idx]) or Counter(idx.tolist())!=Counter({int(i):4 for i in np.flatnonzero(train)}):
        raise ValueError('Unexpected augmentation mapping')
    out={k:np.concatenate([d[k],d[k][idx]]) for k in ('y','split','session','language','phrase')}
    out.update(X=np.concatenate([d['X'],np.stack(embeddings)]), label_names=d['label_names'],
               path=np.concatenate([d['path'],np.asarray(ids)]),
               pcm_sha256=np.concatenate([d['pcm_sha256'],np.asarray(hashes)]),
               source_path=np.concatenate([d['path'],d['path'][idx]]),
               augmentation=np.asarray(['original']*140+kinds),
               augmentation_params=np.asarray(['{}']*140+params))
    out['provenance']=np.asarray(json.dumps({**provenance,'augmentation':{'seed':SEED,'methods':list(METHODS),'source_cache_sha256':source_digest,'script_sha256':sha256(Path(__file__)),'training_only':True,'virtual_paths':True}},ensure_ascii=False))
    if sha256(SOURCE)!=source_digest:
        raise ValueError('Source cache changed during augmentation')
    tmp=OUTPUT.with_suffix('.npz.tmp')
    try:
        with tmp.open('wb') as f: np.savez_compressed(f,**out)
        with np.load(tmp,allow_pickle=False) as c:
            tr=c['split']=='train'; va=c['split']=='validation'
            if c['X'].shape!=(420,384) or not np.isfinite(c['X']).all() or tr.sum()!=350 or va.sum()!=70:
                raise ValueError('Output shape/count mismatch')
            for k in ('X','y','path','session','language','phrase','pcm_sha256'):
                if not np.array_equal(c[k][va],d[k][val]):
                    raise ValueError(f'Validation changed: {k}')
            if set(c['pcm_sha256'][tr]) & set(c['pcm_sha256'][va]):
                raise ValueError('Cross-split PCM duplicate')
            if len(set(c['path']))!=420 or not np.all(c['session'][tr]=='session01'):
                raise ValueError('Invalid sample identity')
        tmp.replace(OUTPUT)
    finally:
        if tmp.exists(): tmp.unlink()
    print('\n'+'='*60)
    print('Features:',out['X'].shape,'| dtype:',out['X'].dtype)
    print('Training: 350 (70 original + 280 augmented)')
    print('Validation: 70 original | exact cache equality: PASS')
    print('Cross-split PCM duplicate check: PASS')
    print('Unique augmented PCM hashes:',len(set(hashes)),'/280')
    print(f'Elapsed: {time.perf_counter()-start:.2f}s')
    print('Cache:',OUTPUT)
    print('RESULT: AUGMENTED WHISPER FEATURE CACHE READY')
    print('No WAV files written, no training or device commands.')

if __name__=='__main__':
    main()
