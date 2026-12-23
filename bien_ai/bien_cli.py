"""Stage 9.3: local text prototype; memory operations require explicit commands."""
import argparse
import json
from pathlib import Path
import urllib.error
from app.memory.bien_memory import MemoryStore
from app.llm.bien_chat import BienChat

ROOT=Path(__file__).resolve().parent

def main():
    parser=argparse.ArgumentParser(description='Bien AI - stage 9.3')
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('profile')
    sub.add_parser('chat')
    mem=sub.add_parser('memory').add_subparsers(dest='operation',required=True)
    setp=mem.add_parser('set');setp.add_argument('key')
    delete=mem.add_parser('delete');delete.add_argument('key')
    mem.add_parser('list')
    clear=mem.add_parser('clear');clear.add_argument('--yes',action='store_true',required=True)
    args=parser.parse_args()
    if args.command=='profile':
        print(json.dumps(json.loads((ROOT/'config/assistant_profile.json').read_text(encoding='utf-8-sig')),ensure_ascii=False,indent=2))
        return
    store=MemoryStore(ROOT/'data/bien_memory.sqlite3')
    if args.command=='memory':
        if args.operation=='set':
            value=input('Thông tin bạn đồng ý lưu cục bộ (không nhập mật khẩu/token): ')
            store.set(args.key,value);print('Đã lưu.')
        elif args.operation=='delete':
            print('Đã xóa.' if store.delete(args.key) else 'Không có mục này.')
        elif args.operation=='list':
            print(json.dumps(store.list(),ensure_ascii=False,indent=2))
        else:
            store.clear();print('Đã xóa các mục trong bộ nhớ.')
        return
    chat=BienChat(ROOT,store)
    print('Biển AI — hội thoại văn bản cục bộ. /reset: xóa ngữ cảnh phiên; /quit: thoát.')
    while True:
        try:
            question=input('Bạn: ').strip()
        except (EOFError,KeyboardInterrupt):
            print();break
        if question=='/quit':break
        if question=='/reset':chat.reset();print('Đã xóa ngữ cảnh phiên.');continue
        if not question:continue
        try:
            print('Biển:',chat.ask(question))
        except (OSError,ValueError,KeyError,IndexError,TypeError) as exc:
            # Avoid dumping request headers, prompt or token.
            print('Không nhận được phản hồi hợp lệ. Kiểm tra Qwen server và cấu hình. ('+type(exc).__name__+')')

if __name__=='__main__':
    try:
        main()
    except (ValueError,OSError) as exc:
        raise SystemExit('Lỗi: '+str(exc))
