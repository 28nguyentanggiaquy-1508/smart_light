from pathlib import Path

import torch
from transformers import (
    WhisperProcessor,
    WhisperForConditionalGeneration,
)

BASE_DIR = Path(__file__).resolve().parent

MODEL_ID = "openai/whisper-tiny"

MODEL_DIR = BASE_DIR / "models" / "whisper-tiny"

MODEL_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 65)
print("SMART LIGHT - WHISPER MODEL SETUP")
print("=" * 65)

print(f"Model: {MODEL_ID}")
print(f"Device: CPU")
print(f"Save directory: {MODEL_DIR}")

print("\n[1/4] Downloading Whisper Processor...")

processor = WhisperProcessor.from_pretrained(
    MODEL_ID
)

print("\n[2/4] Downloading pretrained Whisper Model...")

model = WhisperForConditionalGeneration.from_pretrained(
    MODEL_ID,
    use_safetensors=True,
)

model = model.to("cpu")
model.eval()

print("\n[3/4] Saving model locally...")

processor.save_pretrained(MODEL_DIR)

model.save_pretrained(
    MODEL_DIR,
    safe_serialization=True,
)

print("\n[4/4] Checking model information...")

parameters = sum(
    p.numel() for p in model.parameters()
)

size = sum(
    f.stat().st_size
    for f in MODEL_DIR.rglob("*")
    if f.is_file()
)

print(f"Parameters: {parameters:,}")
print(f"Storage size: {size / 1024**2:.2f} MiB")
print(f"PyTorch: {torch.__version__}")

print("\n" + "=" * 65)
print("RESULT: WHISPER MODEL DOWNLOAD SUCCESS")
print("=" * 65)