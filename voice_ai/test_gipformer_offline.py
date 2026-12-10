
import os
import time
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"

import numpy as np
import sherpa_onnx
from scipy.io import wavfile

BASE_DIR = Path(__file__).resolve().parent

MODEL_DIR = BASE_DIR / "models" / "gipformer1.5-int8"
DATASET_DIR = BASE_DIR / "dataset" / "pilot_v2"

print("=" * 65)
print("SMART LIGHT - GIPFORMER OFFLINE TEST")
print("=" * 65)

print("\n[1/3] Checking model files...")

required = [
    "encoder.int8.onnx",
    "decoder.int8.onnx",
    "joiner.int8.onnx",
    "tokens.txt",
]

for filename in required:
    path = MODEL_DIR / filename

    if not path.is_file() or path.stat().st_size == 0:
        raise FileNotFoundError(path)

    print(f"[PASS] {filename}")

print("\n[2/3] Loading offline recognizer...")

recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
    encoder=str(MODEL_DIR / "encoder.int8.onnx"),
    decoder=str(MODEL_DIR / "decoder.int8.onnx"),
    joiner=str(MODEL_DIR / "joiner.int8.onnx"),
    tokens=str(MODEL_DIR / "tokens.txt"),
    num_threads=4,
    sample_rate=16000,
    feature_dim=80,
    decoding_method="modified_beam_search",
    max_active_paths=4,
)

print("OFFLINE MODEL LOAD: PASS")

print("\n[3/3] Testing Vietnamese voice commands...")

tests = [
    (
        "turn_on/pilot02/e6759de8b1ae4182.wav",
        "Mở đèn",
    ),
    (
        "turn_on/pilot02/b250f86b9f314164.wav",
        "Bật đèn",
    ),
    (
        "turn_off/pilot02/a96ab77476504e3d.wav",
        "Tắt đèn",
    ),
]

for relative_path, reference in tests:

    path = DATASET_DIR / relative_path

    if not path.is_file():
        raise FileNotFoundError(path)

    sample_rate, audio = wavfile.read(path)

    if (
        sample_rate != 16000
        or audio.ndim != 1
        or audio.dtype != np.int16
        or len(audio) != 80000
    ):
        raise ValueError(f"Invalid WAV: {path}")

    audio = audio.astype(np.float32) / 32768.0

    start = time.perf_counter()

    stream = recognizer.create_stream()

    stream.accept_waveform(sample_rate, audio)

    recognizer.decode_stream(stream)

    elapsed = time.perf_counter() - start

    print(f"\nFile: {path.name}")
    print(f"Reference: {reference}")
    print(f"Gipformer: {stream.result.text}")
    print(f"Processing: {elapsed:.3f}s")

print("\n" + "=" * 65)
print("RESULT: GIPFORMER OFFLINE INFERENCE COMPLETED")
print("Recognition quality requires further evaluation.")
print("No commands sent to MQTT or BLE.")
print("=" * 65)
