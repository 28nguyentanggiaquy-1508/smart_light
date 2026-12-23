"""9.4C: paired ASR diagnostic, no recording files or device commands."""
import os
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'

import math
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = ROOT / 'models' / 'Qwen3-ASR-0.6B-hf'
SAMPLE_RATE = 16000
DURATION = 6
# Experimental energy flag only: not a speech detector.
LOW_ENERGY_DBFS = -50.0
HOTWORDS = 'Từ vựng: Biển, đèn, bật, tắt, sáng, tối, MQTT, Wi-Fi, Internet.'


def audio_levels(audio):
    import numpy as np
    x = np.asarray(audio, dtype=np.float64).reshape(-1)
    if not x.size or not np.isfinite(x).all():
        raise ValueError('Âm thanh rỗng hoặc không hợp lệ')
    rms = float(np.sqrt(np.mean(x * x)))
    peak = float(np.max(np.abs(x)))
    return 20 * math.log10(max(rms, 1e-10)), peak


def transcribe(processor, model, audio, prompt=None):
    import torch
    kwargs = {'audio': audio, 'language': 'vi'}
    if prompt is not None:
        kwargs['prompt'] = prompt
    start = time.perf_counter()
    with torch.inference_mode():
        inputs = processor.apply_transcription_request(**kwargs).to(model.device, model.dtype)
        output_ids = model.generate(**inputs, max_new_tokens=128, do_sample=False)
        generated = output_ids[:, inputs['input_ids'].shape[1]:]
        text = processor.decode(generated, return_format='transcription_only')[0]
    elapsed = time.perf_counter() - start
    return text, elapsed


def main():
    import numpy as np
    import sounddevice as sd
    import torch
    from transformers import AutoProcessor, AutoModelForMultimodalLM

    torch.set_num_threads(6)
    print('Loading Qwen ASR (local files only)...')
    processor = AutoProcessor.from_pretrained(str(MODEL_PATH), local_files_only=True)
    model = AutoModelForMultimodalLM.from_pretrained(
        str(MODEL_PATH), dtype=torch.float32, local_files_only=True
    ).to('cpu').eval()
    print('Enter: thu âm 6 giây; q: thoát. Hai bản chạy trên cùng một đoạn âm thanh.')
    print('Chỉ kiểm thử, không lưu bản ghi và không điều khiển thiết bị.')
    index = 0
    while True:
        try:
            cmd = input('\nSẵn sàng: ').strip().lower()
            if cmd == 'q':
                break
            if cmd:
                continue
            index += 1
            print('Đang thu âm...')
            audio = sd.rec(int(SAMPLE_RATE * DURATION), samplerate=SAMPLE_RATE,
                           channels=1, dtype='float32')
            sd.wait()
            audio = np.asarray(audio).reshape(-1)
            rms_db, peak = audio_levels(audio)
            print(f'Test {index} | RMS: {rms_db:.1f} dBFS | Peak: {peak:.3f}')
            if rms_db < LOW_ENERGY_DBFS:
                print('LOW ENERGY: nghi im lặng / tín hiệu nhỏ, không dùng làm lệnh.')
            if peak >= 0.99:
                print('WARNING: có khả năng clipping microphone.')
            # Run even on silence for diagnostics; never forward either result.
            # Alternate order to reduce warm-up/order bias.
            modes = [('A', None), ('B', HOTWORDS)]
            if index % 2 == 0:
                modes.reverse()
            results = {name: transcribe(processor, model, audio, prompt)
                       for name, prompt in modes}
            for name, label in [('A', 'baseline'), ('B', 'hotwords')]:
                text, seconds = results[name]
                print(f'{name} ({label}): {text!r}')
                print(f'Latency: {seconds:.2f}s | RTF: {seconds / DURATION:.3f}')
            del audio
        except (KeyboardInterrupt, EOFError):
            break
        except Exception as exc:
            print(f'ERROR: {type(exc).__name__}: {exc}')
            break
    sd.stop()


if __name__ == '__main__':
    main()
