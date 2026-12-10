// Phase 11A: Android microphone + local VAD/ASR preview only.
// Run with flutter run -t lib/voice_mobile_smoke.dart.
// No MQTT, BLE, network requests or real device commands.
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:record/record.dart';
import 'package:sherpa_onnx/sherpa_onnx.dart' as sherpa;

void main() => runApp(const MaterialApp(home: VoiceSmokePage()));

class VoiceSmokePage extends StatefulWidget {
  const VoiceSmokePage({super.key});
  @override
  State<VoiceSmokePage> createState() => _VoiceSmokePageState();
}

class _VoiceSmokePageState extends State<VoiceSmokePage> {
  bool busy = false;
  String status = 'Chọn kiểm tra im lặng hoặc thu âm 5 giây.';
  final recorder = AudioRecorder();

  Future<String> copyAsset(Directory dir, String relative) async {
    final data = await rootBundle.load('assets/voice/$relative');
    final file = File('${dir.path}/$relative');
    await file.parent.create(recursive: true);
    await file.writeAsBytes(data.buffer.asUint8List(data.offsetInBytes, data.lengthInBytes));
    return file.path;
  }

  // Verify actual PCM format instead of assuming the requested microphone format.
  Float32List readPcm(Uint8List bytes) {
    if (bytes.length < 44) throw const FormatException('WAV quá ngắn');
    final b = ByteData.sublistView(bytes);
    String id(int offset) => ascii.decode(bytes.sublist(offset, offset + 4));
    if (id(0) != 'RIFF' || id(8) != 'WAVE') throw const FormatException('Không phải RIFF WAV');
    int? format, channels, rate, bits, start, size;
    for (var offset = 12; offset + 8 <= bytes.length;) {
      final name = id(offset);
      final length = b.getUint32(offset + 4, Endian.little);
      final p = offset + 8;
      if (length > bytes.length - p) throw const FormatException('WAV chunk không hợp lệ');
      if (name == 'fmt ' && length >= 16) {
        format = b.getUint16(p, Endian.little);
        channels = b.getUint16(p + 2, Endian.little);
        rate = b.getUint32(p + 4, Endian.little);
        bits = b.getUint16(p + 14, Endian.little);
      } else if (name == 'data') {
        start = p;
        size = length;
      }
      offset = p + length + (length.isOdd ? 1 : 0);
    }
    if (format != 1 || channels != 1 || rate != 16000 || bits != 16 ||
        start == null || size == null || size.isOdd) {
      throw FormatException('Yêu cầu PCM16 mono 16000 Hz; thực tế: $format/$channels/$rate/$bits');
    }
    final n = size ~/ 2;
    // Bound timing jitter. Do not resample or normalize gain in this diagnostic.
    if (n < 76800 || n > 83200) throw FormatException('Độ dài ngoài 4.8–5.2 giây: $n samples');
    final audio = Float32List(80000);
    for (var i = 0; i < n && i < audio.length; i++) {
      audio[i] = b.getInt16(start + i * 2, Endian.little) / 32768.0;
    }
    debugPrint('[VOICE_SMOKE] PCM actual=$n padded/truncated=80000 rate=$rate');
    return audio;
  }

