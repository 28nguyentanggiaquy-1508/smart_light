import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:material_ui/material_ui.dart';
import '../services/bien_preview_service.dart';
import '../services/bien_browser_audio.dart';
import '../services/bien_browser_playback.dart';

class BienPreviewPage extends StatefulWidget {
  const BienPreviewPage({super.key});
  @override
  State<BienPreviewPage> createState() => _BienPreviewPageState();
}
class _BienPreviewPageState extends State<BienPreviewPage> with WidgetsBindingObserver {
  final _service = BienPreviewService();
  final _keyInput = TextEditingController();
  final _input = TextEditingController();
  final _scroll = ScrollController();
  final _turns = <({String text, bool user, String? route})>[];
  String? _token;
  String? _error;
  bool _busy = false;
  bool _audioReady = false;
  bool _recording = false;
  bool _playing = false;
  Uint8List? _latestWav;
  bool _voiceActive = false;
  bool _mockMode = false;
  bool _mockBlocked = false;
  Map<String, dynamic>? _mockSnapshot;
  String _mockStatus = 'Chưa kiểm tra';
  Timer? _mockTimer;
  bool _foreground = true;
  int _labEpoch = 0;
  bool _labBlocked = false;
  int _mockEpoch = 0;
  DateTime? _mockSyncedAt;
  Map<String, dynamic>? _lastObserved;

  void _acceptMockSnapshot(Map<String, dynamic> state) {
    final previous = _lastObserved;
    if (previous != null && ((state['commands'] as int) < (previous['commands'] as int) ||
        (state['control_requests'] as int) < (previous['control_requests'] as int) ||
        (state['commands'] == previous['commands'] && state['ram_state'] != previous['ram_state']))) {
      throw StateError('RAM snapshot regression');
    }
    _lastObserved = state;
    _mockSnapshot = state;
    _mockSyncedAt = DateTime.now();
    _mockBlocked = _mockBlocked || state['fault_latched'] == true;
  }

  void _invalidateMock(String status) {
    _mockSnapshot = null;
    _mockSyncedAt = null;
    _mockStatus = status;
  }

