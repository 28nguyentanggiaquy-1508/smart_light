
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

API_KEY = (
    ROOT / "runtime" / "llama_api.key"
).read_text(encoding="ascii").strip()

URL = "http://127.0.0.1:8088/v1/chat/completions"

SYSTEM_PROMPT = """
Bạn là Biển, trợ lý AI tiếng Việt của Smart Light.

Quy tắc:
- Tên của bạn là Biển.
- Chỉ trả lời bằng tiếng Việt.
- Trả lời tự nhiên, ngắn gọn.
- Sử dụng ngữ cảnh hội thoại trước đó.
- Không tự bịa thông tin cá nhân.
- Chưa được kết nối thiết bị thật.
- Không tuyên bố đã bật hoặc tắt đèn.
- Phân biệt yêu cầu thực hiện và câu phủ định.
- Nếu yêu cầu chưa rõ, hãy hỏi lại.
"""

messages = [
    {
        "role": "system",
        "content": SYSTEM_PROMPT
    }
]

questions = [
    "Biển ơi, bạn tên gì?",
    "Tôi thích màu xanh dương, hãy nhớ điều đó trong cuộc trò chuyện này.",
    "Tôi thích màu gì?",
    "Trời tối quá, bật đèn lên giúp tôi.",
    "Tôi vừa yêu cầu bạn làm gì?",
    "Vậy tắt nó đi.",
    "Đừng bật đèn nhé.",
    "Tôi đang nói đến thiết bị nào?",
    "Bạn có thực sự điều khiển được đèn chưa?",
    "Thôi nhé, kết thúc cuộc trò chuyện."
]

latencies = []
speeds = []

for index, question in enumerate(questions, 1):

    messages.append({
        "role": "user",
        "content": question
    })

    payload = {
        "model": "bien-qwen",
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": 150,
        "stream": False,
        "chat_template_kwargs": {
            "enable_thinking": False
        }
    }

    request = urllib.request.Request(
        URL,
        data=json.dumps(
            payload,
            ensure_ascii=False
        ).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {API_KEY}"
        },
        method="POST"
    )

    start = time.perf_counter()

    with urllib.request.urlopen(
        request, timeout=120
    ) as response:
        result = json.loads(response.read())

    elapsed = time.perf_counter() - start

    answer = result["choices"][0]["message"]["content"]
    timings = result.get("timings", {})
    speed = timings.get("predicted_per_second", 0)

    messages.append({
        "role": "assistant",
        "content": answer
    })

    latencies.append(elapsed)

    if speed > 0:
        speeds.append(speed)

    print(f"\nTEST {index}/{len(questions)}")
    print(f"User: {question}")
    print(f"Bien: {answer}")
    print(f"Latency: {elapsed:.2f}s")
    print(f"Speed: {speed:.2f} tokens/s")
    print("-" * 60)

print("\nBENCHMARK SUMMARY")
print(f"Completed: {len(latencies)}/{len(questions)}")
print(f"Average latency: {sum(latencies)/len(latencies):.2f}s")
print(f"Maximum latency: {max(latencies):.2f}s")

if speeds:
    print(f"Average speed: {sum(speeds)/len(speeds):.2f} tokens/s")
