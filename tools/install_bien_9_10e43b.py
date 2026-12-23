"""E.4.3B baseline-locked UI installer."""
import argparse, hashlib, sys
from pathlib import Path
PATCHES = {'smart_light_app/lib/screens/bien_preview_page.dart': ('0c11dd0fa99da2e9b2495611c02089308ba3ca6c9441c556db970ba9e7e95d3a',
                                                        "import 'dart:async';\n"
                                                        "import 'dart:convert';\n"
                                                        "import 'dart:typed_data';\n"
                                                        "import 'package:material_ui/material_ui.dart';\n"
                                                        "import '../services/bien_preview_service.dart';\n"
                                                        "import '../services/bien_browser_audio.dart';\n"
                                                        "import '../services/bien_browser_playback.dart';\n"
                                                        '\n'
                                                        'class BienPreviewPage extends StatefulWidget {\n'
                                                        '  const BienPreviewPage({super.key});\n'
                                                        '  @override\n'
                                                        '  State<BienPreviewPage> createState() => '
                                                        '_BienPreviewPageState();\n'
                                                        '}\n'
                                                        'class _BienPreviewPageState extends State<BienPreviewPage> '
                                                        'with WidgetsBindingObserver {\n'
                                                        '  final _service = BienPreviewService();\n'
                                                        '  final _keyInput = TextEditingController();\n'
                                                        '  final _input = TextEditingController();\n'
                                                        '  final _scroll = ScrollController();\n'
                                                        '  final _turns = <({String text, bool user, String? '
                                                        'route})>[];\n'
                                                        '  String? _token;\n'
                                                        '  String? _error;\n'
                                                        '  bool _busy = false;\n'
                                                        '  bool _audioReady = false;\n'
                                                        '  bool _recording = false;\n'
                                                        '  bool _playing = false;\n'
                                                        '  Uint8List? _latestWav;\n'
                                                        '  bool _voiceActive = false;\n'
                                                        '  bool _mockMode = false;\n'
                                                        '  bool _mockBlocked = false;\n'
                                                        '  Map<String, dynamic>? _mockSnapshot;\n'
                                                        "  String _mockStatus = 'Chưa kiểm tra';\n"
                                                        '  Timer? _mockTimer;\n'
                                                        '  bool _foreground = true;\n'
                                                        '  int _labEpoch = 0;\n'
                                                        '  bool _labBlocked = false;\n'
                                                        '  int _mockEpoch = 0;\n'
                                                        '  DateTime? _mockSyncedAt;\n'
                                                        '  Map<String, dynamic>? _lastObserved;\n'
                                                        '\n'
                                                        '  void _acceptMockSnapshot(Map<String, dynamic> state) {\n'
                                                        '    final previous = _lastObserved;\n'
                                                        "    if (previous != null && ((state['commands'] as int) < "
                                                        "(previous['commands'] as int) ||\n"
                                                        "        (state['control_requests'] as int) < "
                                                        "(previous['control_requests'] as int) ||\n"
                                                        "        (state['commands'] == previous['commands'] && "
                                                        "state['ram_state'] != previous['ram_state']))) {\n"
                                                        "      throw StateError('RAM snapshot regression');\n"
                                                        '    }\n'
                                                        '    _lastObserved = state;\n'
                                                        '    _mockSnapshot = state;\n'
                                                        '    _mockSyncedAt = DateTime.now();\n'
                                                        "    _mockBlocked = _mockBlocked || state['fault_latched'] == "
                                                        'true;\n'
                                                        '  }\n'
                                                        '\n'
                                                        '  void _invalidateMock(String status) {\n'
                                                        '    _mockSnapshot = null;\n'
                                                        '    _mockSyncedAt = null;\n'
                                                        '    _mockStatus = status;\n'
                                                        '  }\n'
                                                        '\n'
                                                        '  void _pollMock() {\n'
                                                        '    final token = _token;\n'
                                                        '    if (!mounted || !_foreground || !_mockMode || _busy || '
                                                        '_voiceActive || _mockBlocked || token == null) return;\n'
                                                        '    unawaited(_refreshMock(token));\n'
                                                        '  }\n'
                                                        '  int _voiceGeneration = 0;\n'
                                                        "  String _voiceStatus = 'Phiên chưa mở';\n"
                                                        '  Timer? _idleTimer;\n'
                                                        '  final _voiceHistory = <Map<String, String>>[];\n'
                                                        '\n'
                                                        '  @override\n'
                                                        '  void initState() {\n'
                                                        '    super.initState();\n'
                                                        '    WidgetsBinding.instance.addObserver(this);\n'
                                                        '    _mockTimer = Timer.periodic(const Duration(seconds: 3), '
                                                        '(_) => _pollMock());\n'
                                                        '  }\n'
                                                        '\n'
                                                        '  @override\n'
                                                        '  void didChangeAppLifecycleState(AppLifecycleState state) {\n'
                                                        '    if (state == AppLifecycleState.hidden || state == '
                                                        'AppLifecycleState.paused || state == '
                                                        'AppLifecycleState.detached) {\n'
                                                        '      _foreground = false;\n'
                                                        '      _labEpoch++;\n'
                                                        '      _mockEpoch++;\n'
                                                        '      if (_mockMode && mounted) setState(() => '
                                                        "_invalidateMock('Tạm dừng đồng bộ'));\n"
                                                        "      if (_voiceActive) _endVoice('Đã dừng phiên vì ứng dụng "
                                                        "không còn hiển thị.');\n"
                                                        '    } else if (state == AppLifecycleState.resumed) {\n'
                                                        '      _foreground = true;\n'
                                                        '      _pollMock();\n'
                                                        '    }\n'
                                                        '  }\n'
                                                        '\n'
                                                        '  bool _currentVoice(int generation) => mounted && '
                                                        '_voiceActive && _voiceGeneration == generation;\n'
                                                        '\n'
                                                        '  void _endVoice(String reason) {\n'
                                                        '    _voiceGeneration++;\n'
                                                        '    _idleTimer?.cancel();\n'
                                                        '    _voiceHistory.clear();\n'
                                                        '    cancelBienAudio();\n'
                                                        '    stopBienWav();\n'
                                                        '    if (mounted) setState(() {\n'
                                                        '      _voiceActive = false;\n'
                                                        '      _recording = false;\n'
                                                        '      _playing = false;\n'
                                                        '      _voiceStatus = reason;\n'
                                                        '    });\n'
                                                        '    // Keep _busy until the previous async operation has '
                                                        'actually settled.\n'
                                                        '  }\n'
                                                        '\n'
                                                        '  void _armIdle(int generation) {\n'
                                                        '    _idleTimer?.cancel();\n'
                                                        '    _idleTimer = Timer(const Duration(seconds: 30), () {\n'
                                                        "      if (_currentVoice(generation)) _endVoice('Đã kết thúc "
                                                        "phiên: 30 giây chưa nhận diện được tiếng nói.');\n"
                                                        '    });\n'
                                                        '  }\n'
                                                        '\n'
                                                        '  void _rememberVoice(String question, String reply) {\n'
                                                        "    _voiceHistory.add({'user': question, 'assistant': "
                                                        'reply});\n'
                                                        '    while (_voiceHistory.length > 6 || '
                                                        '_voiceHistory.fold<int>(0, (n, h) => n + '
                                                        "utf8.encode(h['user']! + h['assistant']!).length) > 3800) {\n"
                                                        '      _voiceHistory.removeAt(0);\n'
                                                        '    }\n'
                                                        '  }\n'
                                                        '\n'
                                                        '  bool _isEndPhrase(String text) {\n'
                                                        '    final normalized = '
                                                        "text.toLowerCase().replaceAll(RegExp(r'[,.!?;:]'), ' "
                                                        "').replaceAll(RegExp(r'\\s+'), ' ').trim();\n"
                                                        "    return const {'kết thúc cuộc trò chuyện', 'kết thúc hội "
                                                        "thoại', 'dừng hội thoại', 'thôi biển kết thúc cuộc trò "
                                                        "chuyện', 'biển ơi kết thúc cuộc trò "
                                                        "chuyện'}.contains(normalized);\n"
                                                        '  }\n'
                                                        '\n'
                                                        '  void _scrollToLatest() {\n'
                                                        '    WidgetsBinding.instance.addPostFrameCallback((_) {\n'
                                                        '      if (mounted && _scroll.hasClients) '
                                                        '_scroll.jumpTo(_scroll.position.maxScrollExtent);\n'
                                                        '    });\n'
                                                        '  }\n'
                                                        '\n'
                                                        '  Future<void> _toggleMock(bool enabled) async {\n'
                                                        '    final token = _token;\n'
                                                        '    if (_busy || _voiceActive || token == null || '
                                                        '!_service.mockReady) return;\n'
                                                        '    setState(() { _mockEpoch++; _mockMode = enabled; '
                                                        "_latestWav = null; _invalidateMock('Chưa kiểm tra'); _error = "
                                                        'null; });\n'
                                                        '    if (!enabled) return;\n'
                                                        '    await _refreshMock(token);\n'
                                                        '  }\n'
                                                        '\n'
                                                        '  Future<void> _refreshMock(String token) async {\n'
                                                        '    if (_busy || !_foreground || !_mockMode || _mockBlocked '
                                                        '|| _token != token) return;\n'
                                                        '    final epoch = _mockEpoch;\n'
                                                        '    bool current() => mounted && _foreground && _mockMode && '
                                                        '_token == token && _mockEpoch == epoch;\n'
                                                        '    setState(() => _busy = true);\n'
                                                        '    try {\n'
                                                        '      final state = await _service.mockState(token);\n'
                                                        '      if (!current()) return;\n'
                                                        '      setState(() {\n'
                                                        '        _acceptMockSnapshot(state);\n'
                                                        "        _mockStatus = _mockBlocked ? 'Đã khóa' : 'READY';\n"
                                                        '      });\n'
                                                        '    } catch (_) {\n'
                                                        '      if (current()) setState(() {\n'
                                                        '        _mockBlocked = true;\n'
                                                        "        _invalidateMock('UNKNOWN');\n"
                                                        "        _error = 'Không đọc được RAM. Kiểm tra API và kết nối "
                                                        "lại; không tự gửi lại lệnh.';\n"
                                                        '      });\n'
                                                        '    } finally {\n'
                                                        '      if (mounted) setState(() => _busy = false);\n'
                                                        '    }\n'
                                                        '  }\n'
                                                        '\n'
                                                        '  Future<Map<String, dynamic>> _mockTurn(String token, String '
                                                        'text, List<Map<String, String>> history, {int? generation}) '
                                                        'async {\n'
                                                        "    if (_mockBlocked || !_mockMode) throw StateError('Mock "
                                                        "tools blocked');\n"
                                                        '    final epoch = _mockEpoch;\n'
                                                        '    bool current() => mounted && _foreground && _mockMode && '
                                                        '_token == token && _mockEpoch == epoch && (generation == null '
                                                        '|| _currentVoice(generation));\n'
                                                        "    setState(() => _invalidateMock('Đang kiểm tra trước "
                                                        "lệnh'));\n"
                                                        '    try {\n'
                                                        "      if (!current()) throw StateError('Inactive mock "
                                                        "session');\n"
                                                        '      final before = await _service.mockState(token);\n'
                                                        "      if (!current()) throw StateError('Inactive mock "
                                                        "session');\n"
                                                        '      setState(() { _acceptMockSnapshot(before); _mockStatus '
                                                        "= 'Đang xử lý'; });\n"
                                                        "      if (_mockBlocked) throw StateError('Mock tools "
                                                        "blocked');\n"
                                                        '      final answer = await _service.mockChat(token, text, '
                                                        'history);\n'
                                                        '      if (!current()) {\n'
                                                        "        throw StateError('Mock session changed');\n"
                                                        '      }\n'
                                                        "      final tool = answer['tool'] as Map<String, dynamic>;\n"
                                                        '      final state = await _service.mockState(token);\n'
                                                        '      if (!current()) {\n'
                                                        "        throw StateError('Mock session changed');\n"
                                                        '      }\n'
                                                        "      final status = tool['status'] as String;\n"
                                                        '      final inconsistent = '
                                                        "['STATE_CONFIRMED','ALREADY_IN_STATE'].contains(status) && "
                                                        "state['ram_state'] != tool['state'];\n"
                                                        '      setState(() {\n'
                                                        '        _acceptMockSnapshot(state);\n'
                                                        '        _mockBlocked = _mockBlocked || '
                                                        "answer['fault_latched'] == true || inconsistent;\n"
                                                        "        _mockStatus = inconsistent ? 'UNCONFIRMED' : status;\n"
                                                        '      });\n'
                                                        "      if (inconsistent) throw StateError('RAM state "
                                                        "mismatch');\n"
                                                        '      return answer;\n'
                                                        '    } catch (_) {\n'
                                                        '      if (mounted) setState(() { _mockBlocked = true; '
                                                        "_invalidateMock('UNKNOWN'); });\n"
                                                        '      rethrow;\n'
                                                        '    }\n'
                                                        '  }\n'
                                                        '\n'
                                                        '  String _answerRoute(Map<String, dynamic> answer) {\n'
                                                        "    final route = answer['route'] as String;\n"
                                                        "    final tool = answer['tool'];\n"
                                                        "    return tool is Map<String, dynamic> ? '$route · "
                                                        "${tool['status']}' : route;\n"
                                                        '  }\n'
                                                        '\n'
                                                        '  Future<void> _startVoice({bool waitForWake = false}) async '
                                                        '{\n'
                                                        '    final token = _token;\n'
                                                        '    if (!_foreground || _busy || _voiceActive || !_audioReady '
                                                        '|| !_service.sessionReady || token == null) return;\n'
                                                        '    if (waitForWake && (!_service.wakeReady || _mockMode)) '
                                                        'return;\n'
                                                        '    if (_mockMode && _mockBlocked) return;\n'
                                                        '    final mock = _mockMode;\n'
                                                        '    var waiting = waitForWake;\n'
                                                        '    final generation = ++_voiceGeneration;\n'
                                                        '    _voiceHistory.clear();\n'
                                                        '    setState(() { _voiceActive = true; _busy = true; _error = '
                                                        'null; _latestWav = null; });\n'
                                                        '    _armIdle(generation);\n'
                                                        '    try {\n'
                                                        '      while (_currentVoice(generation)) {\n'
                                                        '        setState(() { _recording = true; _voiceStatus = '
                                                        "waiting ? 'Đang chờ gọi Biển ơi · tối đa 30 giây' : 'Đang "
                                                        "nghe · nói trong 6 giây'; });\n"
                                                        '        final pcm = await recordBienAudio();\n'
                                                        '        if (!_currentVoice(generation)) return;\n'
                                                        '        setState(() { _recording = false; _voiceStatus = '
                                                        "waiting ? 'Đang kiểm tra tên Biển' : 'Đang nhận diện'; });\n"
                                                        '        if (waiting) {\n'
                                                        '          final hit = await _service.detectWake(token, pcm);\n'
                                                        '          if (!_currentVoice(generation)) return;\n'
                                                        '          if (!hit) continue;\n'
                                                        '          waiting = false;\n'
                                                        '          _idleTimer?.cancel();\n'
                                                        "          setState(() => _voiceStatus = 'Đã gọi Biển · đang "
                                                        "chuẩn bị lời chào');\n"
                                                        '          final greeting = await _service.synthesize(token, '
                                                        "'Tôi đang lắng nghe bạn.');\n"
                                                        '          if (!_currentVoice(generation)) return;\n'
                                                        "          setState(() { _playing = true; _voiceStatus = 'Biển "
                                                        "đang nói'; });\n"
                                                        '          await playBienWav(greeting);\n'
                                                        '          if (!_currentVoice(generation)) return;\n'
                                                        '          setState(() => _playing = false);\n'
                                                        '          _armIdle(generation);\n'
                                                        '          continue; // discard wake capture, never forward to '
                                                        'chat\n'
                                                        '        }\n'
                                                        '        String text;\n'
                                                        '        try {\n'
                                                        '          text = await _service.transcribe(token, pcm);\n'
                                                        '        } on StateError catch (e) {\n'
                                                        '          if (!_currentVoice(generation)) return;\n'
                                                        '          // Only a verified no-speech result is eligible for '
                                                        'another capture.\n'
                                                        "          if (e.message == 'Không phát hiện tiếng nói.') "
                                                        'continue;\n'
                                                        '          rethrow;\n'
                                                        '        }\n'
                                                        '        if (!_currentVoice(generation)) return;\n'
                                                        '        _idleTimer?.cancel();\n'
                                                        '        if (_isEndPhrase(text)) {\n'
                                                        "          _endVoice('Đã kết thúc phiên theo yêu cầu.');\n"
                                                        '          return;\n'
                                                        '        }\n'
                                                        '        setState(() {\n'
                                                        "          _voiceStatus = 'Biển đang xử lý';\n"
                                                        '          _latestWav = null;\n'
                                                        '          _turns.add((text: text, user: true, route: null));\n'
                                                        '        });\n'
                                                        '        _scrollToLatest();\n'
                                                        '        final history = List<Map<String, '
                                                        'String>>.of(_voiceHistory);\n'
                                                        '        final answer = mock ? await _mockTurn(token, text, '
                                                        'history, generation: generation) : await '
                                                        '_service.sessionChat(token, text, history);\n'
                                                        '        if (!_currentVoice(generation)) return;\n'
                                                        "        final reply = answer['reply'] as String;\n"
                                                        '        _rememberVoice(text, reply);\n'
                                                        '        setState(() {\n'
                                                        '          _turns.add((text: reply, user: false, route: '
                                                        '_answerRoute(answer)));\n'
                                                        '          if (_turns.length > 40) _turns.removeRange(0, '
                                                        '_turns.length - 40);\n'
                                                        "          _voiceStatus = 'Đang tạo giọng Biển';\n"
                                                        '        });\n'
                                                        '        _scrollToLatest();\n'
                                                        '        final wav = await _service.synthesize(token, reply);\n'
                                                        '        if (!_currentVoice(generation)) return;\n'
                                                        '        setState(() { _latestWav = wav; _playing = true; '
                                                        "_voiceStatus = 'Biển đang nói'; });\n"
                                                        '        await playBienWav(wav);\n'
                                                        '        if (!_currentVoice(generation)) return;\n'
                                                        '        setState(() => _playing = false);\n'
                                                        "        if (mock && _mockBlocked) { _endVoice('Đã khóa điều "
                                                        "khiển giả lập sau lỗi. Không gửi lại.'); return; }\n"
                                                        '        _armIdle(generation);\n'
                                                        '      }\n'
                                                        '    } catch (_) {\n'
                                                        '      if (_currentVoice(generation)) {\n'
                                                        "        _endVoice('Phiên đã dừng do lỗi thu âm, kết nối hoặc "
                                                        "phát giọng.');\n"
                                                        "        setState(() => _error = 'Không tự gửi lại. Nếu đã có "
                                                        "câu trả lời, bạn có thể phát lại thủ công.');\n"
                                                        '      }\n'
                                                        '    } finally {\n'
                                                        '      _idleTimer?.cancel();\n'
                                                        '      _voiceHistory.clear();\n'
                                                        '      if (mounted) setState(() { _busy = false; _recording = '
                                                        'false; _playing = false; });\n'
                                                        '    }\n'
                                                        '  }\n'
                                                        '\n'
                                                        '  Future<void> _runLedLab() async {\n'
                                                        '    final token = _token;\n'
                                                        '    final mode = _service.ledLabMode;\n'
                                                        '    if (!_foreground || _busy || _voiceActive || _mockMode || '
                                                        '_labBlocked || !_audioReady || token == null || mode == null) '
                                                        'return;\n'
                                                        '    final epoch = ++_labEpoch;\n'
                                                        '    bool current() => mounted && _foreground && _labEpoch == '
                                                        'epoch && _token == token && _service.ledLabMode == mode;\n'
                                                        '    String? proposalId;\n'
                                                        '    bool commitAttempted = false;\n'
                                                        '    setState(() { _busy = true; _recording = true; _error = '
                                                        'null; _latestWav = null; });\n'
                                                        '    try {\n'
                                                        '      final pcm = await recordBienAudio();\n'
                                                        '      if (!current()) return;\n'
                                                        '      setState(() => _recording = false);\n'
                                                        '      final proposal = await _service.ledLabPropose(token, '
                                                        'pcm);\n'
                                                        "      if (proposal['status'] == 'PROPOSED') proposalId = "
                                                        "proposal['proposal_id'] as String;\n"
                                                        '      if (!current()) return;\n'
                                                        '      if (proposalId == null) {\n'
                                                        '        setState(() {\n'
                                                        "          _labBlocked = proposal['fault_latched'] == true;\n"
                                                        "          _error = _labBlocked ? 'LED lab đã khóa. Kiểm tra "
                                                        "trạng thái trước khi khởi động lại.' : 'Hai bản ASR hoặc "
                                                        "Intent Guard chưa đồng thuận. Không gửi lệnh.';\n"
                                                        '        });\n'
                                                        '        return;\n'
                                                        '      }\n'
                                                        '      final id = proposalId;\n'
                                                        "      final target = proposal['target'] as String;\n"
                                                        "      final text = proposal['transcript'] as String;\n"
                                                        '      final watch = Stopwatch()..start();\n'
                                                        '      final confirmed = await showDialog<bool>(context: '
                                                        'context, barrierDismissible: false, builder: (dialogContext) '
                                                        '=> AlertDialog(\n'
                                                        "        title: Text(mode == 'usb_led' ? 'Xác nhận LED USB thử "
                                                        "nghiệm' : 'Xác nhận LED giả lập'),\n"
                                                        "        content: Text('Đã nhận diện: $text\\n\\nTrạng thái "
                                                        'yêu cầu: $target\\nHết hạn sau tối đa 20 giây. Chỉ một yêu '
                                                        "cầu; không tự gửi lại.'),\n"
                                                        '        actions: [TextButton(onPressed: () => '
                                                        'Navigator.of(dialogContext).pop(false), child: const '
                                                        "Text('Hủy')), FilledButton(onPressed: () => "
                                                        "Navigator.of(dialogContext).pop(true), child: Text('Xác nhận "
                                                        "$target'))],\n"
                                                        '      ));\n'
                                                        '      if (confirmed != true || !current() || watch.elapsed >= '
                                                        'const Duration(seconds: 20)) return;\n'
                                                        '      commitAttempted = true;\n'
                                                        '      final result = await _service.ledLabFinish(token, id, '
                                                        'commit: true);\n'
                                                        "      final status = result['status'] as String;\n"
                                                        '      final success = '
                                                        "['STATE_CONFIRMED','ALREADY_IN_STATE'].contains(status);\n"
                                                        "      if (success && (result['state'] != target || "
                                                        "result['command_sent'] != (status == 'STATE_CONFIRMED') || "
                                                        "result['fault_latched'] != false)) throw const "
                                                        "FormatException('Inconsistent LED confirmation');\n"
                                                        '      if (!success && '
                                                        "!['NOT_SENT','UNCONFIRMED','POSTCHECK_UNCONFIRMED','FAULT_LATCHED','EXPIRED','NO_PROPOSAL'].contains(status)) "
                                                        "throw const FormatException('Invalid LED status');\n"
                                                        "      if (mounted && (result['fault_latched'] == true || "
                                                        "['UNCONFIRMED','POSTCHECK_UNCONFIRMED','FAULT_LATCHED'].contains(status))) "
                                                        'setState(() => _labBlocked = true);\n'
                                                        '      if (!current()) {\n'
                                                        '        if (mounted) setState(() { _labBlocked = true; _error '
                                                        "= 'Phiên thay đổi trong khi gửi yêu cầu. Kiểm tra trạng thái "
                                                        "trước khi thử lại; LED lab đã khóa.'; });\n"
                                                        '        return;\n'
                                                        '      }\n'
                                                        "      final subject = mode == 'usb_led' ? 'Bộ điều khiển LED "
                                                        "USB' : 'Đèn giả lập';\n"
                                                        "      final reply = success ? '$subject đã xác nhận ${target "
                                                        "== 'ON' ? 'bật' : 'tắt'}${status == 'ALREADY_IN_STATE' ? ' "
                                                        "sẵn, không gửi thêm lệnh' : ''}.' : "
                                                        "(['EXPIRED','NO_PROPOSAL','NOT_SENT'].contains(status) ? "
                                                        "'Không gửi lệnh mới: $status.' : 'Không xác nhận được trạng "
                                                        "thái LED. Không tự gửi lại lệnh.');\n"
                                                        '      setState(() { _turns.add((text: text, user: true, '
                                                        'route: null)); _turns.add((text: reply, user: false, route: '
                                                        "'led_lab · $mode · $status')); if (_turns.length > 40) "
                                                        '_turns.removeRange(0,_turns.length-40); });\n'
                                                        '      _scrollToLatest();\n'
                                                        '      try {\n'
                                                        '        final wav = await _service.synthesize(token,reply);\n'
                                                        '        if (current()) { setState(() { _latestWav = wav; '
                                                        '_playing = true; }); await playBienWav(wav); }\n'
                                                        '      } catch (_) { if (current()) setState(() => _error = '
                                                        "'Đã có kết quả LED; chưa phát được giọng Biển. Không gửi lại "
                                                        "lệnh.'); }\n"
                                                        '    } catch (_) {\n'
                                                        '      if (mounted) setState(() { if (commitAttempted) '
                                                        "_labBlocked = true; _error = commitAttempted ? 'UNKNOWN: "
                                                        'không xác nhận được kết quả. Đã khóa LED lab; không gửi lại '
                                                        "lệnh.' : 'Không tạo được đề xuất LED. Không gửi lệnh.'; });\n"
                                                        '    } finally {\n'
                                                        '      if (proposalId != null && !commitAttempted) { try { '
                                                        'await _service.ledLabFinish(token,proposalId,commit:false); } '
                                                        'catch (_) { /* proposal expires on server; never commit */ } '
                                                        '}\n'
                                                        '      if (mounted) setState(() { _busy = false; _recording = '
                                                        'false; _playing = false; });\n'
                                                        '    }\n'
                                                        '  }\n'
                                                        '  Future<void> _playLatest() async {\n'
                                                        '    final wav = _latestWav;\n'
                                                        '    if (_busy || wav == null || _token == null) return;\n'
                                                        '    setState(() { _busy = true; _playing = true; _error = '
                                                        'null; });\n'
                                                        '    try {\n'
                                                        '      await playBienWav(wav);\n'
                                                        '    } catch (_) {\n'
                                                        "      if (mounted) setState(() => _error = 'Không phát được "
                                                        "giọng Biển. Kiểm tra loa và thử phát lại.');\n"
                                                        '    } finally {\n'
                                                        '      if (mounted) setState(() { _busy = false; _playing = '
                                                        'false; });\n'
                                                        '    }\n'
                                                        '  }\n'
                                                        '  Future<void> _record() async {\n'
                                                        '    final token = _token;\n'
                                                        '    if (_busy || !_audioReady || token == null) return;\n'
                                                        '    setState(() { _busy = true; _recording = true; _error = '
                                                        'null; });\n'
                                                        '    try {\n'
                                                        '      final pcm = await recordBienAudio();\n'
                                                        '      if (!mounted) return;\n'
                                                        '      setState(() => _recording = false);\n'
                                                        '      final text = await _service.transcribe(token, pcm);\n'
                                                        '      if (!mounted) return;\n'
                                                        '      setState(() { _input.text = text; });\n'
                                                        '    } catch (e) {\n'
                                                        '      if (mounted) setState(() => _error = e is StateError ? '
                                                        "e.message.toString() : 'Không thu âm được. Kiểm tra quyền "
                                                        "microphone hoặc thử lại.');\n"
                                                        '    } finally {\n'
                                                        '      if (mounted) setState(() { _busy = false; _recording = '
                                                        'false; });\n'
                                                        '    }\n'
                                                        '  }\n'
                                                        '  Future<void> _connect() async {\n'
                                                        '    final token = _keyInput.text.trim();\n'
                                                        '    if (_busy || token.isEmpty) return;\n'
                                                        '    setState(() { _busy = true; _error = null; });\n'
                                                        '    try {\n'
                                                        '      final audioReady = await _service.connect(token);\n'
                                                        '      if (!mounted) return;\n'
                                                        '      setState(() { _token = token; _audioReady = audioReady; '
                                                        '_keyInput.clear(); });\n'
                                                        '    } catch (_) {\n'
                                                        "      if (mounted) setState(() => _error = 'Không kết nối "
                                                        'được Local API. Kiểm tra token, origin và terminal '
                                                        "Python.');\n"
                                                        '    } finally { if (mounted) setState(() => _busy = false); '
                                                        '}\n'
                                                        '  }\n'
                                                        '  Future<void> _send({String? readQuery}) async {\n'
                                                        '    final token = _token;\n'
                                                        '    if (readQuery != null && (!_service.deviceReadReady || '
                                                        '_mockMode || _voiceActive)) return;\n'
                                                        '    final text = (readQuery ?? _input.text).trim();\n'
                                                        '    if (!_foreground || _busy || token == null || '
                                                        'text.isEmpty || text.length > 600 || (_mockMode && '
                                                        '_mockBlocked)) return;\n'
                                                        '    setState(() { _busy = true; _error = null; _latestWav = '
                                                        'null; _turns.add((text: text, user: true, route: null)); if '
                                                        '(readQuery == null) _input.clear(); });\n'
                                                        '    try {\n'
                                                        '      final answer = _mockMode ? await _mockTurn(token, text, '
                                                        '<Map<String, String>>[]) : await _service.chat(token, text);\n'
                                                        '      if (!mounted) return;\n'
                                                        "      final reply = answer['reply'] as String;\n"
                                                        '      setState(() => _turns.add((text: reply, user: false, '
                                                        'route: _answerRoute(answer))));\n'
                                                        '      if (_service.ttsReady) {\n'
                                                        '        try {\n'
                                                        '          final wav = await _service.synthesize(token, '
                                                        'reply);\n'
                                                        '          if (mounted) setState(() => _latestWav = wav);\n'
                                                        '        } catch (_) {\n'
                                                        "          if (mounted) setState(() => _error = 'Đã nhận văn "
                                                        "bản nhưng chưa tạo được giọng Biển. Kiểm tra Piper TTS.');\n"
                                                        '        }\n'
                                                        '      }\n'
                                                        '    } catch (_) {\n'
                                                        "      if (mounted) setState(() => _error = 'Không nhận được "
                                                        'phản hồi. Kiểm tra llama-server và Local API. Không tự gửi '
                                                        "lại.');\n"
                                                        '    } finally {\n'
                                                        '      if (mounted) {\n'
                                                        '        setState(() { _busy = false; if (_turns.length > 40) '
                                                        '_turns.removeRange(0, _turns.length - 40); });\n'
                                                        '        WidgetsBinding.instance.addPostFrameCallback((_) {\n'
                                                        '          if (mounted && _scroll.hasClients) '
                                                        '_scroll.jumpTo(_scroll.position.maxScrollExtent);\n'
                                                        '        });\n'
                                                        '      }\n'
                                                        '    }\n'
                                                        '  }\n'
                                                        '  @override\n'
                                                        '  void dispose() {\n'
                                                        '    WidgetsBinding.instance.removeObserver(this); '
                                                        '_mockTimer?.cancel(); _mockEpoch++; _labEpoch++; _foreground '
                                                        '= false; _voiceGeneration++; _voiceActive = false; '
                                                        '_idleTimer?.cancel(); _voiceHistory.clear();\n'
                                                        '    cancelBienAudio(); stopBienWav(); _latestWav = null; '
                                                        '_token = null; _turns.clear(); _service.close(); '
                                                        '_keyInput.dispose(); _input.dispose(); _scroll.dispose(); '
                                                        'super.dispose();\n'
                                                        '  }\n'
                                                        '  @override\n'
                                                        '  Widget build(BuildContext context) {\n'
                                                        '    final scheme = Theme.of(context).colorScheme;\n'
                                                        '    return Scaffold(\n'
                                                        "      appBar: AppBar(title: const Text('Biển AI'), actions: "
                                                        "[IconButton(tooltip: 'Xóa hội thoại và ngắt kết nối', "
                                                        'onPressed: _busy ? null : () => setState(() { _token = null; '
                                                        '_audioReady = false; _mockMode = false; _mockBlocked = false; '
                                                        "_mockEpoch++; _lastObserved = null; _invalidateMock('Chưa "
                                                        "kiểm tra'); _latestWav = null; _turns.clear(); "
                                                        '_keyInput.clear(); _input.clear(); _error = null; }), icon: '
                                                        'const Icon(Icons.logout))]),\n'
                                                        '      body: SafeArea(child: Center(child: '
                                                        'ConstrainedBox(constraints: const BoxConstraints(maxWidth: '
                                                        '720), child: Padding(padding: const EdgeInsets.all(16), '
                                                        'child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, '
                                                        'children: [\n'
                                                        '        Row(children: [Icon(Icons.auto_awesome, color: '
                                                        'scheme.primary, size: 32), const SizedBox(width: 12), '
                                                        "Expanded(child: Text(_token == null ? 'Local AI · Chưa kết "
                                                        "nối' : 'Local API · Đã kết nối', style: const "
                                                        'TextStyle(fontSize: 17, fontWeight: FontWeight.bold)))]),\n'
                                                        "        const SizedBox(height: 8), const Text('9.10E.4.3B · "
                                                        "Hội thoại, đọc trạng thái và LED lab riêng biệt.'),\n"
                                                        '        if (_busy) const LinearProgressIndicator(),\n'
                                                        "        if (_recording && !_voiceActive) const Text('Đang thu "
                                                        "âm tối đa 6 giây (cho phép microphone nếu được hỏi).'),\n"
                                                        '        if (_error != null) Padding(padding: const '
                                                        'EdgeInsets.symmetric(vertical: 8), child: Text(_error!, '
                                                        'style: TextStyle(color: scheme.error))),\n'
                                                        '        if (!BienPreviewService.supported) const '
                                                        "Expanded(child: Center(child: Text('Biển AI Preview chỉ chạy "
                                                        'tại trình duyệt localhost được phép. Không hỗ trợ Ngrok, LAN '
                                                        "hoặc SoftAP ở bước này.')))\n"
                                                        '        else if (_token == null) ...[\n'
                                                        '          const SizedBox(height: 20), TextField(controller: '
                                                        '_keyInput, obscureText: true, autocorrect: false, '
                                                        'enableSuggestions: false, decoration: const '
                                                        "InputDecoration(labelText: 'BIEN preview token (không phải "
                                                        "Gateway Token)')),\n"
                                                        '          const SizedBox(height: 12), FilledButton(onPressed: '
                                                        "_busy ? null : _connect, child: const Text('Kết nối Biển "
                                                        "AI')),\n"
                                                        '        ] else ...[\n'
                                                        '          Expanded(child: ListView(controller: _scroll, '
                                                        'children: [if (_turns.isEmpty) const Padding(padding: '
                                                        "EdgeInsets.all(24), child: Text('Hãy thử hỏi: Bạn tên "
                                                        "gì?')),\n"
                                                        '            for (final t in _turns) Align(alignment: t.user ? '
                                                        'Alignment.centerRight : Alignment.centerLeft, child: '
                                                        'Container(constraints: const BoxConstraints(maxWidth: 520), '
                                                        'margin: const EdgeInsets.symmetric(vertical: 6), padding: '
                                                        'const EdgeInsets.all(14), decoration: BoxDecoration(color: '
                                                        't.user ? scheme.primaryContainer : '
                                                        'scheme.surfaceContainerHighest, borderRadius: '
                                                        'BorderRadius.circular(16)), child: Column(mainAxisSize: '
                                                        'MainAxisSize.min, crossAxisAlignment: '
                                                        "CrossAxisAlignment.start, children: [Text(t.user ? 'Bạn' : "
                                                        "'Biển', style: const TextStyle(fontWeight: FontWeight.bold)), "
                                                        'Text(t.text), if (t.route != null) Text(t.route!, style: '
                                                        'const TextStyle(fontSize: 11))])))\n'
                                                        '          ])),\n'
                                                        '          if (_service.mockReady) ...[\n'
                                                        '            SwitchListTile(\n'
                                                        '              contentPadding: EdgeInsets.zero,\n'
                                                        "              title: const Text('Điều khiển đèn giả lập'),\n"
                                                        "              subtitle: const Text('RAM ONLY · Không gửi lệnh "
                                                        "MQTT/ESP32'),\n"
                                                        '              value: _mockMode,\n'
                                                        '              onChanged: _busy ? null : _toggleMock,\n'
                                                        '            ),\n'
                                                        '            if (_mockMode) ...[\n'
                                                        '              Row(children: [\n'
                                                        '                Icon(_mockSnapshot == null || _mockBlocked ? '
                                                        "Icons.help_outline : (_mockSnapshot!['ram_state'] == 'ON' ? "
                                                        'Icons.lightbulb : Icons.lightbulb_outline), color: '
                                                        'scheme.primary),\n'
                                                        '                const SizedBox(width: 8),\n'
                                                        '                Expanded(child: Text(_mockSnapshot == null ? '
                                                        "'RAM: chưa rõ · $_mockStatus' : 'RAM nội bộ: "
                                                        "${_mockSnapshot!['ram_state']} · Lệnh: "
                                                        "${_mockSnapshot!['commands']} · $_mockStatus')),\n"
                                                        '              ]),\n'
                                                        '              Row(children: [\n'
                                                        '                Expanded(child: Text(_mockSyncedAt == null ? '
                                                        "'Chưa có ảnh chụp trạng thái' : 'Đọc lúc "
                                                        '${_mockSyncedAt!.toLocal().toString().substring(11,19)} · '
                                                        '${_busy ? "tạm dừng polling" : "polling 3 giây"}\', style: '
                                                        'const TextStyle(fontSize: 12))),\n'
                                                        "                IconButton(tooltip: 'Đọc RAM (không gửi "
                                                        "lệnh)', onPressed: (_busy || _mockBlocked || !_foreground || "
                                                        '_token == null) ? null : () => _refreshMock(_token!), icon: '
                                                        'const Icon(Icons.refresh)),\n'
                                                        '              ]),\n'
                                                        "              if (_mockBlocked) const Text('Đã khóa. Không "
                                                        'gửi lại. RAM nội bộ không phải xác nhận thiết bị. Tắt chế độ '
                                                        'giả lập để tiếp tục chat; kiểm tra API trước khi kết nối '
                                                        "lại.'),\n"
                                                        '            ],\n'
                                                        '          ],\n'
                                                        '          if (_service.deviceReadReady && !_mockMode) '
                                                        'OutlinedButton.icon(\n'
                                                        '            onPressed: (_busy || _voiceActive || '
                                                        "!_foreground) ? null : () => _send(readQuery: 'Đèn thật đang "
                                                        "bật hay tắt?'),\n"
                                                        '            icon: const Icon(Icons.info_outline),\n'
                                                        "            label: const Text('Đọc trạng thái đèn thật (chỉ "
                                                        "đọc)'),\n"
                                                        '          ),\n'
                                                        '          if (_service.ledLabMode != null && !_mockMode) '
                                                        'OutlinedButton.icon(\n'
                                                        '            onPressed: (_busy || _voiceActive || !_foreground '
                                                        '|| _labBlocked || !_audioReady) ? null : _runLedLab,\n'
                                                        '            icon: const Icon(Icons.lightbulb_outline),\n'
                                                        "            label: Text(_labBlocked ? 'LED lab đã khóa' : "
                                                        "(_service.ledLabMode == 'usb_led' ? 'Thử LED USB bằng giọng "
                                                        "nói' : 'Thử LED giả lập · Dual-ASR')),\n"
                                                        '          ),\n'
                                                        '          if (_service.sessionReady) ...[\n'
                                                        '            Text(_voiceStatus),\n'
                                                        '            FilledButton.icon(\n'
                                                        "              onPressed: _voiceActive ? () => _endVoice('Đã "
                                                        "dừng phiên theo yêu cầu.') : ((_busy || (_mockMode && "
                                                        '_mockBlocked)) ? null : () => _startVoice()),\n'
                                                        '              icon: Icon(_voiceActive ? Icons.stop : '
                                                        'Icons.mic),\n'
                                                        "              label: Text(_voiceActive ? 'Dừng hội thoại' : "
                                                        "'Bắt đầu hội thoại'),\n"
                                                        '            ),\n'
                                                        '            if (_service.wakeReady && !_voiceActive && '
                                                        '!_mockMode) OutlinedButton.icon(\n'
                                                        '              onPressed: _busy ? null : () => '
                                                        '_startVoice(waitForWake: true),\n'
                                                        '              icon: const Icon(Icons.hearing),\n'
                                                        "              label: const Text('Chờ gọi Biển ơi (thử "
                                                        "nghiệm)'),\n"
                                                        '            ),\n'
                                                        '          ],\n'
                                                        '          if (_latestWav != null && !_voiceActive) '
                                                        'Align(alignment: Alignment.centerLeft, child: '
                                                        'TextButton.icon(\n'
                                                        '            onPressed: _playing ? stopBienWav : (_busy ? null '
                                                        ': _playLatest),\n'
                                                        '            icon: Icon(_playing ? Icons.stop : '
                                                        'Icons.volume_up),\n'
                                                        "            label: Text(_playing ? 'Dừng phát' : 'Phát câu "
                                                        "trả lời mới nhất'),\n"
                                                        '          )),\n'
                                                        '          Row(crossAxisAlignment: CrossAxisAlignment.end, '
                                                        'children: [Expanded(child: TextField(controller: _input, '
                                                        'enabled: !_busy, maxLength: 600, minLines: 1, maxLines: 3, '
                                                        "decoration: const InputDecoration(hintText: 'Nhập câu "
                                                        "hỏi...'))), if (_audioReady) IconButton(tooltip: _recording ? "
                                                        "'Hủy thu âm' : 'Thu âm 6 giây (thay nội dung ô nhập)', "
                                                        'onPressed: _voiceActive ? null : (_recording ? '
                                                        'cancelBienAudio : (_busy ? null : _record)), icon: '
                                                        'Icon(_recording ? Icons.stop : Icons.mic)), '
                                                        "IconButton(tooltip: 'Gửi', onPressed: (_busy || (_mockMode && "
                                                        '_mockBlocked)) ? null : _send, icon: const '
                                                        'Icon(Icons.send))]),\n'
                                                        '        ],\n'
                                                        '      ]))))),\n'
                                                        '    );\n'
                                                        '  }\n'
                                                        '}\n'),
 'smart_light_app/lib/services/bien_preview_service.dart': ('807ee0d6bdcbc9cddbb51f49c3eb0ad672a3e854a8a042e5ec7c1f7d2ea6e59e',
                                                            "import 'dart:async';\n"
                                                            "import 'dart:convert';\n"
                                                            "import 'dart:typed_data';\n"
                                                            "import 'package:http/http.dart' as http;\n"
                                                            '\n'
                                                            'class BienPreviewService {\n'
                                                            "  static bool get supported => ['http://127.0.0.1:8092', "
                                                            "'http://127.0.0.1:8090'].contains(Uri.base.origin);\n"
                                                            '  bool ttsReady = false;\n'
                                                            '  bool sessionReady = false;\n'
                                                            '  bool wakeReady = false;\n'
                                                            '  bool mockReady = false;\n'
                                                            '  bool deviceReadReady = false;\n'
                                                            '  String? ledLabMode;\n'
                                                            '  final http.Client _client = http.Client();\n'
                                                            '  Future<Map<String, dynamic>> _request(String path, '
                                                            'String token, {String? text, List<Map<String, String>>? '
                                                            'history, Duration timeout = const Duration(seconds: '
                                                            '150)}) async {\n'
                                                            "    if (!supported) throw StateError('Local preview "
                                                            "only');\n"
                                                            "    final request = http.Request(text == null ? 'GET' : "
                                                            "'POST', Uri.parse('http://127.0.0.1:8091/bien/$path'))\n"
                                                            '      ..followRedirects = false\n'
                                                            "      ..headers['Authorization'] = 'Bearer $token';\n"
                                                            '    if (text != null) {\n'
                                                            "      request.headers['Content-Type'] = "
                                                            "'application/json';\n"
                                                            "      request.bodyBytes = utf8.encode(jsonEncode({'text': "
                                                            "text, if (history != null) 'history': history}));\n"
                                                            '    }\n'
                                                            '    // Use a separate short-lived client for read-only '
                                                            'polling; close on timeout.\n'
                                                            "    final readClient = path == 'mock-state' ? "
                                                            'http.Client() : null;\n'
                                                            '    late final http.Response response;\n'
                                                            '    try {\n'
                                                            '      response = await (() async => '
                                                            'http.Response.fromStream(await (readClient ?? '
                                                            '_client).send(request)))().timeout(timeout);\n'
                                                            '    } finally {\n'
                                                            '      readClient?.close();\n'
                                                            '    }\n'
                                                            '    if (response.statusCode != 200) throw '
                                                            "StateError('HTTP ${response.statusCode}');\n"
                                                            '    final decoded = '
                                                            'jsonDecode(utf8.decode(response.bodyBytes));\n'
                                                            '    if (decoded is! Map<String, dynamic> || '
                                                            "decoded['preview_only'] != true) throw const "
                                                            "FormatException('Invalid preview');\n"
                                                            '    return decoded;\n'
                                                            '  }\n'
                                                            '  Future<bool> connect(String token) async {\n'
                                                            "    final data = await _request('health', token);\n"
                                                            "    if (data['status'] != 'ok' || !['9.10A', '9.10B', "
                                                            "'9.10C', '9.10D.1', '9.10D.2'].contains(data['phase'])) "
                                                            "throw const FormatException('Invalid health');\n"
                                                            "    ttsReady = ['9.10C', '9.10D.1', "
                                                            "'9.10D.2'].contains(data['phase']) && data['tts'] == "
                                                            'true;\n'
                                                            '    sessionReady = Uri.base.origin == '
                                                            "'http://127.0.0.1:8092' && ['9.10D.1', "
                                                            "'9.10D.2'].contains(data['phase']) && data['context'] == "
                                                            "true && data['audio'] == true && ttsReady;\n"
                                                            "    wakeReady = sessionReady && data['phase'] == "
                                                            "'9.10D.2' && data['wake'] == true;\n"
                                                            "    mockReady = sessionReady && data['mock_tools'] == "
                                                            "true && data['mock_phase'] == '9.10E.1' && "
                                                            "data['device_control'] == false;\n"
                                                            "    deviceReadReady = data['device_read_only'] == true && "
                                                            "data['device_read_phase'] == '9.10E.4.2' && "
                                                            "data['device_control'] == false;\n"
                                                            '    ledLabMode = sessionReady && deviceReadReady && '
                                                            "data['led_lab_phase'] == '9.10E.4.3B' && ['simulation', "
                                                            "'usb_led'].contains(data['led_lab_mode']) ? "
                                                            "data['led_lab_mode'] as String : null;\n"
                                                            "    return ['9.10B', '9.10C', '9.10D.1', "
                                                            "'9.10D.2'].contains(data['phase']) && data['audio'] == "
                                                            'true;\n'
                                                            '  }\n'
                                                            '  Future<Map<String, dynamic>> chat(String token, String '
                                                            'text) async {\n'
                                                            "    final data = await _request('chat', token, text: "
                                                            'text);\n'
                                                            "    if (data['reply'] is! String || data['route'] is! "
                                                            "String) throw const FormatException('Invalid answer');\n"
                                                            '    return data;\n'
                                                            '  }\n'
                                                            '  Future<Map<String, dynamic>> sessionChat(String token, '
                                                            'String text, List<Map<String, String>> history) async {\n'
                                                            "    if (!sessionReady) throw StateError('Voice session "
                                                            "unavailable');\n"
                                                            "    final data = await _request('session-chat', token, "
                                                            'text: text, history: history);\n'
                                                            "    if (data['reply'] is! String || data['route'] is! "
                                                            "String) throw const FormatException('Invalid answer');\n"
                                                            "    final reply = data['reply'] as String;\n"
                                                            '    if (reply.trim().isEmpty || reply.length > 600) throw '
                                                            "const FormatException('Invalid answer');\n"
                                                            '    return data;\n'
                                                            '  }\n'
                                                            '  Future<Map<String, dynamic>> mockState(String token) '
                                                            'async {\n'
                                                            "    if (!mockReady) throw StateError('Mock tools "
                                                            "unavailable');\n"
                                                            "    final data = await _request('mock-state', token, "
                                                            'timeout: const Duration(seconds: 5));\n'
                                                            "    if (data['simulated'] != true || !['ON', "
                                                            "'OFF'].contains(data['ram_state']) ||\n"
                                                            "        data['commands'] is! int || "
                                                            "data['control_requests'] is! int ||\n"
                                                            "        (data['commands'] as int) < 0 || "
                                                            "(data['control_requests'] as int) < (data['commands'] as "
                                                            'int) ||\n'
                                                            "        data['fault_latched'] is! bool) throw const "
                                                            "FormatException('Invalid RAM state');\n"
                                                            '    return data;\n'
                                                            '  }\n'
                                                            '  Future<Map<String, dynamic>> mockChat(String token, '
                                                            'String text, List<Map<String, String>> history) async {\n'
                                                            "    if (!mockReady) throw StateError('Mock tools "
                                                            "unavailable');\n"
                                                            "    final data = await _request('mock-chat', token, text: "
                                                            'text, history: history);\n'
                                                            "    final reply = data['reply'];\n"
                                                            "    final tool = data['tool'];\n"
                                                            "    if (data['simulated'] != true || reply is! String || "
                                                            'reply.trim().isEmpty || reply.length > 600 ||\n'
                                                            "        data['route'] is! String || tool is! Map<String, "
                                                            "dynamic> || data['fault_latched'] is! bool) {\n"
                                                            "      throw const FormatException('Invalid mock "
                                                            "response');\n"
                                                            '    }\n'
                                                            "    final status = tool['status'];\n"
                                                            "    if (status == 'STATE_CONFIRMED' || status == "
                                                            "'ALREADY_IN_STATE') {\n"
                                                            "      if (data['route'] != 'mock_gateway_tool' || "
                                                            "!['ON','OFF'].contains(tool['state']) ||\n"
                                                            "          tool['state'] != data['intent'] || "
                                                            "tool['command_sent'] != (status == 'STATE_CONFIRMED') ||\n"
                                                            "          data['fault_latched'] != false) throw const "
                                                            "FormatException('Invalid mock confirmation');\n"
                                                            "    } else if (status == 'NO_TOOL') {\n"
                                                            "      if (tool['state'] != null || tool['command_sent'] "
                                                            "!= null) throw const FormatException('Invalid no-tool "
                                                            "result');\n"
                                                            '    } else if '
                                                            "(['NOT_SENT','UNCONFIRMED','FAULT_LATCHED'].contains(status)) "
                                                            '{\n'
                                                            "      if (data['fault_latched'] != true || tool['state'] "
                                                            "!= null) throw const FormatException('Invalid fault "
                                                            "result');\n"
                                                            '    } else {\n'
                                                            "      throw const FormatException('Unknown mock "
                                                            "status');\n"
                                                            '    }\n'
                                                            '    return data;\n'
                                                            '  }\n'
                                                            '  Future<bool> detectWake(String token, Uint8List pcm) '
                                                            'async {\n'
                                                            '    if (!wakeReady || Uri.base.origin != '
                                                            "'http://127.0.0.1:8092' || pcm.length != 192000) throw "
                                                            "StateError('Wake preview unavailable');\n"
                                                            "    final request = http.Request('POST', "
                                                            "Uri.parse('http://127.0.0.1:8091/bien/wake'))\n"
                                                            '      ..followRedirects = false\n'
                                                            "      ..headers['Authorization'] = 'Bearer $token'\n"
                                                            "      ..headers['Content-Type'] = "
                                                            "'application/octet-stream'\n"
                                                            '      ..bodyBytes = pcm;\n'
                                                            '    final response = await (() async => '
                                                            'http.Response.fromStream(await '
                                                            '_client.send(request)))().timeout(const Duration(seconds: '
                                                            '90));\n'
                                                            '    final data = '
                                                            'jsonDecode(utf8.decode(response.bodyBytes));\n'
                                                            '    if (response.statusCode != 200 || data is! '
                                                            "Map<String, dynamic> || data['preview_only'] != true || "
                                                            "data['wake_detected'] is! bool) {\n"
                                                            "      throw StateError('Wake preview failed');\n"
                                                            '    }\n'
                                                            "    return data['wake_detected'] as bool;\n"
                                                            '  }\n'
                                                            '  Future<String> transcribe(String token, Uint8List pcm) '
                                                            'async {\n'
                                                            "    if (Uri.base.origin != 'http://127.0.0.1:8092' || "
                                                            "pcm.length != 192000) throw StateError('Invalid "
                                                            "capture');\n"
                                                            "    final request = http.Request('POST', "
                                                            "Uri.parse('http://127.0.0.1:8091/bien/transcribe'))\n"
                                                            '      ..followRedirects = false\n'
                                                            "      ..headers['Authorization'] = 'Bearer $token'\n"
                                                            "      ..headers['Content-Type'] = "
                                                            "'application/octet-stream'\n"
                                                            '      ..bodyBytes = pcm;\n'
                                                            '    final response = await (() async => '
                                                            'http.Response.fromStream(await '
                                                            '_client.send(request)))().timeout(const Duration(seconds: '
                                                            '90));\n'
                                                            '    final data = '
                                                            'jsonDecode(utf8.decode(response.bodyBytes));\n'
                                                            '    if (response.statusCode != 200 || data is! '
                                                            "Map<String, dynamic> || data['preview_only'] != true || "
                                                            "data['transcript'] is! String) {\n"
                                                            "      if (data is Map && data['error'] == 'no_speech') "
                                                            "throw StateError('Không phát hiện tiếng nói.');\n"
                                                            "      if (data is Map && data['error'] == 'clipping') "
                                                            "throw StateError('Âm thanh quá lớn, hãy thử lại.');\n"
                                                            "      throw StateError('ASR không phản hồi hợp lệ.');\n"
                                                            '    }\n'
                                                            "    final text = data['transcript'] as String;\n"
                                                            '    if (text.trim().isEmpty || text.length > 600) throw '
                                                            "const FormatException('Invalid transcript');\n"
                                                            '    return text;\n'
                                                            '  }\n'
                                                            '  Future<Uint8List> synthesize(String token, String '
                                                            'reply) async {\n'
                                                            '    if (!ttsReady || Uri.base.origin != '
                                                            "'http://127.0.0.1:8092') throw StateError('TTS "
                                                            "unavailable');\n"
                                                            "    final data = await _request('tts', token, text: "
                                                            'reply);\n'
                                                            "    final encoded = data['wav_base64'];\n"
                                                            '    if (encoded is! String || encoded.length > 4194304) '
                                                            "throw const FormatException('Invalid WAV');\n"
                                                            '    final wav = base64Decode(encoded);\n'
                                                            '    if (wav.length < 44 || wav.length > 3145728 || '
                                                            'ascii.decode(wav.sublist(0,4), allowInvalid: true) != '
                                                            "'RIFF' || ascii.decode(wav.sublist(8,12), allowInvalid: "
                                                            "true) != 'WAVE') {\n"
                                                            "      throw const FormatException('Invalid WAV');\n"
                                                            '    }\n'
                                                            '    return wav;\n'
                                                            '  }\n'
                                                            '  Future<Map<String, dynamic>> _ledLabRequest(String '
                                                            'token, String action, Uint8List bytes, String '
                                                            'contentType) async {\n'
                                                            '    final mode = ledLabMode;\n'
                                                            '    if (mode == null || Uri.base.origin != '
                                                            "'http://127.0.0.1:8092' || "
                                                            "!['propose','commit','cancel'].contains(action)) throw "
                                                            "StateError('LED lab unavailable');\n"
                                                            "    final request = http.Request('POST', "
                                                            "Uri.parse('http://127.0.0.1:8091/bien/led-lab/$action'))\n"
                                                            '      ..followRedirects = false\n'
                                                            "      ..headers['Authorization'] = 'Bearer $token'\n"
                                                            "      ..headers['Content-Type'] = contentType\n"
                                                            '      ..bodyBytes = bytes;\n'
                                                            '    final client = http.Client();\n'
                                                            '    try {\n'
                                                            '      final response = await (() async => '
                                                            'http.Response.fromStream(await '
                                                            'client.send(request)))().timeout(Duration(seconds: action '
                                                            "== 'propose' ? 90 : 35));\n"
                                                            '      final data = '
                                                            'jsonDecode(utf8.decode(response.bodyBytes));\n'
                                                            '      if (response.statusCode != 200 || data is! '
                                                            "Map<String, dynamic> || data['lab_mode'] != mode || "
                                                            "data['status'] is! String || data['fault_latched'] is! "
                                                            "bool) throw const FormatException('Invalid LED lab "
                                                            "response');\n"
                                                            '      return data;\n'
                                                            '    } finally { client.close(); }\n'
                                                            '  }\n'
                                                            '  Future<Map<String, dynamic>> ledLabPropose(String '
                                                            'token, Uint8List pcm) async {\n'
                                                            "    if (pcm.length != 192000) throw StateError('Invalid "
                                                            "capture');\n"
                                                            "    final data = await _ledLabRequest(token, 'propose', "
                                                            "pcm, 'application/octet-stream');\n"
                                                            "    if (data['status'] == 'PROPOSED') {\n"
                                                            "      final id = data['proposal_id']; final text = "
                                                            "data['transcript'];\n"
                                                            '      if (id is! String || '
                                                            "!RegExp(r'^[A-Za-z0-9_-]{32}$').hasMatch(id) || text is! "
                                                            'String || text.trim().isEmpty || text.length > 600 || '
                                                            "!['ON','OFF'].contains(data['target']) || "
                                                            "data['expires_in'] != 20 || data['fault_latched'] != "
                                                            "false) throw const FormatException('Invalid proposal');\n"
                                                            '    } else if '
                                                            "(!['VETO','FAULT_LATCHED'].contains(data['status'])) { "
                                                            "throw const FormatException('Invalid proposal status'); "
                                                            '}\n'
                                                            '    return data;\n'
                                                            '  }\n'
                                                            '  Future<Map<String, dynamic>> ledLabFinish(String token, '
                                                            'String id, {required bool commit}) => '
                                                            "_ledLabRequest(token, commit ? 'commit' : 'cancel', "
                                                            "Uint8List.fromList(utf8.encode(jsonEncode({'proposal_id':id}))), "
                                                            "'application/json');\n"
                                                            '  void close() => _client.close();\n'
                                                            '}\n')}
def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--root',default='.'); parser.add_argument('--apply',action='store_true'); args=parser.parse_args()
    root=Path(args.root).resolve(); changes=[]
    try:
        for name,(expected,new) in PATCHES.items():
            path=root/name; old=path.read_text(encoding='utf-8-sig')
            if old==new: continue
            if hashlib.sha256(old.encode()).hexdigest()!=expected: raise ValueError('Unexpected source: '+name)
            changes.append((path,new))
        for path,new in changes:
            backup=path.with_name(path.name+'.pre910e43b.bak')
            if backup.exists() and backup.read_bytes()!=path.read_bytes(): raise ValueError('Backup conflict: '+str(backup))
        for path,new in changes: print('MODIFY:',path)
        if not changes: print('ALREADY_INSTALLED'); return
        if not args.apply: print('DRY_RUN_PASS'); return
        for path,new in changes:
            backup=path.with_name(path.name+'.pre910e43b.bak')
            if not backup.exists(): backup.write_bytes(path.read_bytes())
        for path,new in changes: path.write_text(new,encoding='utf-8')
        print('APPLY_PASS')
    except (OSError,ValueError) as e: print('STOP:',e); sys.exit(1)
if __name__=='__main__': main()
