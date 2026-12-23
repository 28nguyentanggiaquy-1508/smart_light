import 'dart:js_interop';
import 'dart:typed_data';
@JS('bienRecordAudio910b')
external JSPromise<JSUint8Array> _record();
@JS('bienCancelAudio910b')
external void _cancel();
Future<Uint8List> recordBienAudio() async => (await _record().toDart).toDart;
void cancelBienAudio() { try { _cancel(); } catch (_) {} }

@JS('bienBeginVoiceAudio910f4')
external JSPromise<JSBoolean> _beginVoice();
@JS('bienEndVoiceAudio910f4')
external void _endVoice();
Future<void> beginBienVoiceAudio() async {
  if (!(await _beginVoice().toDart).toDart) throw StateError('Audio unavailable');
}
void endBienVoiceAudio() { try { _endVoice(); } catch (_) {} }
