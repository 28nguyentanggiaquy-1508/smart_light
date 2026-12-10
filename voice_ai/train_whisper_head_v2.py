"""Phase 10.3D: train the same MLP on the augmented cache (development only)."""
import argparse
import csv
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

BASE = Path(__file__).resolve().parent
LABELS = ('turn_on', 'turn_off', 'unknown', 'silence')
from train_whisper_head import load_cache as load_original_cache

ORIGINAL = BASE / 'features' / 'whisper_tiny_formal_v2_s01_s02.npz'
CACHE = BASE / 'features' / 'whisper_tiny_formal_v2_aug_v2.npz'


class IntentHead(nn.Module):
    def __init__(self, mean, scale):
        super().__init__()
        self.register_buffer('mean', mean.clone())
        self.register_buffer('scale', scale.clone())
        self.net = nn.Sequential(nn.Linear(384, 128), nn.ReLU(),
                                 nn.Dropout(0.30), nn.Linear(128, 4))

    def forward(self, x):
        return self.net((x - self.mean) / self.scale)


def load_cache(path, original_path=ORIGINAL):
    original, ot, ov, original_provenance = load_original_cache(original_path)
    fields = ('X', 'y', 'split', 'label_names', 'path', 'session', 'language',
              'phrase', 'pcm_sha256', 'provenance', 'source_path',
              'augmentation', 'augmentation_params')
    with np.load(path, allow_pickle=False) as data:
        d = {k: data[k] for k in fields}
    x, y = d['X'], d['y']
    if tuple(d['label_names']) != LABELS:
        raise ValueError('Unexpected label order')
    if x.shape != (420, 384) or x.dtype != np.float32 or not np.isfinite(x).all():
        raise ValueError('Invalid augmented features')
    if y.shape != (420,) or not np.issubdtype(y.dtype, np.integer):
        raise ValueError('Invalid labels')
    for k in fields:
        if k not in ('X', 'label_names', 'provenance') and d[k].shape != (420,):
            raise ValueError(f'Invalid field: {k}')
    if len(set(d['path'])) != 420:
        raise ValueError('Duplicate paths')
    train, val = d['split'] == 'train', d['split'] == 'validation'
    orig = d['augmentation'] == 'original'
    aug = ~orig
    if train.sum() != 350 or val.sum() != 70 or orig.sum() != 140 or aug.sum() != 280:
        raise ValueError('Unexpected split or augmentation counts')
    if not np.all(orig[val]) or not np.all(train[aug]):
        raise ValueError('Augmentation outside training')
    for k in ('X','y','path','split','session','language','phrase','pcm_sha256'):
        if not np.array_equal(d[k][orig], original[k]):
            raise ValueError(f'Original cache differs: {k}')
        if not np.array_equal(d[k][val], original[k][ov]):
            raise ValueError(f'Validation differs: {k}')
    if not np.all(d['source_path'][orig] == d['path'][orig]):
        raise ValueError('Invalid original source paths')
    provenance = json.loads(d['provenance'].item())
    ap = provenance.get('augmentation', {})
    source_hash = hashlib.sha256(original_path.read_bytes()).hexdigest()
    methods = ('gain','shift','speed','noise')
    if (ap.get('source_cache_sha256') != source_hash or ap.get('training_only') is not True
        or ap.get('seed') != 42 or tuple(ap.get('methods', [])) != methods
        or {k:v for k,v in provenance.items() if k != 'augmentation'} != original_provenance):
        raise ValueError('Unexpected augmentation provenance')
    parents = {str(original['path'][i]): i for i in np.flatnonzero(ot)}
    counts = Counter()
    for i in np.flatnonzero(aug):
        parent, method = str(d['source_path'][i]), str(d['augmentation'][i])
        if parent not in parents or method not in methods or d['path'][i] != f'aug/{method}/{parent}':
            raise ValueError('Invalid augmentation parent or method')
        j = parents[parent]
        for k in ('y','session','language','phrase','split'):
            if d[k][i] != original[k][j]:
                raise ValueError(f'Augmented metadata differs: {k}')
        counts[parent,method] += 1
    if counts != Counter({(p,m):1 for p in parents for m in methods}):
        raise ValueError('Missing or repeated augmentation variant')
    if set(d['pcm_sha256'][train]) & set(d['pcm_sha256'][val]):
        raise ValueError('PCM duplicate across splits')
    if len(set(d['pcm_sha256'][aug])) != 280:
        raise ValueError('Duplicate augmented PCM')
    if Counter(y[train]) != Counter({0:100,1:100,2:100,3:50}):
        raise ValueError('Unexpected training class balance')
    print('Original and validation cache equality: PASS')
    print('Training-only augmentation provenance and PCM checks: PASS')
    return d, train, val, provenance


