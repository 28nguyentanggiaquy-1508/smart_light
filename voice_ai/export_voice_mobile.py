"""Export the frozen V3 prototype to ONNX and verify decision parity.
No retraining, threshold tuning, downloads, or device commands.
Run from voice_ai with the original Whisper .venv after installing onnx/onnxruntime.
"""
import os
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
import json
import shutil
import tempfile
from pathlib import Path

import numpy as np
import torch
from torch import nn
from extract_whisper_features_fixed import read_audio, sha256, hash_model_files
from train_whisper_head_v2 import IntentHead, LABELS
from evaluate_session03 import read_csv, CONF, MARGIN, summarize
from compare_voice_v1_v2 import decide
from test_gipformer_benchmark import MODEL, ALLOWLIST
from test_gipformer_vad import VAD_MODEL

BASE = Path(__file__).resolve().parent
RUN = BASE / 'runs/whisper_finetune_v3'
TEST = BASE / 'independent_test/runs/v3_session03'
OUT = BASE / 'exports/voice_mobile_v3_fp32'

class MobileModel(nn.Module):
    def __init__(self, encoder, head):
        super().__init__()
        self.encoder, self.head = encoder, head
    def forward(self, mel):
        hidden = self.encoder(input_features=mel, return_dict=True).last_hidden_state
        return self.head(hidden[:, :250].mean(dim=1)).softmax(dim=1)


def probability_fields(p):
    p = np.asarray(p)
    if p.shape != (4,) or not np.isfinite(p).all() or abs(float(p.sum())-1)>1e-4:
        raise ValueError('Invalid probability vector')
    order = np.argsort(-p)
    return dict(whisper=LABELS[order[0]], confidence=float(p[order[0]]),
                margin=float(p[order[0]]-p[order[1]]))


