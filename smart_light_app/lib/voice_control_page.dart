// Voice Control V2: automatic startup check; automatic VI/EN handoff.
// Run with flutter run -t lib/voice_control_page.dart for standalone preview.
// No MQTT, BLE, network requests or real device commands.
// Parent receives an accepted turn_on/turn_off via Navigator.push<String>.
import 'dart:convert';
import 'dart:io';
import 'dart:isolate';
import 'dart:math' as math;
import 'package:onnxruntime/onnxruntime.dart' as ort;
import 'dart:typed_data';
import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:record/record.dart';
import 'package:sherpa_onnx/sherpa_onnx.dart' as sherpa;

// Fixed Whisper frontend: centered STFT, periodic Hann, mel power, log floor.
// Runs in a worker isolate; deliberately uses direct DFT for this parity prototype.
Float32List floatsLE(Uint8List bytes) {
  if (bytes.length % 4 != 0) throw const FormatException('Invalid float asset');
  final b = ByteData.sublistView(bytes);
  return Float32List.fromList(List<double>.generate(bytes.length ~/ 4,
      (i) => b.getFloat32(i * 4, Endian.little)));
}

Float32List whisperMel(Float32List audio, Float32List filters, bool transposed) {
  const n = 400, hop = 160, bins = 201, frames = 3000, mels = 80;
  if (audio.length != 80000 || filters.length != bins * mels) {
    throw const FormatException('Unexpected frontend input');
  }
  final re = Float64List(bins * n), im = Float64List(bins * n);
  for (var j = 0; j < n; j++) {
    final w = 0.5 - 0.5 * math.cos(2 * math.pi * j / n);
    for (var k = 0; k < bins; k++) {
      final a = 2 * math.pi * k * j / n;
      re[k * n + j] = w * math.cos(a);
      im[k * n + j] = -w * math.sin(a);
    }
  }
  final logs = Float32List(mels * frames)..fillRange(0, mels * frames, -10.0);
  var peak = -10.0;
  final x = Float64List(n), power = Float64List(bins);
  // Remaining frames of the 480000-sample zero-padded signal are all zero.
  for (var t = 0; t < frames && t * hop - n ~/ 2 < audio.length; t++) {
    var nonzero = false;
    for (var j = 0; j < n; j++) {
      var i = t * hop + j - n ~/ 2;
      if (i < 0) i = -i; // reflect at beginning, not at end of 5s clip
      x[j] = i < audio.length ? audio[i] : 0.0;
      if (x[j] != 0) nonzero = true;
    }
    if (!nonzero) continue;
    for (var k = 0; k < bins; k++) {
      var r = 0.0, q = 0.0;
      final off = k * n;
      for (var j = 0; j < n; j++) {
        r += x[j] * re[off + j];
        q += x[j] * im[off + j];
      }
      power[k] = r * r + q * q;
    }
    for (var m = 0; m < mels; m++) {
      var energy = 0.0;
      for (var k = 0; k < bins; k++) {
        energy += power[k] * filters[transposed ? m * bins + k : k * mels + m];
      }
      final log = math.log(math.max(energy, 1e-10)) / math.ln10;
      logs[m * frames + t] = log;
      if (log > peak) peak = log;
    }
  }
  for (var i = 0; i < logs.length; i++) {
    logs[i] = (math.max(logs[i], peak - 8.0) + 4.0) / 4.0;
  }
  return logs;
}

double maxError(List<double> a, List<double> b) {
  if (a.length != b.length) throw const FormatException('Parity size mismatch');
  var error = 0.0;
  for (var i = 0; i < a.length; i++) {
    if (!a[i].isFinite || !b[i].isFinite) throw const FormatException('Nonfinite tensor');
    error = math.max(error, (a[i] - b[i]).abs());
  }
  return error;
}

