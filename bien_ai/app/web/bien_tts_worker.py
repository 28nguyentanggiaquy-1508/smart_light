"""One-shot Piper worker. WAV only on stdout; never play on the server."""
import contextlib
import json
import sys


def main():
    try:
        data = json.loads(sys.stdin.buffer.read(4097).decode('utf-8'))
        if type(data) is not dict or set(data) != {'text'} or type(data['text']) is not str or not 0 < len(data['text'].strip()) <= 600:
            raise ValueError('invalid input')
        with contextlib.redirect_stdout(sys.stderr):
            from app.tts.bien_tts import BienTTS
            wav, _metrics = BienTTS().synthesize(data['text'].strip())
        if not isinstance(wav, bytes): raise TypeError('expected WAV bytes')
        sys.stdout.buffer.write(wav)
        sys.stdout.buffer.flush()
        return 0
    except Exception:
        print('TTS worker failed; check installed BienTTS.synthesize()', file=sys.stderr)
        return 1
if __name__ == '__main__': sys.exit(main())
