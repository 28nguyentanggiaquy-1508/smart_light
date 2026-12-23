import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'package:http/http.dart' as http;

class BienPreviewService {
  static bool get lanText {
    final u = Uri.base;
    if (u.scheme != 'https' || u.port != 8443) return false;
    final parts = u.host.split('.');
    if (parts.length != 4 || parts.any((p) => !RegExp(r'^[0-9]{1,3}$').hasMatch(p))) return false;
    final n = parts.map(int.parse).toList();
    if (n.any((v) => v > 255)) return false;
    return n[0] == 10 || (n[0] == 172 && n[1] >= 16 && n[1] <= 31) || (n[0] == 192 && n[1] == 168);
  }
  static bool get supported => lanText || ['http://127.0.0.1:8092', 'http://127.0.0.1:8090'].contains(Uri.base.origin);
  bool ttsReady = false;
  bool sessionReady = false;
  bool wakeReady = false;
  bool mockReady = false;
  bool deviceReadReady = false;
  String? ledLabMode;
  final http.Client _client = http.Client();
  Future<Map<String, dynamic>> _request(String path, String token, {String? text, List<Map<String, String>>? history, Duration timeout = const Duration(seconds: 150)}) async {
    if (!supported) throw StateError('Local preview only');
    if (lanText && (!['health', 'chat', 'tts', 'session-chat', 'mock-chat', 'mock-state', 'device-state'].contains(path) || (history != null && !['session-chat', 'mock-chat'].contains(path)))) throw StateError('LAN preview only');
    final uri = lanText ? Uri.base.resolve('/bien/$path') : Uri.parse('http://127.0.0.1:8091/bien/$path');
    final request = http.Request(text == null ? 'GET' : 'POST', uri)
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer $token';
    if (text != null) {
      request.headers['Content-Type'] = 'application/json';
      request.bodyBytes = utf8.encode(jsonEncode({'text': text, if (history != null) 'history': history}));
    }
    // Use a separate short-lived client for read-only polling; close on timeout.
    final readClient = ['mock-state', 'device-state'].contains(path) ? http.Client() : null;
    late final http.Response response;
    try {
      response = await (() async => http.Response.fromStream(await (readClient ?? _client).send(request)))().timeout(timeout);
    } finally {
      readClient?.close();
    }
    if (response.statusCode != 200) throw StateError('HTTP ${response.statusCode}');
    final decoded = jsonDecode(utf8.decode(response.bodyBytes));
    if (decoded is! Map<String, dynamic> || decoded['preview_only'] != true) throw const FormatException('Invalid preview');
    return decoded;
  }
  Future<bool> connect(String token) async {
    final data = await _request('health', token);
    if (lanText) {
      final device = data['phase'] == '9.10F.5';
      final session = device || data['phase'] == '9.10F.4';
      final speech = session || data['phase'] == '9.10F.3';
      if (data['status'] != 'ok' || !['9.10F.2', '9.10F.3', '9.10F.4', '9.10F.5'].contains(data['phase']) ||
          data['device_control'] != false || data['device_read_only'] != device || data['mock_tools'] != device ||
          (device && (data['mock_phase'] != '9.10E.1' || data['device_read_phase'] != '9.10E.4.2')) ||
          data['context'] != session || data['wake'] != session ||
          data['audio'] != speech || data['tts'] != speech) {
        throw const FormatException('Invalid LAN preview health');
      }
      ttsReady = speech; sessionReady = session; wakeReady = session;
      mockReady = device; deviceReadReady = device; ledLabMode = null;
      return speech;
    }
    if (data['status'] != 'ok' || !['9.10A', '9.10B', '9.10C', '9.10D.1', '9.10D.2'].contains(data['phase'])) throw const FormatException('Invalid health');
    ttsReady = ['9.10C', '9.10D.1', '9.10D.2'].contains(data['phase']) && data['tts'] == true;
    sessionReady = Uri.base.origin == 'http://127.0.0.1:8092' && ['9.10D.1', '9.10D.2'].contains(data['phase']) && data['context'] == true && data['audio'] == true && ttsReady;
    wakeReady = sessionReady && data['phase'] == '9.10D.2' && data['wake'] == true;
    mockReady = sessionReady && data['mock_tools'] == true && data['mock_phase'] == '9.10E.1' && data['device_control'] == false;
    deviceReadReady = data['device_read_only'] == true && data['device_read_phase'] == '9.10E.4.2' && data['device_control'] == false;
    ledLabMode = sessionReady && deviceReadReady && data['led_lab_phase'] == '9.10E.4.3B' && ['simulation', 'usb_led'].contains(data['led_lab_mode']) ? data['led_lab_mode'] as String : null;
    return ['9.10B', '9.10C', '9.10D.1', '9.10D.2'].contains(data['phase']) && data['audio'] == true;
  }
  Future<Map<String, dynamic>> chat(String token, String text) async {
    final data = await _request('chat', token, text: text);
    if (data['reply'] is! String || data['route'] is! String) throw const FormatException('Invalid answer');
    return data;
  }
  Future<Map<String, dynamic>> sessionChat(String token, String text, List<Map<String, String>> history) async {
    if (!sessionReady) throw StateError('Voice session unavailable');
    final data = await _request('session-chat', token, text: text, history: history);
    if (data['reply'] is! String || data['route'] is! String) throw const FormatException('Invalid answer');
    final reply = data['reply'] as String;
    if (reply.trim().isEmpty || reply.length > 600) throw const FormatException('Invalid answer');
    return data;
  }
  Future<Map<String, dynamic>> mockState(String token) async {
    if (!mockReady) throw StateError('Mock tools unavailable');
    final data = await _request('mock-state', token, timeout: const Duration(seconds: 5));
    if (data['simulated'] != true || !['ON', 'OFF'].contains(data['ram_state']) ||
        data['commands'] is! int || data['control_requests'] is! int ||
        (data['commands'] as int) < 0 || (data['control_requests'] as int) < (data['commands'] as int) ||
        data['fault_latched'] is! bool) throw const FormatException('Invalid RAM state');
    return data;
  }
  Future<Map<String, dynamic>> mockChat(String token, String text, List<Map<String, String>> history) async {
    if (!mockReady) throw StateError('Mock tools unavailable');
    final data = await _request('mock-chat', token, text: text, history: history);
    final reply = data['reply'];
    final tool = data['tool'];
    if (data['simulated'] != true || reply is! String || reply.trim().isEmpty || reply.length > 600 ||
        data['route'] is! String || tool is! Map<String, dynamic> || data['fault_latched'] is! bool) {
      throw const FormatException('Invalid mock response');
    }
    final status = tool['status'];
    if (status == 'STATE_CONFIRMED' || status == 'ALREADY_IN_STATE') {
      if (data['route'] != 'mock_gateway_tool' || !['ON','OFF'].contains(tool['state']) ||
          tool['state'] != data['intent'] || tool['command_sent'] != (status == 'STATE_CONFIRMED') ||
          data['fault_latched'] != false) throw const FormatException('Invalid mock confirmation');
    } else if (status == 'NO_TOOL') {
      if (tool['state'] != null || tool['command_sent'] != null) throw const FormatException('Invalid no-tool result');
    } else if (['NOT_SENT','UNCONFIRMED','FAULT_LATCHED'].contains(status)) {
      if (data['fault_latched'] != true || tool['state'] != null) throw const FormatException('Invalid fault result');
    } else {
      throw const FormatException('Unknown mock status');
    }
    return data;
  }
  Future<bool> detectWake(String token, Uint8List pcm) async {
    if (!wakeReady || (!lanText && Uri.base.origin != 'http://127.0.0.1:8092') || pcm.length != 192000) throw StateError('Wake preview unavailable');
    final request = http.Request('POST', lanText ? Uri.base.resolve('/bien/wake') : Uri.parse('http://127.0.0.1:8091/bien/wake'))
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer $token'
      ..headers['Content-Type'] = 'application/octet-stream'
      ..bodyBytes = pcm;
    final response = await (() async => http.Response.fromStream(await _client.send(request)))().timeout(const Duration(seconds: 90));
    final data = jsonDecode(utf8.decode(response.bodyBytes));
    if (response.statusCode != 200 || data is! Map<String, dynamic> || data['preview_only'] != true || data['wake_detected'] is! bool) {
      throw StateError('Wake preview failed');
    }
    return data['wake_detected'] as bool;
  }
  Future<String> transcribe(String token, Uint8List pcm) async {
    if ((!lanText && Uri.base.origin != 'http://127.0.0.1:8092') || pcm.length != 192000) throw StateError('Invalid capture');
    final request = http.Request('POST', lanText ? Uri.base.resolve('/bien/transcribe') : Uri.parse('http://127.0.0.1:8091/bien/transcribe'))
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer $token'
      ..headers['Content-Type'] = 'application/octet-stream'
      ..bodyBytes = pcm;
    final response = await (() async => http.Response.fromStream(await _client.send(request)))().timeout(const Duration(seconds: 90));
    final data = jsonDecode(utf8.decode(response.bodyBytes));
    if (response.statusCode != 200 || data is! Map<String, dynamic> || data['preview_only'] != true || data['transcript'] is! String) {
      if (data is Map && data['error'] == 'no_speech') throw StateError('Không phát hiện tiếng nói.');
      if (data is Map && data['error'] == 'clipping') throw StateError('Âm thanh quá lớn, hãy thử lại.');
      throw StateError('ASR không phản hồi hợp lệ.');
    }
    final text = data['transcript'] as String;
    if (text.trim().isEmpty || text.length > 600) throw const FormatException('Invalid transcript');
    return text;
  }
  Future<Uint8List> synthesize(String token, String reply) async {
    if (!ttsReady || (!lanText && Uri.base.origin != 'http://127.0.0.1:8092')) throw StateError('TTS unavailable');
    final data = await _request('tts', token, text: reply);
    final encoded = data['wav_base64'];
    if (encoded is! String || encoded.length > 4194304) throw const FormatException('Invalid WAV');
    final wav = base64Decode(encoded);
    if (wav.length < 44 || wav.length > 3145728 || ascii.decode(wav.sublist(0,4), allowInvalid: true) != 'RIFF' || ascii.decode(wav.sublist(8,12), allowInvalid: true) != 'WAVE') {
      throw const FormatException('Invalid WAV');
    }
    return wav;
  }
  Future<Map<String, dynamic>> _ledLabRequest(String token, String action, Uint8List bytes, String contentType) async {
    final mode = ledLabMode;
    if (mode == null || Uri.base.origin != 'http://127.0.0.1:8092' || !['propose','commit','cancel'].contains(action)) throw StateError('LED lab unavailable');
    final request = http.Request('POST', Uri.parse('http://127.0.0.1:8091/bien/led-lab/$action'))
      ..followRedirects = false
      ..headers['Authorization'] = 'Bearer $token'
      ..headers['Content-Type'] = contentType
      ..bodyBytes = bytes;
    final client = http.Client();
    try {
      final response = await (() async => http.Response.fromStream(await client.send(request)))().timeout(Duration(seconds: action == 'propose' ? 90 : 35));
      final data = jsonDecode(utf8.decode(response.bodyBytes));
      if (response.statusCode != 200 || data is! Map<String, dynamic> || data['lab_mode'] != mode || data['status'] is! String || data['fault_latched'] is! bool) throw const FormatException('Invalid LED lab response');
      return data;
    } finally { client.close(); }
  }
  Future<Map<String, dynamic>> ledLabPropose(String token, Uint8List pcm) async {
    if (pcm.length != 192000) throw StateError('Invalid capture');
    final data = await _ledLabRequest(token, 'propose', pcm, 'application/octet-stream');
    if (data['status'] == 'PROPOSED') {
      final id = data['proposal_id']; final text = data['transcript'];
      if (id is! String || !RegExp(r'^[A-Za-z0-9_-]{32}$').hasMatch(id) || text is! String || text.trim().isEmpty || text.length > 600 || !['ON','OFF'].contains(data['target']) || data['expires_in'] != 20 || data['fault_latched'] != false) throw const FormatException('Invalid proposal');
    } else if (!['VETO','FAULT_LATCHED'].contains(data['status'])) { throw const FormatException('Invalid proposal status'); }
    return data;
  }
  Future<Map<String, dynamic>> ledLabFinish(String token, String id, {required bool commit}) => _ledLabRequest(token, commit ? 'commit' : 'cancel', Uint8List.fromList(utf8.encode(jsonEncode({'proposal_id':id}))), 'application/json');
  void close() => _client.close();
}
