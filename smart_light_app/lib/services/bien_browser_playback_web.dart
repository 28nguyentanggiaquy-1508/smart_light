import 'dart:js_interop';
import 'dart:typed_data';
@JS('bienPlayWav910c')
external JSPromise<JSBoolean> _play(JSUint8Array bytes);
@JS('bienStopPlayback910c')
external void _stop();
Future<void> playBienWav(Uint8List wav) async { await _play(wav.toJS).toDart; }
void stopBienWav() { try { _stop(); } catch (_) {} }