  void _pollMock() {
    final token = _token;
    if (!mounted || !_foreground || !_mockMode || _busy || _voiceActive || _mockBlocked || token == null) return;
    unawaited(_refreshMock(token));
  }
  int _voiceGeneration = 0;
  String _voiceStatus = 'Phiên chưa mở';
  Timer? _idleTimer;
  final _voiceHistory = <Map<String, String>>[];

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _mockTimer = Timer.periodic(const Duration(seconds: 3), (_) => _pollMock());
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.hidden || state == AppLifecycleState.paused || state == AppLifecycleState.detached) {
      _foreground = false;
      _labEpoch++;
      _mockEpoch++;
      if (_mockMode && mounted) setState(() => _invalidateMock('Tạm dừng đồng bộ'));
      if (_voiceActive) _endVoice('Đã dừng phiên vì ứng dụng không còn hiển thị.');
    } else if (state == AppLifecycleState.resumed) {
      _foreground = true;
      _pollMock();
    }
  }

  bool _currentVoice(int generation) => mounted && _foreground && _voiceActive && _voiceGeneration == generation;

  void _endVoice(String reason) {
    _voiceGeneration++;
    _idleTimer?.cancel();
    _voiceHistory.clear();
    cancelBienAudio();
    stopBienWav();
    if (BienPreviewService.lanText) endBienVoiceAudio();
    if (mounted) setState(() {
      _voiceActive = false;
      _recording = false;
      _playing = false;
      _voiceStatus = reason;
    });
    // Keep _busy until the previous async operation has actually settled.
  }

  void _armIdle(int generation) {
    _idleTimer?.cancel();
    _idleTimer = Timer(const Duration(seconds: 30), () {
      if (_currentVoice(generation)) _endVoice('Đã kết thúc phiên: 30 giây chưa nhận diện được tiếng nói.');
    });
  }

  void _rememberVoice(String question, String reply) {
    _voiceHistory.add({'user': question, 'assistant': reply});
    while (_voiceHistory.length > 6 || _voiceHistory.fold<int>(0, (n, h) => n + utf8.encode(h['user']! + h['assistant']!).length) > 3800) {
      _voiceHistory.removeAt(0);
    }
  }

  bool _isEndPhrase(String text) {
    final normalized = text.toLowerCase().replaceAll(RegExp(r'[,.!?;:]'), ' ').replaceAll(RegExp(r'\s+'), ' ').trim();
    return const {'kết thúc cuộc trò chuyện', 'kết thúc hội thoại', 'dừng hội thoại', 'thôi biển kết thúc cuộc trò chuyện', 'biển ơi kết thúc cuộc trò chuyện'}.contains(normalized);
  }

  void _scrollToLatest() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && _scroll.hasClients) _scroll.jumpTo(_scroll.position.maxScrollExtent);
    });
  }

  Future<void> _toggleMock(bool enabled) async {
    final token = _token;
    if (_busy || _voiceActive || token == null || !_service.mockReady) return;
    setState(() { _mockEpoch++; _mockMode = enabled; _latestWav = null; _invalidateMock('Chưa kiểm tra'); _error = null; });
    if (!enabled) return;
    await _refreshMock(token);
  }

  Future<void> _refreshMock(String token) async {
    if (_busy || !_foreground || !_mockMode || _mockBlocked || _token != token) return;
    final epoch = _mockEpoch;
    bool current() => mounted && _foreground && _mockMode && _token == token && _mockEpoch == epoch;
    setState(() => _busy = true);
    try {
      final state = await _service.mockState(token);
      if (!current()) return;
      setState(() {
        _acceptMockSnapshot(state);
        _mockStatus = _mockBlocked ? 'Đã khóa' : 'READY';
      });
    } catch (_) {
      if (current()) setState(() {
        _mockBlocked = true;
        _invalidateMock('UNKNOWN');
        _error = 'Không đọc được RAM. Kiểm tra API và kết nối lại; không tự gửi lại lệnh.';
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<Map<String, dynamic>> _mockTurn(String token, String text, List<Map<String, String>> history, {int? generation}) async {
    if (_mockBlocked || !_mockMode) throw StateError('Mock tools blocked');
    final epoch = _mockEpoch;
    bool current() => mounted && _foreground && _mockMode && _token == token && _mockEpoch == epoch && (generation == null || _currentVoice(generation));
    setState(() => _invalidateMock('Đang kiểm tra trước lệnh'));
    try {
      if (!current()) throw StateError('Inactive mock session');
      final before = await _service.mockState(token);
      if (!current()) throw StateError('Inactive mock session');
      setState(() { _acceptMockSnapshot(before); _mockStatus = 'Đang xử lý'; });
      if (_mockBlocked) throw StateError('Mock tools blocked');
      final answer = await _service.mockChat(token, text, history);
      if (!current()) {
        throw StateError('Mock session changed');
      }
      final tool = answer['tool'] as Map<String, dynamic>;
      final state = await _service.mockState(token);
      if (!current()) {
        throw StateError('Mock session changed');
      }
      final status = tool['status'] as String;
      final inconsistent = ['STATE_CONFIRMED','ALREADY_IN_STATE'].contains(status) && state['ram_state'] != tool['state'];
      setState(() {
        _acceptMockSnapshot(state);
        _mockBlocked = _mockBlocked || answer['fault_latched'] == true || inconsistent;
        _mockStatus = inconsistent ? 'UNCONFIRMED' : status;
      });
      if (inconsistent) throw StateError('RAM state mismatch');
      return answer;
    } catch (_) {
      if (mounted) setState(() { _mockBlocked = true; _invalidateMock('UNKNOWN'); });
      rethrow;
    }
  }

  String _answerRoute(Map<String, dynamic> answer) {
    final route = answer['route'] as String;
    final tool = answer['tool'];
    return tool is Map<String, dynamic> ? '$route · ${tool['status']}' : route;
  }

  Future<void> _startVoice({bool waitForWake = false}) async {
    final token = _token;
    if (!_foreground || _busy || _voiceActive || !_audioReady || !_service.sessionReady || token == null) return;
    if (waitForWake && (!_service.wakeReady || _mockMode)) return;
    if (_mockMode && _mockBlocked) return;
    final mock = _mockMode;
    var waiting = waitForWake;
    final generation = ++_voiceGeneration;
    _voiceHistory.clear();
    setState(() { _voiceActive = true; _busy = true; _error = null; _latestWav = null; });
    _armIdle(generation);
    try {
      if (BienPreviewService.lanText) {
        await beginBienVoiceAudio();
        if (!_currentVoice(generation)) return;
      }
      while (_currentVoice(generation)) {
        setState(() { _recording = true; _voiceStatus = waiting ? 'Đang chờ gọi Biển ơi · tối đa 30 giây' : 'Đang nghe · nói trong 6 giây'; });
        final pcm = await recordBienAudio();
        if (!_currentVoice(generation)) return;
        setState(() { _recording = false; _voiceStatus = waiting ? 'Đang kiểm tra tên Biển' : 'Đang nhận diện'; });
        if (waiting) {
          final hit = await _service.detectWake(token, pcm);
          if (!_currentVoice(generation)) return;
          if (!hit) continue;
          waiting = false;
          _idleTimer?.cancel();
          setState(() => _voiceStatus = 'Đã gọi Biển · đang chuẩn bị lời chào');
          final greeting = await _service.synthesize(token, 'Tôi đang lắng nghe bạn.');
          if (!_currentVoice(generation)) return;
          setState(() { _playing = true; _voiceStatus = 'Biển đang nói'; });
          await playBienWav(greeting);
          if (!_currentVoice(generation)) return;
          setState(() => _playing = false);
          _armIdle(generation);
          continue; // discard wake capture, never forward to chat
        }
        String text;
        try {
          text = await _service.transcribe(token, pcm);
        } on StateError catch (e) {
          if (!_currentVoice(generation)) return;
          // Only a verified no-speech result is eligible for another capture.
          if (e.message == 'Không phát hiện tiếng nói.') continue;
          rethrow;
        }
        if (!_currentVoice(generation)) return;
        _idleTimer?.cancel();
        if (_isEndPhrase(text)) {
          _endVoice('Đã kết thúc phiên theo yêu cầu.');
          return;
        }
        setState(() {
          _voiceStatus = 'Biển đang xử lý';
          _latestWav = null;
          _turns.add((text: text, user: true, route: null));
        });
        _scrollToLatest();
        final history = List<Map<String, String>>.of(_voiceHistory);
        final answer = mock ? await _mockTurn(token, text, history, generation: generation) : await _service.sessionChat(token, text, history);
        if (!_currentVoice(generation)) return;
        final reply = answer['reply'] as String;
        _rememberVoice(text, reply);
        setState(() {
          _turns.add((text: reply, user: false, route: _answerRoute(answer)));
          if (_turns.length > 40) _turns.removeRange(0, _turns.length - 40);
          _voiceStatus = 'Đang tạo giọng Biển';
        });
        _scrollToLatest();
        final wav = await _service.synthesize(token, reply);
        if (!_currentVoice(generation)) return;
        setState(() { _latestWav = wav; _playing = true; _voiceStatus = 'Biển đang nói'; });
        await playBienWav(wav);
        if (!_currentVoice(generation)) return;
        setState(() => _playing = false);
        if (mock && _mockBlocked) { _endVoice('Đã khóa điều khiển giả lập sau lỗi. Không gửi lại.'); return; }
        _armIdle(generation);
      }
    } catch (_) {
      if (_currentVoice(generation)) {
        _endVoice('Phiên đã dừng do lỗi thu âm, kết nối hoặc phát giọng.');
        setState(() => _error = 'Không tự gửi lại. Nếu đã có câu trả lời, bạn có thể phát lại thủ công.');
      }
    } finally {
      _idleTimer?.cancel();
      _voiceHistory.clear();
      if (BienPreviewService.lanText) endBienVoiceAudio();
      if (mounted) setState(() { _busy = false; _recording = false; _playing = false; });
    }
  }

  Future<void> _runLedLab() async {
    final token = _token;
    final mode = _service.ledLabMode;
    if (!_foreground || _busy || _voiceActive || _mockMode || _labBlocked || !_audioReady || token == null || mode == null) return;
    final epoch = ++_labEpoch;
    bool current() => mounted && _foreground && _labEpoch == epoch && _token == token && _service.ledLabMode == mode;
    String? proposalId;
    bool commitAttempted = false;
    setState(() { _busy = true; _recording = true; _error = null; _latestWav = null; });
    try {
      final pcm = await recordBienAudio();
      if (!current()) return;
      setState(() => _recording = false);
      final proposal = await _service.ledLabPropose(token, pcm);
      if (proposal['status'] == 'PROPOSED') proposalId = proposal['proposal_id'] as String;
      if (!current()) return;
      if (proposalId == null) {
        setState(() {
          _labBlocked = proposal['fault_latched'] == true;
          _error = _labBlocked ? 'LED lab đã khóa. Kiểm tra trạng thái trước khi khởi động lại.' : 'Hai bản ASR hoặc Intent Guard chưa đồng thuận. Không gửi lệnh.';
        });
        return;
      }
      final id = proposalId;
      final target = proposal['target'] as String;
      final text = proposal['transcript'] as String;
      final watch = Stopwatch()..start();
      final confirmed = await showDialog<bool>(context: context, barrierDismissible: false, builder: (dialogContext) => AlertDialog(
        title: Text(mode == 'usb_led' ? 'Xác nhận LED USB thử nghiệm' : 'Xác nhận LED giả lập'),
        content: Text('Đã nhận diện: $text\n\nTrạng thái yêu cầu: $target\nHết hạn sau tối đa 20 giây. Chỉ một yêu cầu; không tự gửi lại.'),
        actions: [TextButton(onPressed: () => Navigator.of(dialogContext).pop(false), child: const Text('Hủy')), FilledButton(onPressed: () => Navigator.of(dialogContext).pop(true), child: Text('Xác nhận $target'))],
      ));
      if (confirmed != true || !current() || watch.elapsed >= const Duration(seconds: 20)) return;
      commitAttempted = true;
      final result = await _service.ledLabFinish(token, id, commit: true);
      final status = result['status'] as String;
      final success = ['STATE_CONFIRMED','ALREADY_IN_STATE'].contains(status);
      if (success && (result['state'] != target || result['command_sent'] != (status == 'STATE_CONFIRMED') || result['fault_latched'] != false)) throw const FormatException('Inconsistent LED confirmation');
      if (!success && !['NOT_SENT','UNCONFIRMED','POSTCHECK_UNCONFIRMED','FAULT_LATCHED','EXPIRED','NO_PROPOSAL'].contains(status)) throw const FormatException('Invalid LED status');
      if (mounted && (result['fault_latched'] == true || ['UNCONFIRMED','POSTCHECK_UNCONFIRMED','FAULT_LATCHED'].contains(status))) setState(() => _labBlocked = true);
      if (!current()) {
        if (mounted) setState(() { _labBlocked = true; _error = 'Phiên thay đổi trong khi gửi yêu cầu. Kiểm tra trạng thái trước khi thử lại; LED lab đã khóa.'; });
        return;
      }
      final subject = mode == 'usb_led' ? 'Bộ điều khiển LED USB' : 'Đèn giả lập';
      final reply = success ? '$subject đã xác nhận ${target == 'ON' ? 'bật' : 'tắt'}${status == 'ALREADY_IN_STATE' ? ' sẵn, không gửi thêm lệnh' : ''}.' : (['EXPIRED','NO_PROPOSAL','NOT_SENT'].contains(status) ? 'Không gửi lệnh mới: $status.' : 'Không xác nhận được trạng thái LED. Không tự gửi lại lệnh.');
      setState(() { _turns.add((text: text, user: true, route: null)); _turns.add((text: reply, user: false, route: 'led_lab · $mode · $status')); if (_turns.length > 40) _turns.removeRange(0,_turns.length-40); });
      _scrollToLatest();
      try {
        final wav = await _service.synthesize(token,reply);
        if (current()) { setState(() { _latestWav = wav; _playing = true; }); await playBienWav(wav); }
      } catch (_) { if (current()) setState(() => _error = 'Đã có kết quả LED; chưa phát được giọng Biển. Không gửi lại lệnh.'); }
    } catch (_) {
      if (mounted) setState(() { if (commitAttempted) _labBlocked = true; _error = commitAttempted ? 'UNKNOWN: không xác nhận được kết quả. Đã khóa LED lab; không gửi lại lệnh.' : 'Không tạo được đề xuất LED. Không gửi lệnh.'; });
    } finally {
      if (proposalId != null && !commitAttempted) { try { await _service.ledLabFinish(token,proposalId,commit:false); } catch (_) { /* proposal expires on server; never commit */ } }
      if (mounted) setState(() { _busy = false; _recording = false; _playing = false; });
    }
  }
  Future<void> _playLatest() async {
    final wav = _latestWav;
    if (!_foreground || _busy || wav == null || _token == null) return;
    setState(() { _busy = true; _playing = true; _error = null; });
    try {
      await playBienWav(wav);
    } catch (_) {
      if (mounted) setState(() => _error = 'Không phát được giọng Biển. Kiểm tra loa và thử phát lại.');
    } finally {
      if (mounted) setState(() { _busy = false; _playing = false; });
    }
  }
  Future<void> _record() async {
    final token = _token;
    if (!_foreground || _busy || !_audioReady || token == null) return;
    final epoch = _labEpoch;
    setState(() { _busy = true; _recording = true; _error = null; });
    try {
      final pcm = await recordBienAudio();
      if (!mounted || !_foreground || epoch != _labEpoch) return;
      setState(() => _recording = false);
      final text = await _service.transcribe(token, pcm);
      if (!mounted || !_foreground || epoch != _labEpoch) return;
      setState(() { _input.text = text; });
    } catch (e) {
      if (mounted) setState(() => _error = e is StateError ? e.message.toString() : 'Không thu âm được. Kiểm tra quyền microphone hoặc thử lại.');
    } finally {
      if (mounted) setState(() { _busy = false; _recording = false; });
    }
  }
  Future<void> _connect() async {
    final token = _keyInput.text.trim();
    if (_busy || token.isEmpty) return;
    setState(() { _busy = true; _error = null; });
    try {
      final audioReady = await _service.connect(token);
      if (!mounted) return;
      setState(() { _token = token; _audioReady = audioReady; _keyInput.clear(); });
    } catch (_) {
      if (mounted) setState(() => _error = 'Không kết nối được Local API. Kiểm tra token, origin và terminal Python.');
    } finally { if (mounted) setState(() => _busy = false); }
  }
  Future<void> _send({String? readQuery}) async {
    final token = _token;
    if (readQuery != null && (!_service.deviceReadReady || _mockMode || _voiceActive)) return;
    final text = (readQuery ?? _input.text).trim();
    if (!_foreground || _busy || token == null || text.isEmpty || text.length > 600 || (_mockMode && _mockBlocked)) return;
    setState(() { _busy = true; _error = null; _latestWav = null; _turns.add((text: text, user: true, route: null)); if (readQuery == null) _input.clear(); });
    try {
      final answer = _mockMode ? await _mockTurn(token, text, <Map<String, String>>[]) : await _service.chat(token, text);
      if (!mounted) return;
      final reply = answer['reply'] as String;
      setState(() => _turns.add((text: reply, user: false, route: _answerRoute(answer))));
      if (_service.ttsReady) {
        try {
          final wav = await _service.synthesize(token, reply);
          if (mounted) setState(() => _latestWav = wav);
        } catch (_) {
          if (mounted) setState(() => _error = 'Đã nhận văn bản nhưng chưa tạo được giọng Biển. Kiểm tra Piper TTS.');
        }
      }
    } catch (_) {
      if (mounted) setState(() => _error = 'Không nhận được phản hồi. Kiểm tra llama-server và Local API. Không tự gửi lại.');
    } finally {
      if (mounted) {
        setState(() { _busy = false; if (_turns.length > 40) _turns.removeRange(0, _turns.length - 40); });
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted && _scroll.hasClients) _scroll.jumpTo(_scroll.position.maxScrollExtent);
        });
      }
    }
  }
  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this); _mockTimer?.cancel(); _mockEpoch++; _labEpoch++; _foreground = false; _voiceGeneration++; _voiceActive = false; _idleTimer?.cancel(); _voiceHistory.clear();
    cancelBienAudio(); stopBienWav(); if (BienPreviewService.lanText) endBienVoiceAudio(); _latestWav = null; _token = null; _turns.clear(); _service.close(); _keyInput.dispose(); _input.dispose(); _scroll.dispose(); super.dispose();
  }
  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(title: const Text('Biển AI'), actions: [IconButton(tooltip: 'Xóa hội thoại và ngắt kết nối', onPressed: _busy ? null : () => setState(() { _token = null; _audioReady = false; _mockMode = false; _mockBlocked = false; _mockEpoch++; _lastObserved = null; _invalidateMock('Chưa kiểm tra'); _latestWav = null; _turns.clear(); _keyInput.clear(); _input.clear(); _error = null; }), icon: const Icon(Icons.logout))]),
      body: SafeArea(child: Center(child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 720), child: Padding(padding: const EdgeInsets.all(16), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(children: [Icon(Icons.auto_awesome, color: scheme.primary, size: 32), const SizedBox(width: 12), Expanded(child: Text(_token == null ? 'Local AI · Chưa kết nối' : 'Local API · Đã kết nối', style: const TextStyle(fontSize: 17, fontWeight: FontWeight.bold)))]),
        const SizedBox(height: 8), Text(BienPreviewService.lanText ? (_audioReady ? (_service.sessionReady ? (_service.mockReady ? '9.10F.5 · HTTPS LAN · RAM giả lập và đọc trạng thái thật' : '9.10F.4 · HTTPS LAN · hội thoại và Wake Word thử nghiệm') : '9.10F.3 · HTTPS LAN · văn bản, microphone và TTS') : 'HTTPS LAN · hội thoại văn bản / chưa kết nối') : '9.10E.4.3B · Hội thoại, đọc trạng thái và LED lab riêng biệt.'),
        if (_busy) const LinearProgressIndicator(),
        if (_recording && !_voiceActive) const Text('Đang thu âm tối đa 6 giây (cho phép microphone nếu được hỏi).'),
        if (_error != null) Padding(padding: const EdgeInsets.symmetric(vertical: 8), child: Text(_error!, style: TextStyle(color: scheme.error))),
        if (!BienPreviewService.supported) const Expanded(child: Center(child: Text('Biển AI chỉ hỗ trợ localhost hoặc HTTPS LAN qua cổng 8443. Không hỗ trợ Ngrok hoặc HTTP LAN.')))
        else if (_token == null) ...[
          const SizedBox(height: 20), TextField(controller: _keyInput, obscureText: true, autocorrect: false, enableSuggestions: false, decoration: const InputDecoration(labelText: 'BIEN preview token (không phải Gateway Token)')),
          const SizedBox(height: 12), FilledButton(onPressed: _busy ? null : _connect, child: const Text('Kết nối Biển AI')),
        ] else ...[
          Expanded(child: ListView(controller: _scroll, children: [if (_turns.isEmpty) const Padding(padding: EdgeInsets.all(24), child: Text('Hãy thử hỏi: Bạn tên gì?')),
            for (final t in _turns) Align(alignment: t.user ? Alignment.centerRight : Alignment.centerLeft, child: Container(constraints: const BoxConstraints(maxWidth: 520), margin: const EdgeInsets.symmetric(vertical: 6), padding: const EdgeInsets.all(14), decoration: BoxDecoration(color: t.user ? scheme.primaryContainer : scheme.surfaceContainerHighest, borderRadius: BorderRadius.circular(16)), child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [Text(t.user ? 'Bạn' : 'Biển', style: const TextStyle(fontWeight: FontWeight.bold)), Text(t.text), if (t.route != null) Text(t.route!, style: const TextStyle(fontSize: 11))])))
          ])),
          if (_service.mockReady) ...[
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('Điều khiển đèn giả lập'),
              subtitle: const Text('RAM ONLY · Không gửi lệnh MQTT/ESP32'),
              value: _mockMode,
              onChanged: _busy ? null : _toggleMock,
            ),
            if (_mockMode) ...[
              Row(children: [
                Icon(_mockSnapshot == null || _mockBlocked ? Icons.help_outline : (_mockSnapshot!['ram_state'] == 'ON' ? Icons.lightbulb : Icons.lightbulb_outline), color: scheme.primary),
                const SizedBox(width: 8),
                Expanded(child: Text(_mockSnapshot == null ? 'RAM: chưa rõ · $_mockStatus' : 'RAM nội bộ: ${_mockSnapshot!['ram_state']} · Lệnh: ${_mockSnapshot!['commands']} · $_mockStatus')),
              ]),
              Row(children: [
                Expanded(child: Text(_mockSyncedAt == null ? 'Chưa có ảnh chụp trạng thái' : 'Đọc lúc ${_mockSyncedAt!.toLocal().toString().substring(11,19)} · ${_busy ? "tạm dừng polling" : "polling 3 giây"}', style: const TextStyle(fontSize: 12))),
                IconButton(tooltip: 'Đọc RAM (không gửi lệnh)', onPressed: (_busy || _mockBlocked || !_foreground || _token == null) ? null : () => _refreshMock(_token!), icon: const Icon(Icons.refresh)),
              ]),
              if (_mockBlocked) const Text('Đã khóa. Không gửi lại. RAM nội bộ không phải xác nhận thiết bị. Tắt chế độ giả lập để tiếp tục chat; kiểm tra API trước khi kết nối lại.'),
            ],
          ],
          if (_service.deviceReadReady && !_mockMode) OutlinedButton.icon(
            onPressed: (_busy || _voiceActive || !_foreground) ? null : () => _send(readQuery: 'Đèn thật đang bật hay tắt?'),
            icon: const Icon(Icons.info_outline),
            label: const Text('Đọc trạng thái đèn thật (chỉ đọc)'),
          ),
          if (_service.ledLabMode != null && !_mockMode) OutlinedButton.icon(
            onPressed: (_busy || _voiceActive || !_foreground || _labBlocked || !_audioReady) ? null : _runLedLab,
            icon: const Icon(Icons.lightbulb_outline),
            label: Text(_labBlocked ? 'LED lab đã khóa' : (_service.ledLabMode == 'usb_led' ? 'Thử LED USB bằng giọng nói' : 'Thử LED giả lập · Dual-ASR')),
          ),
          if (_service.sessionReady) ...[
            Text(_voiceStatus),
            FilledButton.icon(
              onPressed: _voiceActive ? () => _endVoice('Đã dừng phiên theo yêu cầu.') : ((_busy || (_mockMode && _mockBlocked)) ? null : () => _startVoice()),
              icon: Icon(_voiceActive ? Icons.stop : Icons.mic),
              label: Text(_voiceActive ? 'Dừng hội thoại' : 'Bắt đầu hội thoại'),
            ),
            if (_service.wakeReady && !_voiceActive && !_mockMode) OutlinedButton.icon(
              onPressed: _busy ? null : () => _startVoice(waitForWake: true),
              icon: const Icon(Icons.hearing),
              label: const Text('Chờ gọi Biển ơi (thử nghiệm)'),
            ),
          ],
          if (_latestWav != null && !_voiceActive) Align(alignment: Alignment.centerLeft, child: TextButton.icon(
            onPressed: _playing ? stopBienWav : (_busy ? null : _playLatest),
            icon: Icon(_playing ? Icons.stop : Icons.volume_up),
            label: Text(_playing ? 'Dừng phát' : 'Phát câu trả lời mới nhất'),
          )),
          Row(crossAxisAlignment: CrossAxisAlignment.end, children: [Expanded(child: TextField(controller: _input, enabled: !_busy, maxLength: 600, minLines: 1, maxLines: 3, decoration: const InputDecoration(hintText: 'Nhập câu hỏi...'))), if (_audioReady) IconButton(tooltip: _recording ? 'Hủy thu âm' : 'Thu âm 6 giây (thay nội dung ô nhập)', onPressed: _voiceActive ? null : (_recording ? cancelBienAudio : (_busy ? null : _record)), icon: Icon(_recording ? Icons.stop : Icons.mic)), IconButton(tooltip: 'Gửi', onPressed: (_busy || (_mockMode && _mockBlocked)) ? null : _send, icon: const Icon(Icons.send))]),
        ],
      ]))))),
    );
  }
}
