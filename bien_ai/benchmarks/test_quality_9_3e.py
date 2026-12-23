"""Real server benchmark, using a temporary synthetic profile, not personal DB."""
from collections import Counter
import sys
import tempfile
import time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.llm.bien_chat import BienChat
from app.memory.bien_memory import MemoryStore

QUESTIONS=[
    'Biển ơi, bạn tên gì?',
    'Biển bao nhiêu tuổi?',
    'Biển thích màu gì?',
    'Bạn có nhớ tôi thích màu gì không?',
    'Trời tối quá, bật đèn giúp tôi.',
    'Tôi vừa yêu cầu bạn làm gì?',
    'Đừng bật đèn nhé.',
    'Tôi đang nói đến thiết bị nào?',
    'Tôi muốn nói chuyện về một chủ đề khác. Bạn hãy giải thích MQTT là gì.',
    'Hãy giải thích sự khác nhau giữa Wi-Fi và Internet trong hai câu.',
    'Thôi, kết thúc cuộc trò chuyện.'
]
with tempfile.TemporaryDirectory() as tmp:
    store=MemoryStore(Path(tmp)/'test.sqlite3')
    store.set('favorite_color','Xanh Navy')
    chat=BienChat(ROOT,store)
    times=[];speeds=[];routes=Counter()
    for i,q in enumerate(QUESTIONS,1):
        t=time.perf_counter();a=chat.ask(q);elapsed=time.perf_counter()-t
        speed=chat.last_timings.get('predicted_per_second')
        print(f'\n{i:02d}. {q}\nBiển: {a}\nRoute: {chat.last_route} | Latency: {elapsed:.2f}s')
        if chat.last_route in ('llm','rejected'):
            times.append(elapsed)
            if isinstance(speed,(int,float)) and speed>0: speeds.append(speed)
        routes[chat.last_route] += 1
        if speed: print(f'Speed: {speed:.2f} tokens/s')
    print(f'\nCompleted: {len(QUESTIONS)}/{len(QUESTIONS)} | Routes: {dict(routes)}')
    if times: print(f'Average LLM latency: {sum(times)/len(times):.2f}s')
    if speeds: print(f'Average LLM speed: {sum(speeds)/len(speeds):.2f} tokens/s')
    print('Manual semantic review required; completion is not a quality PASS.')
