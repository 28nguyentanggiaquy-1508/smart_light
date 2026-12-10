
from pathlib import Path
from huggingface_hub import hf_hub_download

BASE_DIR = Path(__file__).resolve().parent

MODEL_ID = "g-group-ai-lab/gipformer1.5-68M-rnnt"

MODEL_DIR = BASE_DIR / "models" / "gipformer1.5-int8"

REVISION = "dd9227dcd8705c13f33bdbe59728d546ab94480f"

FILES = [
    "encoder.int8.onnx",
    "decoder.int8.onnx",
    "joiner.int8.onnx",
    "tokens.txt",
    "config.json",
    "bpe.model",
    "README.md",
]

MODEL_DIR.mkdir(parents=True, exist_ok=True)

print("=" * 65)
print("SMART LIGHT - GIPFORMER 1.5 INT8 SETUP")
print("=" * 65)

print(f"Model: {MODEL_ID}")
print(f"Revision: {REVISION}")
print(f"Directory: {MODEL_DIR}")

for index, filename in enumerate(FILES, start=1):

    print(f"\n[{index}/{len(FILES)}] Downloading {filename}")

    path = Path(
        hf_hub_download(
            repo_id=MODEL_ID,
            filename=filename,
            revision=REVISION,
            local_dir=MODEL_DIR,
        )
    )

    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError(f"Invalid file: {filename}")

    size = path.stat().st_size / (1024 ** 2)

    print(f"Saved: {filename}")
    print(f"Size: {size:.2f} MiB")

total_size = sum(
    (MODEL_DIR / name).stat().st_size
    for name in FILES
)

print("\n" + "=" * 65)
print(f"Total size: {total_size / 1024**2:.2f} MiB")
print("RESULT: GIPFORMER DOWNLOAD SUCCESS")
print("=" * 65)
