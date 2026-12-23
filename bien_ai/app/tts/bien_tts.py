
import io
import time
import wave
import winsound
from pathlib import Path

from piper_tts import PiperVoice


ROOT = Path(__file__).resolve().parents[2]

MODEL_PATH = (
    ROOT / "models" / "piper_vi"
    / "vi_VN-vais1000-medium.onnx"
)


class BienTTS:

    def __init__(self):
        if not MODEL_PATH.is_file():
            raise FileNotFoundError(MODEL_PATH)

        start = time.perf_counter()

        self.voice = PiperVoice.load(
            str(MODEL_PATH)
        )

        self.load_seconds = (
            time.perf_counter() - start
        )

    def synthesize(self, text: str):

        text = text.strip()

        if not text:
            raise ValueError("Empty text")

        if len(text) > 1000:
            raise ValueError("Text too long")

        buffer = io.BytesIO()
        start = time.perf_counter()

        with wave.open(buffer, "wb") as wav:
            self.voice.synthesize_wav(
                text, wav
            )

        elapsed = time.perf_counter() - start
        audio = buffer.getvalue()

        with wave.open(io.BytesIO(audio), "rb") as wav:
            duration = (
                wav.getnframes()
                / wav.getframerate()
            )

        if duration <= 0:
            raise RuntimeError("Empty audio")

        return audio, {
            "latency": elapsed,
            "duration": duration,
            "rtf": elapsed / duration,
        }

    def speak(self, text: str):

        audio, metrics = self.synthesize(text)

        winsound.PlaySound(
            audio,
            winsound.SND_MEMORY
        )

        return metrics
