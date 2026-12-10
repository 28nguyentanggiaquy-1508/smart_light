"""Phase 10.1: offline frozen Whisper Tiny embeddings for formal_v2, sessions 01/02."""
import os
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
import argparse
import csv
import hashlib
import json
import time
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.io import wavfile

BASE = Path(__file__).resolve().parent
LABELS = ('turn_on', 'turn_off', 'unknown', 'silence')
SPLITS = {'session01': 'train', 'session02': 'validation'}
EXPECTED = Counter({(label, lang): count for label in LABELS[:3]
                    for lang, count in [('vi', 12), ('en', 8)]})
EXPECTED[('silence', 'none')] = 10


def sha256(path):
    with path.open('rb') as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def hash_model_files(model_dir):
    # Transformers supports both standalone and nested feature extractor configs.
    required = ('model.safetensors', 'config.json')
    for name in required:
        if not (model_dir / name).is_file():
            raise FileNotFoundError(f'Required model file missing: {model_dir / name}')
    configs = [name for name in ('preprocessor_config.json', 'processor_config.json')
               if (model_dir / name).is_file()]
    if not configs:
        raise FileNotFoundError(
            f'No processor configuration found in {model_dir}. '
            'Expected preprocessor_config.json or processor_config.json.')
    # Hash every present candidate rather than fabricate or rename a config.
    return {name: sha256(model_dir / name) for name in (*required, *configs)}


def read_csv(path, fields):
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if not set(fields).issubset(reader.fieldnames or []):
            raise ValueError(f'Unexpected CSV schema: {path}')
        return list(reader)


def unique_index(rows):
    result = {r['path']: r for r in rows}
    if len(result) != len(rows):
        raise ValueError('Duplicate metadata/report paths')
    return result


def prepare_rows(base):
    root = (base / 'dataset' / 'formal_v2').resolve()
    manifest = root / 'metadata.csv'
    rows = read_csv(manifest, ['path', 'label', 'language', 'phrase', 'session',
                               'sample_rate', 'duration_seconds'])
    unique_index(rows)
    selected = [r for r in rows if r['session'] in SPLITS]
    reviews = unique_index(read_csv(base / 'reports' / 'session02_manual_review.csv',
                                    ['path', 'label', 'phrase', 'session', 'review']))
    for session in SPLITS:
        subset = [r for r in selected if r['session'] == session]
        if Counter((r['label'], r['language']) for r in subset) != EXPECTED:
            raise ValueError(f'Unexpected class/language counts: {session}')
        qa = unique_index(read_csv(base / 'reports' / f'formal_v2_{session}_qa.csv',
                                   ['path', 'label', 'language', 'phrase', 'status']))
        if set(qa) != {r['path'] for r in subset}:
            raise ValueError(f'QA/metadata mismatch: {session}')
        for r in subset:
            q = qa[r['path']]
            if any(q[k] != r[k] for k in ('label', 'language', 'phrase')):
                raise ValueError(f'QA label mismatch: {r["path"]}')
            if q['status'] == 'PASS':
                continue
            review = reviews.get(r['path'], {}) if session == 'session02' else {}
            if (q['status'] != 'WARNING' or review.get('review') != 'ACCEPTED'
                or any(review.get(k) != r[k] for k in ('session', 'label', 'phrase'))):
                raise ValueError(f'Unresolved QA status: {r["path"]}')
    return root, sorted(selected, key=lambda r: (r['session'], r['path']))