// The Dart-only binding opens the same libonnxruntime.so as sherpa.
Map<String, Object> whisperWorker(Map<String, Object> args) {
  final sw = Stopwatch()..start();
  final mel = whisperMel(args['audio'] as Float32List, args['filters'] as Float32List,
      args['transposed'] as bool);
  final melMs = sw.elapsedMilliseconds;
  final expectedMel = args['expectedMel'] as Float32List?;
  final melError = expectedMel == null ? 0.0 : maxError(mel, expectedMel);
  if (melError > 0.003) throw StateError('Frontend parity FAIL: $melError');
  final runtime = ort.OrtEnv.version;
  if (runtime != args['runtime']) throw StateError('ORT mismatch: $runtime');
  ort.OrtEnv.instance.init();
  ort.OrtSessionOptions? options;
  ort.OrtSession? session;
  ort.OrtValueTensor? input;
  ort.OrtRunOptions? run;
  List<ort.OrtValue?>? outputs;
  try {
    options = ort.OrtSessionOptions()..setIntraOpNumThreads(4)..setInterOpNumThreads(1);
    session = ort.OrtSession.fromFile(File(args['model'] as String), options);
    if (session.inputNames.length != 1 || session.inputNames.single != 'mel' ||
        session.outputNames.length != 1 || session.outputNames.single != 'probabilities') {
      throw StateError('Unexpected ONNX model interface');
    }
    input = ort.OrtValueTensor.createTensorWithDataList(mel, [1, 80, 3000]);
    run = ort.OrtRunOptions();
    final inference = Stopwatch()..start();
    outputs = session.run(run, {'mel': input});
    inference.stop();
    final value = outputs.single?.value;
    if (value is! List || value.length != 1 || value.single is! List) {
      throw const FormatException('Expected output [1,4]');
    }
    final p = (value.single as List).map((v) => (v as num).toDouble()).toList();
    if (p.length != 4 || p.any((v) => !v.isFinite || v < 0 || v > 1) ||
        (p.reduce((a,b) => a+b)-1).abs() > 0.001) {
      throw const FormatException('Invalid probabilities');
    }
    final expected = args['expectedProb'] as Float32List?;
    final pError = expected == null ? 0.0 : maxError(p, expected);
    int top(List<double> values) {
      var best = 0;
      for (var i = 1; i < values.length; i++) {
        if (values[i] > values[best]) best = i;
      }
      return best;
    }
    if (pError > 0.003 || (expected != null && top(p) != top(expected))) {
      throw StateError('ONNX parity FAIL: $pError');
    }
    return {'p':p, 'runtime':runtime, 'melError':melError, 'pError':pError,
      'melMs':melMs, 'inferenceMs':inference.elapsedMilliseconds, 'totalMs':sw.elapsedMilliseconds};
  } finally {
    outputs?.forEach((v) => v?.release());
    run?.release(); input?.release(); session?.release(); options?.release();
    ort.OrtEnv.instance.release();
  }
}

// Keep the closure outside widget State: capture only sendable worker arguments.
Future<Map<String, Object>> runWhisperInIsolate(Map<String, Object> args) {
  return Isolate.run(() => whisperWorker(args));
}

// Standalone route test: displays the selected intent but never sends it.
void main() => runApp(MaterialApp(home: Builder(builder: (context) => Scaffold(
  appBar: AppBar(title: const Text('Smart Light – Voice Control Test')),
  body: Center(child: FilledButton(
    child: const Text('Mở Voice Control'),
    onPressed: () async {
      final intent = await Navigator.of(context).push<String>(MaterialPageRoute<String>(
        builder: (_) => const VoiceControlPage(returnSelection: true),
      ));
      if (!context.mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text('Kết quả: ${intent ?? "cancel"} · Không gửi thiết bị'),
      ));
    },
  )),
))));

class VoiceControlPage extends StatefulWidget {
  const VoiceControlPage({super.key, this.returnSelection = false,
    this.autoEnglishDemo = false});
  final bool returnSelection;
  // Retained for compatibility with the existing Home caller.
  final bool autoEnglishDemo;
  @override
  State<VoiceControlPage> createState() => _VoiceControlPageState();
}