  Future<void> run({required bool silence}) async {
    if (busy) return;
    setState(() { busy = true; status = 'Đang chuẩn bị mô hình…'; });
    Directory? temp;
    sherpa.VoiceActivityDetector? vad;
    sherpa.OfflineRecognizer? recognizer;
    sherpa.OfflineStream? stream;
    bool recording = false;
    try {
      sherpa.initBindings();
      debugPrint('[VOICE_SMOKE] Sherpa=${sherpa.getVersion()} ORT=${sherpa.getOnnxruntimeVersion()}');
      final config = jsonDecode(await rootBundle.loadString('assets/voice/config.json')) as Map<String, dynamic>;
      if (config['sample_rate'] != 16000 || config['clip_samples'] != 80000) {
        throw const FormatException('Unexpected export config');
      }
      final dir = await Directory.systemTemp.createTemp('voice_smoke_');
      temp = dir;
      final vadPath = await copyAsset(dir, 'silero_vad.onnx');
      final encoder = await copyAsset(dir, 'gipformer/encoder.int8.onnx');
      final decoder = await copyAsset(dir, 'gipformer/decoder.int8.onnx');
      final joiner = await copyAsset(dir, 'gipformer/joiner.int8.onnx');
      final tokens = await copyAsset(dir, 'gipformer/tokens.txt');
      final v = config['vad'] as Map<String, dynamic>;
      final g = config['gipformer'] as Map<String, dynamic>;
      final window = v['window_size'] as int;
      vad = sherpa.VoiceActivityDetector(
        config: sherpa.VadModelConfig(
          sileroVad: sherpa.SileroVadModelConfig(
            model: vadPath, threshold: (v['threshold'] as num).toDouble(),
            minSpeechDuration: (v['min_speech_duration'] as num).toDouble(),
            minSilenceDuration: (v['min_silence_duration'] as num).toDouble(),
            maxSpeechDuration: (v['max_speech_duration'] as num).toDouble(), windowSize: window),
          sampleRate: 16000, numThreads: 1, debug: false),
        bufferSizeInSeconds: 30.0);
      recognizer = sherpa.OfflineRecognizer(sherpa.OfflineRecognizerConfig(
        feat: sherpa.FeatureConfig(sampleRate: 16000, featureDim: g['feature_dim'] as int),
        model: sherpa.OfflineModelConfig(
          transducer: sherpa.OfflineTransducerModelConfig(encoder: encoder, decoder: decoder, joiner: joiner),
          tokens: tokens, numThreads: 4, debug: false),
        decodingMethod: g['decoding_method'] as String, maxActivePaths: g['max_active_paths'] as int));
      debugPrint('[VOICE_SMOKE] VAD + Gipformer load PASS');
      Float32List audio;
      if (silence) {
        audio = Float32List(80000);
      } else {
        if (!await recorder.hasPermission()) throw StateError('Chưa cấp quyền microphone');
        if (!mounted) return;
        setState(() => status = 'Đang thu 5 giây. Nói sau 1 giây, kết thúc trước giây thứ 4.');
        final path = '${dir.path}/capture.wav';
        await recorder.start(const RecordConfig(encoder: AudioEncoder.wav,
          sampleRate: 16000, numChannels: 1, autoGain: false, echoCancel: false, noiseSuppress: false), path: path);
        recording = true;
        await Future<void>.delayed(const Duration(seconds: 5));
        final saved = await recorder.stop();
        recording = false;
        if (saved == null) throw StateError('Không nhận được file WAV');
        audio = readPcm(await File(saved).readAsBytes());
      }
      if (!mounted) return;
      setState(() => status = 'Đang nhận diện offline…');
      await Future<void>.delayed(const Duration(milliseconds: 50));
      final sw = Stopwatch()..start();
      var speech = false;
      vad.reset();
      for (var offset = 0; offset < audio.length; offset += window) {
        final chunk = Float32List(window);
        final end = (offset + window < audio.length) ? offset + window : audio.length;
        chunk.setRange(0, end - offset, audio, offset);
        vad.acceptWaveform(chunk);
        while (!vad.isEmpty()) { speech = true; vad.pop(); }
      }
      vad.flush();
      while (!vad.isEmpty()) { speech = true; vad.pop(); }
      var transcript = '';
      var intent = speech ? 'unknown' : 'silence';
      if (speech) {
        stream = recognizer.createStream();
        stream.acceptWaveform(samples: audio, sampleRate: 16000);
        recognizer.decode(stream);
        transcript = recognizer.getResult(stream).text.trim();
        // Exact-match preview; no fuzzy matching and no action callback.
        // Full Unicode NFC normalization is deferred to production integration.
        final normalized = transcript.toLowerCase().trim().replaceAll(RegExp(r'\s+'), ' ');
        final allow = config['vietnamese_allowlist'] as Map<String, dynamic>;
        intent = allow[normalized] as String? ?? 'unknown';
      }
      sw.stop();
      if (silence && speech) throw StateError('Synthetic silence was not rejected');
      final output = 'Speech: $speech\nTranscript: $transcript\nPreview: $intent\nInference: ${sw.elapsedMilliseconds} ms\nKhông gửi lệnh thiết bị.';
      debugPrint('[VOICE_SMOKE] ${output.replaceAll('\n', ' | ')}');
      if (mounted) setState(() => status = output);
    } catch (e) {
      debugPrint('[VOICE_SMOKE] FAIL: $e');
      if (mounted) setState(() => status = 'FAIL: $e');
    } finally {
      if (recording) { try { await recorder.stop(); } catch (_) {} }
      stream?.free();
      recognizer?.free();
      vad?.free();
      if (temp != null) { try { await temp.delete(recursive: true); } catch (_) {} }
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  void dispose() { recorder.dispose(); super.dispose(); }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Smart Light – Voice Lab')),
    body: SafeArea(child: Padding(padding: const EdgeInsets.all(24), child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text('Offline VAD + Gipformer · Preview only'),
        const SizedBox(height: 20),
        FilledButton(onPressed: busy ? null : () => run(silence: true), child: const Text('Kiểm tra im lặng')),
        FilledButton(onPressed: busy ? null : () => run(silence: false), child: const Text('Thu âm 5 giây')),
        if (busy) const LinearProgressIndicator(),
        const SizedBox(height: 20),
        Expanded(child: SingleChildScrollView(child: SelectableText(status))),
      ],
    ))),
  );
}