def main():
    import onnx
    import onnxruntime as ort
    import transformers
    from transformers import WhisperProcessor, WhisperForConditionalGeneration
    if OUT.exists():
        raise SystemExit(f'Export already exists: {OUT}; preserve it before any deliberate rerun.')
    torch.set_num_threads(8)
    report = json.loads((RUN/'metrics.json').read_text(encoding='utf-8'))
    test = json.loads((TEST/'metrics.json').read_text(encoding='utf-8'))
    prov = report['provenance']
    model_dir = BASE/'models/whisper-tiny'
    dev_root = (BASE/'dataset/formal_v2').resolve()
    test_root = (BASE/'independent_test/dataset/formal_v2').resolve()
    if (hash_model_files(model_dir)!=prov['model_sha256'] or
        sha256(dev_root/'metadata.csv')!=prov['metadata_sha256'] or
        sha256(test_root/'metadata.csv')!=test['test_metadata_sha256'] or
        sha256(BASE/'features/whisper_tiny_formal_v2_aug_v2.npz')!=report['cache_sha256']):
        raise ValueError('Source model/cache/metadata changed')
    if str(torch.__version__)!=prov['torch_version'] or transformers.__version__!=prov['transformers_version']:
        raise ValueError('Whisper runtime changed; restore the training environment')
    for name in ('head_state_dict.pt','encoder_last_layer_state_dict.pt'):
        if sha256(RUN/name)!=test['model_hashes'][name]:
            raise ValueError('V3 checkpoint differs from independent test: '+name)
    if test['confidence']!=CONF or test['margin']!=MARGIN:
        raise ValueError('Decision configuration changed')
    if sha256(VAD_MODEL)!='9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6':
        raise ValueError('Silero VAD changed')
    state=torch.load(RUN/'head_state_dict.pt',map_location='cpu',weights_only=True)
    head=IntentHead(state['mean'],state['scale']); head.load_state_dict(state)
    processor=WhisperProcessor.from_pretrained(model_dir,local_files_only=True)
    full=WhisperForConditionalGeneration.from_pretrained(model_dir,local_files_only=True,use_safetensors=True,attn_implementation='eager')
    encoder=full.get_encoder(); del full
    encoder.layers[-1].load_state_dict(torch.load(RUN/'encoder_last_layer_state_dict.pt',map_location='cpu',weights_only=True))
    model=MobileModel(encoder,head).eval().requires_grad_(False)
    def mel(audio):
        f=processor.feature_extractor(audio,sampling_rate=16000,return_tensors='pt',padding='max_length').input_features.float()
        if tuple(f.shape)!=(1,80,3000) or not torch.isfinite(f).all():
            raise ValueError('Unexpected feature tensor')
        return f
    val=read_csv(RUN/'validation_predictions.csv'); independent=read_csv(TEST/'predictions.csv')
    if len(val)!=70 or len(independent)!=70 or len({r['path'] for r in val})!=70 or len({r['path'] for r in independent})!=70:
        raise ValueError('Expected 70 unique rows per split')
    print('Source checkpoints and metadata: PASS',flush=True)
    OUT.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='voice-export-',dir=OUT.parent) as temp:
        package=Path(temp)/'bundle'; assets=package/'assets/voice'; assets.mkdir(parents=True)
        target=assets/'whisper_v3_fp32.onnx'
        # Fixed batch and 30-second mel shape preserve tested Whisper preprocessing.
        dummy=mel(np.zeros(80000,dtype=np.float32))
        with torch.no_grad():
            torch.onnx.export(model,(dummy,),str(target),input_names=['mel'],output_names=['probabilities'],opset_version=17,dynamo=False,external_data=False)
        onnx.checker.check_model(str(target))
        opts=ort.SessionOptions(); opts.intra_op_num_threads=4; opts.inter_op_num_threads=1
        session=ort.InferenceSession(str(target),sess_options=opts,providers=['CPUExecutionProvider'])
        print('ONNX export and checker: PASS',flush=True)
        results={}
        for name,root,rows in [('session02',dev_root,val),('session03',test_root,independent)]:
            index={r['path']:r for r in read_csv(root/'metadata.csv')}
            max_error=0.; new=[]
            for i,r in enumerate(rows,1):
                meta=index[r['path']]
                if meta['session']!=name or meta['label']!=r['expected'] or meta['language']!=r['language']:
                    raise ValueError('Reference metadata mismatch: '+r['path'])
                audio,digest=read_audio(root,meta)
                if name=='session03' and digest!=r['pcm_sha256']:
                    raise ValueError('Independent PCM changed')
                f=mel(audio)
                expected=np.array([float(r['p_'+k]) for k in LABELS])
                with torch.inference_mode(): ref=model(f).numpy()[0]
                p=session.run(['probabilities'],{'mel':f.numpy()})[0][0]
                fields=probability_fields(p)
                err=max(float(np.max(np.abs(ref-expected))),float(np.max(np.abs(p-ref))),float(np.max(np.abs(p-expected))))
                max_error=max(max_error,err)
                if err>.003 or fields['whisper']!=LABELS[int(expected.argmax())]:
                    raise ValueError(f'ONNX/checkpoint probability or argmax mismatch: {r["path"]} error={err}')
                if name=='session03':
                    rr=dict(r,**fields); rr['speech']=r['speech'].lower() in ('true','1')
                    for mode in ('personal','language_routed'):
                        if decide(rr,mode,CONF,MARGIN)!=r[mode]:
                            raise ValueError(f'ONNX decision mismatch: {r["path"]} {mode}')
                    new.append(rr)
                if i%20==0 or i==len(rows): print(f'{name} parity: {i}/{len(rows)}',flush=True)
            results[name]={'clips':len(rows),'max_probability_error':max_error,'argmax_equal':True}
            if name=='session03':
                for mode in ('personal','language_routed'):
                    m,_=summarize(new,mode)
                    if m!=test[mode]: raise ValueError('Independent metrics changed: '+mode)
                    results[name][mode]=m
            print(f'{name}: PASS | max probability error={max_error:.7f}',flush=True)
        # Preserve the original local ASR and VAD assets. No recordings or embeddings in bundle.
        gip=assets/'gipformer'; gip.mkdir()
        for name in ('encoder.int8.onnx','decoder.int8.onnx','joiner.int8.onnx','tokens.txt','config.json','bpe.model','README.md'):
            shutil.copy2(MODEL/name,gip/name)
        shutil.copy2(VAD_MODEL,assets/'silero_vad.onnx')
        # Store mel filter bank and synthetic test fixture outside app assets for frontend parity.
        frontend=assets/'frontend'; frontend.mkdir()
        fe=processor.feature_extractor
        filters=np.asarray(fe.mel_filters,dtype='<f4')
        if filters.shape not in ((201,80),(80,201)):
            raise ValueError('Unexpected mel filter shape: '+str(filters.shape))
        filters.tofile(frontend/'mel_filters.f32le')
        config=dict(sample_rate=16000,clip_samples=80000,pcm_format='mono PCM16 little endian',pcm_divisor=32768,
                    whisper_padding_samples=480000,n_fft=int(fe.n_fft),hop_length=int(fe.hop_length),
                    feature_shape=[1,80,3000],mel_filter_shape=list(filters.shape),mel_filter_layout='row-major float32 little-endian',
                    pooling_frames=250,labels=list(LABELS),whisper_input='mel',whisper_output='probabilities',
                    confidence=CONF,margin=MARGIN,language_selection='manual',personal_direct_control=False,
                    english_preview_requires_confirmation=True,
                    vad=dict(threshold=.3,min_speech_duration=.15,min_silence_duration=.25,max_speech_duration=5.,window_size=512),
                    gipformer=dict(sample_rate=16000,feature_dim=80,decoding_method='modified_beam_search',max_active_paths=4),
                    vietnamese_allowlist={k:v for k,v in ALLOWLIST.items() if any(ord(c)>127 for c in k)})
        (assets/'config.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf-8')
        fixtures=package/'frontend_test'; fixtures.mkdir()
        rng=np.random.default_rng(42); pcm=np.zeros(80000,dtype='<i2'); pcm[16000:48000]=rng.integers(-1000,1001,size=32000,dtype=np.int16)
        f=mel(pcm.astype(np.float32)/32768)
        pcm.tofile(fixtures/'synthetic_pcm.s16le'); f.numpy().astype('<f4').tofile(fixtures/'expected_mel.f32le')
        session.run(['probabilities'],{'mel':f.numpy()})[0].astype('<f4').tofile(fixtures/'expected_probabilities.f32le')
        manifest=dict(status='prototype_only_not_final_acceptance',opset=17,precision='FP32',torch=str(torch.__version__),transformers=transformers.__version__,onnx=onnx.__version__,onnxruntime=ort.__version__,source_checkpoint_hashes=test['model_hashes'],parity=results,files={p.relative_to(package).as_posix():{'sha256':sha256(p),'bytes':p.stat().st_size} for p in package.rglob('*') if p.is_file()})
        (package/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        package.rename(OUT)
    print('Whisper ONNX size: %.2f MiB' % ((OUT/'assets/voice/whisper_v3_fp32.onnx').stat().st_size/1048576))
    print('RESULT: VOICE MOBILE FP32 EXPORT READY (prototype only)')
    print('Output:',OUT)
    print('No quantization, training, device commands or mobile acceptance performed.')

if __name__=='__main__': main()
