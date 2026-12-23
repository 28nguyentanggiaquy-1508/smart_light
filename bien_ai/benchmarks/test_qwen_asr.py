
import os

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

import time
from pathlib import Path

import numpy as np
import sounddevice as sd
import torch

from transformers import (
    AutoProcessor,
    AutoModelForMultimodalLM,
)

ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = ROOT / "models" / "Qwen3-ASR-0.6B-hf"

SAMPLE_RATE = 16000
DURATION = 6

torch.set_num_threads(6)

print("Đang tải Qwen3-ASR...")
start = time.perf_counter()

processor = AutoProcessor.from_pretrained(
    str(MODEL_PATH),
    local_files_only=True,
)

model = AutoModelForMultimodalLM.from_pretrained(
    str(MODEL_PATH),
    dtype=torch.float32,
    local_files_only=True,
).to("cpu").eval()

print(
    f"Model loaded: "
    f"{time.perf_counter() - start:.2f}s"
)

print("\nBiển AI - Kiểm thử ASR offline")
print("Enter: thu âm 6 giây")
print("q: thoát chương trình")

while True:

    command = input("\nSẵn sàng: ").strip()

    if command.lower() == "q":
        break

    print("Đang thu âm...")

    audio = sd.rec(
        int(SAMPLE_RATE * DURATION),
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="float32",
    )

    sd.wait()

    audio = np.asarray(audio).reshape(-1)

    print("Đã thu âm. Đang nhận diện...")

    start = time.perf_counter()

    with torch.inference_mode():

        inputs = processor.apply_transcription_request(
            audio=audio,
            language="vi",
        ).to(model.device, model.dtype)

        output_ids = model.generate(
            **inputs,
            max_new_tokens=128,
            do_sample=False,
        )

        generated_ids = output_ids[
            :, inputs["input_ids"].shape[1]:
        ]

        text = processor.decode(
            generated_ids,
            return_format="transcription_only",
        )[0]

    elapsed = time.perf_counter() - start

    print(f"\nNhận diện: {text}")
    print(f"ASR latency: {elapsed:.2f}s")
    print(f"RTF: {elapsed / DURATION:.3f}")
    print("-" * 60)
