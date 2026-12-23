
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.tts.bien_tts import BienTTS


sentences = [
    "Xin chào, tôi là Biển.",
    "Tôi đang lắng nghe bạn.",
    "Bạn muốn bật đèn phải không?",
    "Bạn muốn tắt đèn phải không?",
    "Được, tôi sẽ không bật đèn.",
    "Bạn thích màu xanh navy.",
    "Wi-Fi là công nghệ mạng không dây.",
    "Hiện tại tôi chưa kết nối với thiết bị.",
    "Cuộc trò chuyện đã kết thúc.",
    "Chúc bạn một ngày vui vẻ.",
]

tts = BienTTS()

print(f"Model loaded: {tts.load_seconds:.2f}s")

results = []

for index, text in enumerate(sentences, 1):

    input("\nNhấn Enter để nghe câu tiếp theo...")

    print(f"\nTEST {index}/{len(sentences)}")
    print(f"Text: {text}")

    metrics = tts.speak(text)
    results.append(metrics)

    print(f"TTS latency: {metrics['latency']:.3f}s")
    print(f"Audio duration: {metrics['duration']:.3f}s")
    print(f"RTF: {metrics['rtf']:.3f}")

print("\nBENCHMARK SUMMARY")
print(f"Completed: {len(results)}/{len(sentences)}")

print(
    "Average latency:",
    round(sum(x["latency"] for x in results)
          / len(results), 3)
)

print(
    "Average RTF:",
    round(sum(x["rtf"] for x in results)
          / len(results), 3)
)

while True:
    text = input("\nNhập câu muốn Biển nói (q: thoát): ").strip()

    if text.lower() == "q":
        break

    if not text:
        continue

    metrics = tts.speak(text)
    print(metrics)