class _VoiceControlPageState extends State<VoiceControlPage> with WidgetsBindingObserver {
  bool busy = false;
  static bool _verifiedThisProcess = false;
  bool parityPassed = false;
  bool autoHandoff = false;
  bool englishSelected = false;
  String status = 'Đang chuẩn bị AI…';
  String diagnostics = '';
  bool initializing = true;
  final recorder = AudioRecorder();
  String? candidate;
  DateTime? candidateAt;
  int foregroundEpoch = 0;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    parityPassed = _verifiedThisProcess;
    initializing = !parityPassed;
    status = parityPassed ? 'Nhấn microphone để nói.' : 'Đang tự kiểm tra AI…';
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && !parityPassed && !busy) _initializeWhisper();
    });
  }

  Future<void> _initializeWhisper() async {
    if (!mounted || busy) return;
    setState(() => initializing = true);
    try {
      await run(silence: false, english: true, fixture: true);
    } finally {
      if (mounted) setState(() => initializing = false);
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.paused || state == AppLifecycleState.detached ||
        state == AppLifecycleState.hidden) {
      foregroundEpoch++;
      if (mounted) setState(() { candidate = null; candidateAt = null; autoHandoff = false; });
    }
  }

  void offerIntent(String intent, int epoch) {
    if (!widget.returnSelection || epoch != foregroundEpoch || !mounted ||
        WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) return;
    if (intent != 'turn_on' && intent != 'turn_off') return;
    candidate = intent;
    candidateAt = DateTime.now();
    autoHandoff = true;
  }

  void confirmIntent() {
    final intent = candidate;
    final at = candidateAt;
    if (!widget.returnSelection || busy || intent == null || at == null || !mounted) return;
    if (DateTime.now().difference(at) > const Duration(seconds: 30)) {
      setState(() {
        candidate = null; candidateAt = null;
        status = 'Lệnh đã hết hạn. Hãy thu âm lại.';
      });
      return;
    }
    if (intent != 'turn_on' && intent != 'turn_off') return;
    if (ModalRoute.of(context)?.isCurrent != true ||
        WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) return;
    setState(() { candidate = null; candidateAt = null; });
    Navigator.of(context).pop<String>(intent);
  }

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

  Future<void> run({required bool silence, bool english = false, bool fixture = false}) async {
    if (busy) return;
    if (english && !fixture && !parityPassed) return;
    if (fixture) { parityPassed = false; _verifiedThisProcess = false; }
    final epoch = foregroundEpoch;
    setState(() { busy = true; candidate = null; candidateAt = null; autoHandoff = false; diagnostics = ''; status = fixture ? 'Đang tự kiểm tra AI…' : 'Đang chuẩn bị mô hình…'; });
    Directory? temp;
    sherpa.VoiceActivityDetector? vad;
    sherpa.OfflineRecognizer? recognizer;
    sherpa.OfflineStream? stream;
    bool recording = false;
    try {
      sherpa.initBindings();
      final runtime = sherpa.getOnnxruntimeVersion();
      debugPrint('[VOICE_V3] Sherpa=${sherpa.getVersion()} ORT=$runtime');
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
      if (fixture) {
        final bytes = await rootBundle.load('assets/voice_test/synthetic_pcm.s16le');
        if (bytes.lengthInBytes != 160000) throw const FormatException('Bad fixture');
        audio = Float32List.fromList(List<double>.generate(80000,
            (i) => bytes.getInt16(i * 2, Endian.little) / 32768.0));
      } else if (silence) {
        audio = Float32List(80000);
      } else {
        if (!await recorder.hasPermission()) throw StateError('Chưa cấp quyền microphone');
        if (!mounted || epoch != foregroundEpoch ||
            WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) return;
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
      if (fixture || (english && speech)) {
        final shape = config['mel_filter_shape'] as List;
        if (config['n_fft'] != 400 || config['hop_length'] != 160 ||
            config['whisper_padding_samples'] != 480000 ||
            config['confidence'] != 0.95 || config['margin'] != 0.45 ||
            jsonEncode(config['feature_shape']) != '[1,80,3000]' ||
            jsonEncode(config['labels']) != '["turn_on","turn_off","unknown","silence"]' ||
            (jsonEncode(shape) != '[201,80]' && jsonEncode(shape) != '[80,201]')) {
          throw const FormatException('Unexpected Whisper frontend config');
        }
        Future<Float32List> loadFloats(String name) async {
          final bytes = await rootBundle.load(name);
          return floatsLE(bytes.buffer.asUint8List(bytes.offsetInBytes, bytes.lengthInBytes));
        }
        final args = <String, Object>{'audio':audio,
          'filters':await loadFloats('assets/voice/frontend/mel_filters.f32le'),
          'transposed':shape.first == 80, 'runtime':runtime,
          'model':await copyAsset(dir, 'whisper_v3_fp32.onnx')};
        if (fixture) {
          args['expectedMel'] = await loadFloats('assets/voice_test/expected_mel.f32le');
          args['expectedProb'] = await loadFloats('assets/voice_test/expected_probabilities.f32le');
        }
        final result = await runWhisperInIsolate(args);
        final p = result['p'] as List<double>;
        final order = [0,1,2,3]..sort((a,b) => p[b].compareTo(p[a]));
        final label = (config['labels'] as List)[order.first] as String;
        final confidence = p[order.first], margin = confidence - p[order[1]];
        final accepted = (label == 'turn_on' || label == 'turn_off') &&
            confidence >= (config['confidence'] as num) && margin >= (config['margin'] as num);
        if (fixture) { parityPassed = true; _verifiedThisProcess = true; }
        final output = '${fixture ? "WHISPER MOBILE FIXTURE PARITY: PASS" : "Whisper V3 Preview"}\n'
            'ORT: ${result["runtime"]}\nSpeech: $speech\n'
            'Raw: $label\nConfidence: ${confidence.toStringAsFixed(4)}\nMargin: ${margin.toStringAsFixed(4)}\n'
            'Probabilities: $p\n'
            '${fixture ? 'Mel error: ${result["melError"]}\nProbability error: ${result["pError"]}\n' : ''}'
            'Mel: ${result["melMs"]} ms | ONNX: ${result["inferenceMs"]} ms | Worker total: ${result["totalMs"]} ms\n'
            'Preview: ${fixture ? "fixture only" : accepted ? label : "reject"}\nKhông gửi lệnh thiết bị.';
        debugPrint('[VOICE_V3] ${output.replaceAll('\n', ' | ')}');
        if (mounted) setState(() {
          diagnostics = output;
          status = fixture ? 'AI đã sẵn sàng. Nhấn microphone để nói.' :
              accepted ? (label == 'turn_on' ? 'Nhận diện: BẬT ĐÈN' : 'Nhận diện: TẮT ĐÈN') :
              'Chưa phân biệt rõ câu lệnh. Hãy nói lại.';
          if (!fixture && speech && accepted) offerIntent(label, epoch);
        });
        return;
      }
      // English without VAD speech never falls through to a different recognizer.
      if (english) {
        if (mounted) setState(() => status = 'Không phát hiện lời nói. REJECT.');
        return;
      }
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
        intent = normalized == 'mở cái đèn lên' ? 'turn_on' : (allow[normalized] as String? ?? 'unknown');
      }
      sw.stop();
      if (silence && speech) throw StateError('Synthetic silence was not rejected');
      final output = 'Speech: $speech\nTranscript: $transcript\nPreview: $intent\nInference: ${sw.elapsedMilliseconds} ms\nKhông gửi lệnh thiết bị.';
      debugPrint('[VOICE_SMOKE] ${output.replaceAll('\n', ' | ')}');
      if (mounted) setState(() {
        diagnostics = output;
        status = silence ? 'Kiểm tra im lặng thành công.' :
            intent == 'turn_on' ? 'Nhận diện: BẬT ĐÈN' :
            intent == 'turn_off' ? 'Nhận diện: TẮT ĐÈN' :
            speech ? 'Không nhận diện được lệnh hợp lệ. Hãy nói lại.' : 'Không phát hiện lời nói.';
        if (!silence && speech) offerIntent(intent, epoch);
      });
    } catch (e) {
      if (fixture) { parityPassed = false; _verifiedThisProcess = false; }
      debugPrint('[VOICE_SMOKE] FAIL: $e');
      if (mounted) setState(() { diagnostics = 'FAIL: $e'; status = fixture ? 'Không thể khởi tạo Whisper. Hãy thử lại.' : 'Không thể nhận diện. Hãy thử lại.'; });
    } finally {
      if (recording) { try { await recorder.stop(); } catch (_) {} }
      stream?.free();
      recognizer?.free();
      vad?.free();
      if (temp != null) { try { await temp.delete(recursive: true); } catch (_) {} }
      if (mounted) {
        setState(() => busy = false);
        // Only real, accepted microphone results can return a command.
        // Never return a fixture, silence, or result from an earlier lifecycle.
        if (!fixture && !silence && autoHandoff && epoch == foregroundEpoch) {
          WidgetsBinding.instance.addPostFrameCallback((_) {
            if (mounted && !busy && autoHandoff && epoch == foregroundEpoch) {
              confirmIntent();
            }
          });
        }
      }
    }
  }

  @override
  void dispose() {
    foregroundEpoch++;
    WidgetsBinding.instance.removeObserver(this);
    recorder.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ready = !busy && !initializing && (!englishSelected || parityPassed);
    return PopScope(
      canPop: !busy && !initializing,
      child: Scaffold(
        appBar: AppBar(title: const Text('Smart Light – Voice Control')),
        body: SafeArea(child: ListView(
          padding: const EdgeInsets.all(24),
          children: [
            Text(initializing ? 'Đang tự kiểm tra AI offline…' :
                parityPassed ? 'Offline AI Ready' : 'Tiếng Việt sẵn sàng · Whisper chưa sẵn sàng'),
            if (busy || initializing) const LinearProgressIndicator(),
            const SizedBox(height: 16),
            Row(children: [
              Expanded(child: ChoiceChip(label: const Text('Tiếng Việt'),
                selected: !englishSelected, onSelected: busy || initializing ? null : (_) => setState(() {
                  englishSelected = false; candidate = null; candidateAt = null; autoHandoff = false;
                }))),
              const SizedBox(width: 12),
              Expanded(child: ChoiceChip(label: const Text('English'),
                selected: englishSelected, onSelected: busy || initializing ? null : (_) => setState(() {
                  englishSelected = true; candidate = null; candidateAt = null; autoHandoff = false;
                }))),
            ]),
            if (!parityPassed && !busy && !initializing)
              OutlinedButton(onPressed: _initializeWhisper, child: const Text('Thử khởi tạo AI lại')),
            const SizedBox(height: 28),
            Center(child: SizedBox(width: 112, height: 112,
              child: FilledButton(onPressed: ready ? () => run(silence: false, english: englishSelected) : null,
                style: FilledButton.styleFrom(shape: const CircleBorder()),
                child: const Icon(Icons.mic, size: 48)))),
            const SizedBox(height: 12),
            const Center(child: Text('Nhấn để nói · Thu âm 5 giây')),
            const SizedBox(height: 24),
            Text(status, textAlign: TextAlign.center),
            const SizedBox(height: 24),
            ExpansionTile(title: const Text('Developer diagnostics'), children: [
              Text(parityPassed ? 'Whisper fixture: PASS' : 'Whisper fixture: chưa PASS'),
              OutlinedButton(onPressed: busy || initializing ? null : () => run(silence: true),
                child: const Text('Kiểm tra im lặng')),
              OutlinedButton(onPressed: busy || initializing ? null : _initializeWhisper,
                child: const Text('Kiểm tra parity lại')),
              SelectableText(diagnostics),
            ]),
          ],
        )),
      ),
    );
  }
}