def metrics(y, pred):
    cm = np.zeros((4, 4), dtype=np.int64)
    np.add.at(cm, (y, pred), 1)
    tp = np.diag(cm)
    precision = np.divide(tp, cm.sum(0), out=np.zeros(4, float), where=cm.sum(0)>0)
    recall = np.divide(tp, cm.sum(1), out=np.zeros(4, float), where=cm.sum(1)>0)
    f1 = np.divide(2*precision*recall, precision+recall, out=np.zeros(4,float), where=precision+recall>0)
    return {'n': int(len(y)), 'accuracy': float(np.mean(y == pred)),
            'macro_f1': float(f1.mean()), 'confusion_matrix': cm.tolist(),
            'per_class': {name: {'precision': float(precision[i]),
                          'recall': float(recall[i]), 'f1': float(f1[i]),
                          'support': int(cm.sum(1)[i])} for i, name in enumerate(LABELS)},
            'command_correct': int(tp[0]+tp[1]), 'command_total': int(cm[:2].sum()),
            'wrong_direction': int(cm[0,1]+cm[1,0]),
            'false_activation': int(cm[2:,:2].sum()), 'noncommand_total': int(cm[2:].sum())}


def write_csv(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cache', type=Path, default=CACHE)
    p.add_argument('--original-cache', type=Path, default=ORIGINAL)
    p.add_argument('--output', type=Path, default=BASE / 'runs' / 'whisper_head_v2')
    args = p.parse_args()
    if args.output.exists():
        raise SystemExit(f'Output exists: {args.output}. Choose a new --output directory.')
    seed = 42
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)
    d, train, val, provenance = load_cache(args.cache, args.original_cache)
    X = torch.from_numpy(d['X']); Y = torch.from_numpy(d['y'].astype(np.int64))
    xt, yt, xv, yv = X[train], Y[train], X[val], Y[val]
    # Fit normalization exclusively on training features, save as buffers for export.
    mean = xt.mean(0); scale = xt.std(0, unbiased=False).clamp_min(0.01)
    head = IntentHead(mean, scale)
    optimizer = torch.optim.AdamW(head.parameters(), lr=0.001, weight_decay=0.01)
    loss_fn = nn.CrossEntropyLoss()
    loader = DataLoader(TensorDataset(xt, yt), batch_size=16, shuffle=True,
                        generator=torch.Generator().manual_seed(seed))
    print('SMART LIGHT - PERSONALIZED WHISPER HEAD V2 TRAINING', flush=True)
    print(f'Train: {len(xt)} | Validation: {len(xv)} | CPU | seed={seed}')
    print(f'Trainable parameters: {sum(p.numel() for p in head.parameters()):,}')
    print('Frozen encoder cache; no VAD, no confidence gate, no device commands.')
    best_loss = float('inf'); best_state = None; best_epoch = 0; history = []
    for epoch in range(1, 101):
        head.train()
        for bx, by in loader:
            optimizer.zero_grad(set_to_none=True)
            loss = loss_fn(head(bx), by)
            loss.backward(); optimizer.step()
        head.eval()
        with torch.inference_mode():
            tl, vl = head(xt), head(xv)
            train_loss = float(loss_fn(tl, yt)); val_loss = float(loss_fn(vl, yv))
            if not np.isfinite([train_loss, val_loss]).all():
                raise RuntimeError('Non-finite loss')
            tm = metrics(yt.numpy(), tl.argmax(1).numpy())
            vm = metrics(yv.numpy(), vl.argmax(1).numpy())
        history.append(dict(epoch=epoch, train_loss=train_loss, validation_loss=val_loss,
                            train_accuracy=tm['accuracy'], validation_accuracy=vm['accuracy'],
                            validation_macro_f1=vm['macro_f1']))
        if val_loss < best_loss - 1e-5:
            best_loss = val_loss; best_epoch = epoch
            best_state = {k: v.detach().clone() for k,v in head.state_dict().items()}
        print(f'Epoch {epoch:03d} | train loss={train_loss:.4f} acc={tm["accuracy"]:.1%} | '
              f'val loss={val_loss:.4f} acc={vm["accuracy"]:.1%} F1={vm["macro_f1"]:.4f}', flush=True)
        if epoch - best_epoch >= 15:
            print('Early stopping (validation loss).'); break
    head.load_state_dict(best_state); head.eval()
    with torch.inference_mode():
        probs = head(xv).softmax(1).numpy()
        train_pred = head(xt).argmax(1).numpy()
    pred = probs.argmax(1); truth = yv.numpy()
    report = {'status':'development_only', 'variant':'augmented_v2', 'original_cache_sha256':hashlib.sha256(args.original_cache.read_bytes()).hexdigest(), 'best_epoch':best_epoch, 'best_validation_loss':best_loss,
              'seed':seed, 'cache_sha256':hashlib.sha256(args.cache.read_bytes()).hexdigest(),
              'provenance':provenance, 'labels':list(LABELS), 'torch_version':str(torch.__version__),
              'config':{'hidden_size':128,'dropout':0.30,'lr':0.001,'weight_decay':0.01,
                        'batch_size':16,'max_epochs':100,'patience':15,'std_floor':0.01},
              'train':metrics(yt.numpy(),train_pred), 'validation':metrics(truth,pred)}
    for lang in ('vi','en','none'):
        m = d['language'][val] == lang
        report[f'validation_{lang}'] = metrics(truth[m],pred[m])
        # Macro F1 across 4 labels is not meaningful on subsets lacking labels.
        report[f'validation_{lang}'].pop('macro_f1')
    rows = []
    for i, source_i in enumerate(np.flatnonzero(val)):
        rows.append(dict(path=str(d['path'][source_i]), language=str(d['language'][source_i]),
                         phrase=str(d['phrase'][source_i]), expected=LABELS[truth[i]],
                         predicted=LABELS[pred[i]], correct=bool(truth[i]==pred[i]),
                         max_softmax=float(probs[i,pred[i]]),
                         **{f'p_{name}':float(probs[i,j]) for j,name in enumerate(LABELS)}))
    args.output.mkdir(parents=True, exist_ok=False)
    torch.save(best_state, args.output / 'head_state_dict.pt')
    write_csv(args.output / 'training_history.csv', history)
    write_csv(args.output / 'validation_predictions.csv', rows)
    (args.output / 'metrics.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('\n' + '='*60)
    print(f'Best epoch: {best_epoch} | validation loss: {best_loss:.4f}')
    for name in ('train','validation','validation_vi','validation_en','validation_none'):
        r = report[name]
        print(f'{name}: accuracy={r["accuracy"]:.2%} | commands={r["command_correct"]}/{r["command_total"]} | '
              f'false activation={r["false_activation"]}/{r["noncommand_total"]} | wrong direction={r["wrong_direction"]}')
    r = report['validation']; print(f'Validation macro F1: {r["macro_f1"]:.4f}')
    print('Confusion matrix (rows=true, cols=predicted):', LABELS)
    print(np.asarray(r['confusion_matrix']))
    for label,v in r['per_class'].items():
        print(f'{label}: precision={v["precision"]:.2%} recall={v["recall"]:.2%} F1={v["f1"]:.4f}')
    print('Output:', args.output)
    print('RESULT: PERSONALIZED HEAD V2 TRAINED (development only)')
    print('No encoder fine-tuning, independent testing or device commands performed.')


if __name__ == '__main__':
    main()
