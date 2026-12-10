
import os
import time
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"

import numpy as np
import torch
from scipy.io import wavfile
from transformers import (
    WhisperProcessor,
    WhisperForConditionalGeneration,
)

BASE_DIR = Path(__file__).resolve().parent

MODEL_DIR = BASE_DIR / "models" / "whisper-tiny"
DATASET_DIR = BASE_DIR / "dataset" / "pilot_v2"

LABELS = [
    "turn_on",
    "turn_off",
    "unknown",
    "silence",
]

print("=" * 65)
print("SMART LIGHT - WHISPER ENCODER TEST")
print("=" * 65)

print("\n[1/4] Loading pretrained model...")

processor = WhisperProcessor.from_pretrained(
    MODEL_DIR,
    local_files_only=True,
)

model = WhisperForConditionalGeneration.from_pretrained(
    MODEL_DIR,
    local_files_only=True,
    use_safetensors=True,
)

model.eval()

print("\n[2/4] Extracting Whisper Encoder...")

encoder = model.get_encoder()

encoder.eval()
encoder.requires_grad_(False)

encoder_params = sum(
    p.numel() for p in encoder.parameters()
)

trainable_params = sum(
    p.numel()
    for p in encoder.parameters()
    if p.requires_grad
)

print(f"Encoder parameters: {encoder_params:,}")
print(f"Trainable encoder parameters: {trainable_params:,}")
print(f"Hidden size: {model.config.d_model}")

del model

print("\n[3/4] Testing audio feature extraction...")

files = sorted(DATASET_DIR.rglob("*.wav"))

if not files:
    raise RuntimeError("No WAV files found")

passed = 0
failed = 0
times = []
counts = {label: 0 for label in LABELS}

for index, path in enumerate(files, start=1):

    label = path.relative_to(DATASET_DIR).parts[0]

    print(f"\n[{index}/{len(files)}] {label}/{path.name}")

    try:
        if label not in LABELS:
            raise ValueError("Invalid label")

        sample_rate, audio = wavfile.read(path)

        if (
            sample_rate != 16000
            or audio.ndim != 1
            or audio.dtype != np.int16
            or len(audio) != 80000
        ):
            raise ValueError("Invalid WAV format")

        counts[label] += 1

        audio = audio.astype(np.float32) / 32768.0

        start = time.perf_counter()

        inputs = processor.feature_extractor(
            audio,
            sampling_rate=sample_rate,
            return_tensors="pt",
            padding="max_length",
        )

        input_features = inputs.input_features

        with torch.inference_mode():

            outputs = encoder(
                input_features=input_features,
                return_dict=True,
            )

            hidden = outputs.last_hidden_state

            valid_frames = min(
                hidden.shape[1],
                (len(audio) + 319) // 320,
            )

            embedding = hidden[:, :valid_frames].mean(dim=1)

        elapsed = time.perf_counter() - start

        if not torch.isfinite(embedding).all().item():
            raise ValueError("Invalid feature values")

        print(f"  Input shape   : {tuple(input_features.shape)}")
        print(f"  Encoder shape : {tuple(hidden.shape)}")
        print(f"  Valid frames  : {valid_frames}")
        print(f"  Embedding     : {tuple(embedding.shape)}")
        print(f"  Processing    : {elapsed:.3f}s")
        print("  Result        : PASS")

        times.append(elapsed)
        passed += 1

    except Exception as error:
        print(f"  Result: FAIL - {error}")
        failed += 1

print("\n[4/4] TEST SUMMARY")
print("=" * 65)

for label, count in counts.items():
    print(f"{label}: {count}")

print(f"Total: {len(files)}")
print(f"PASS : {passed}")
print(f"FAIL : {failed}")

if times:
    print(f"Mean processing: {np.mean(times):.3f}s")

if passed == 12 and failed == 0 and all(
    count == 3 for count in counts.values()
):
    print("RESULT: WHISPER ENCODER READY")
else:
    print("RESULT: REVIEW REQUIRED")

print("No model training performed.")
print("No commands sent to ESP32.")