def read_audio(root, row):
    path = (root / row['path']).resolve()
    if (not path.is_relative_to(root) or
        path.relative_to(root).parts[:2] != (row['label'], row['session'])):
        raise ValueError(f'Invalid path: {path}')
    if int(row['sample_rate']) != 16000 or float(row['duration_seconds']) != 5:
        raise ValueError(f'Invalid metadata audio format: {path}')
    sr, pcm = wavfile.read(path)
    if sr != 16000 or pcm.dtype != np.int16 or pcm.shape != (80000,):
        raise ValueError(f'Invalid WAV: {path}')
    # Hash PCM itself, not WAV header, to detect exact duplicate audio.
    digest = hashlib.sha256(pcm.astype('<i2', copy=False).tobytes()).hexdigest()
    return pcm.astype(np.float32) / 32768.0, digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--overwrite', action='store_true', help='Replace feature cache only')
    args = parser.parse_args()
    out = BASE / 'features' / 'whisper_tiny_formal_v2_s01_s02.npz'
    if out.exists() and not args.overwrite:
        raise SystemExit(f'Cache already exists: {out}\nUse --overwrite only to rebuild it deliberately.')
    print('SMART LIGHT - WHISPER FEATURE EXTRACTION', flush=True)
    root, rows = prepare_rows(BASE)
    print(f'Dataset QA accepted: {len(rows)} clips | train=70 | validation=70', flush=True)
    audio_list, hashes = [], []
    seen = {}
    for row in rows:
        audio, digest = read_audio(root, row)
        if digest in seen and seen[digest]['session'] != row['session']:
            raise ValueError(f'Identical PCM across splits: {seen[digest]["path"]} and {row["path"]}')
        seen[digest] = row
        audio_list.append(audio)
        hashes.append(digest)
    print('Cross-split exact PCM duplicate check: PASS', flush=True)
    import torch
    import transformers
    from transformers import WhisperProcessor, WhisperForConditionalGeneration
    model_dir = BASE / 'models' / 'whisper-tiny'
    model_hashes = hash_model_files(model_dir)
    print('Model files hashed: ' + ', '.join(model_hashes), flush=True)
    processor = WhisperProcessor.from_pretrained(model_dir, local_files_only=True)
    print('Local Whisper processor load: PASS', flush=True)
    model = WhisperForConditionalGeneration.from_pretrained(
        model_dir, local_files_only=True, use_safetensors=True)
    model.eval()
    encoder = model.get_encoder()
    encoder.eval()
    encoder.requires_grad_(False)
    if model.config.d_model != 384:
        raise ValueError('Expected Whisper Tiny hidden size 384')
    del model
    embeddings, timings = [], []
    for i, (row, audio) in enumerate(zip(rows, audio_list), 1):
        start = time.perf_counter()
        inputs = processor.feature_extractor(audio, sampling_rate=16000,
                                             return_tensors='pt', padding='max_length')
        if tuple(inputs.input_features.shape) != (1, 80, 3000):
            raise ValueError('Unexpected feature extractor shape')
        with torch.inference_mode():
            hidden = encoder(input_features=inputs.input_features,
                             return_dict=True).last_hidden_state
            if tuple(hidden.shape) != (1, 1500, 384):
                raise ValueError('Unexpected encoder output shape')
            # Match the prior 9.7 smoke test: pool first 250 encoder frames.
            # This is pooling only; encoder still sees its padded 30-second input.
            embedding = hidden[:, :250].mean(dim=1).cpu().numpy()[0].astype(np.float32)
        if embedding.shape != (384,) or not np.isfinite(embedding).all():
            raise ValueError(f'Invalid embedding: {row["path"]}')
        elapsed = time.perf_counter() - start
        embeddings.append(embedding)
        timings.append(elapsed)
        print(f'[{i}/{len(rows)}] {row["session"]} | {row["label"]} | (384,) | {elapsed:.3f}s | PASS', flush=True)
    X = np.stack(embeddings)
    y = np.asarray([LABELS.index(r['label']) for r in rows], dtype=np.int64)
    split = np.asarray([SPLITS[r['session']] for r in rows])
    provenance = dict(model='openai/whisper-tiny', model_sha256=model_hashes,
                      metadata_sha256=sha256(root / 'metadata.csv'),
                      torch_version=str(torch.__version__), transformers_version=transformers.__version__,
                      pooling='first_250_frames_mean', input='full_5s_pcm16_no_gain_no_vad_trim',
                      status='development_only')
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix('.npz.tmp')
    try:
        with tmp.open('wb') as f:
            np.savez_compressed(f, X=X, y=y, split=split, label_names=np.asarray(LABELS),
                                path=np.asarray([r['path'] for r in rows]),
                                session=np.asarray([r['session'] for r in rows]),
                                language=np.asarray([r['language'] for r in rows]),
                                phrase=np.asarray([r['phrase'] for r in rows]),
                                pcm_sha256=np.asarray(hashes),
                                provenance=np.asarray(json.dumps(provenance, ensure_ascii=False)))
        with np.load(tmp, allow_pickle=False) as cache:
            if cache['X'].shape != (140, 384) or not np.isfinite(cache['X']).all():
                raise ValueError('Cache verification failed')
        tmp.replace(out)
    finally:
        if tmp.exists():
            tmp.unlink()
    print('\n' + '=' * 60)
    print(f'Features: {X.shape} | dtype={X.dtype}')
    for name in ('train', 'validation'):
        print(f'{name}: {X[split == name].shape} | labels={dict(Counter(y[split == name].tolist()))}')
    print(f'Mean extraction: {np.mean(timings):.3f}s')
    print(f'Cache: {out}')
    print('RESULT: WHISPER FEATURE CACHE READY')
    print('No training, no dataset modification, no network or device commands.')


if __name__ == '__main__':
    main()
