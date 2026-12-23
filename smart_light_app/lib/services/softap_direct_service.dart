import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

class SoftAPDirectException implements Exception {
  final String message;
  final int? statusCode;
  const SoftAPDirectException(this.message, {this.statusCode});
  @override
  String toString() => message;
}

class DirectSnapshot {
  final String state;
  final int revision;
  const DirectSnapshot(this.state, this.revision);

  factory DirectSnapshot.fromJson(Map<String, dynamic> data) {
    final state = data['state'];
    final revision = data['revision'];
    if ((state != 'ON' && state != 'OFF') ||
        revision is! int ||
        revision < 0 ||
        revision > 0xffffffff) {
      throw const SoftAPDirectException('Invalid Direct state response.');
    }
    return DirectSnapshot(state as String, revision);
  }
}

/// API contract for firmware 8G.1. Browser access additionally requires
/// an explicit CORS allowlist and browser local-network permission where needed.
/// Never stores tokens or disables TLS certificate verification.
class SoftAPDirectService {
  SoftAPDirectService({
    http.Client Function()? clientFactory,
    this.timeout = const Duration(seconds: 10),
  }) : _clientFactory = clientFactory ?? (() => http.Client());

  static const baseUrl = 'https://192.168.4.1';
  final http.Client Function() _clientFactory;
  final Duration timeout;
  bool _busy = false;
  bool _closed = false;
  http.Client? _activeClient;

  Future<Map<String, dynamic>> _request(
    String path, {
    String? token,
    String? body,
  }) async {
    if (_closed) {
      throw const SoftAPDirectException('Direct service closed.');
    }
    if (_busy) {
      throw const SoftAPDirectException(
        'Another Direct request is in progress.',
      );
    }
    if (token != null && !RegExp(r'^[0-9a-f]{64}$').hasMatch(token)) {
      throw const SoftAPDirectException('Invalid Direct token format.');
    }
    _busy = true;
    http.Client? client;
    try {
      client = _clientFactory();
      _activeClient = client;
      final request = http.Request(
        body == null ? 'GET' : 'POST',
        Uri.parse('$baseUrl/api/direct/$path'),
      )..followRedirects = false;
      request.headers['Accept'] = 'application/json';
      if (token != null) request.headers['Authorization'] = 'Bearer $token';
      if (body != null) {
        request.bodyBytes = ascii.encode(body);
        request.headers['Content-Type'] = 'text/plain';
        request.headers['X-SmartLight-Direct'] = '1';
      }
      final response = await client
          .send(request)
          .then(http.Response.fromStream)
          .timeout(timeout);
      if (_closed) throw const SoftAPDirectException('Direct service closed.');
      if (response.statusCode != 200) {
        final message = switch (response.statusCode) {
          400 => 'Invalid Direct request.',
          403 => 'Direct token or request origin not allowed.',
          503 => 'Direct session unavailable.',
          _ => 'Direct request failed (HTTP ${response.statusCode}).',
        };
        throw SoftAPDirectException(message, statusCode: response.statusCode);
      }
      final decoded = jsonDecode(utf8.decode(response.bodyBytes));
      if (decoded is! Map<String, dynamic>) {
        throw const SoftAPDirectException('Invalid Direct response.');
      }
      return decoded;
    } on TimeoutException {
      throw const SoftAPDirectException(
        'Direct request timed out. State unknown; synchronize before retrying.',
      );
    } on http.ClientException {
      throw const SoftAPDirectException(
        'Cannot reach Direct API. Check Wi-Fi, TLS and browser permissions. State unknown.',
      );
    } on FormatException {
      throw const SoftAPDirectException('Invalid Direct response.');
    } finally {
      client?.close();
      _activeClient = null;
      _busy = false;
    }
  }

  Future<void> health() async {
    final data = await _request('health');
    if (data['status'] != 'ok' ||
        data['mode'] != 'softap_direct' ||
        data['transport'] != 'https') {
      throw const SoftAPDirectException('Unexpected Direct health response.');
    }
  }

  Future<DirectSnapshot> state(String token) async =>
      DirectSnapshot.fromJson(await _request('state', token: token));

  Future<DirectSnapshot> sync(String token) => state(token);

  Future<DirectSnapshot> control(String token, String target) async {
    if (target != 'ON' && target != 'OFF') {
      throw const SoftAPDirectException('Expected ON or OFF.');
    }
    final snapshot = DirectSnapshot.fromJson(
      await _request('control', token: token, body: target),
    );
    if (snapshot.state != target) {
      throw const SoftAPDirectException(
        'Requested state not confirmed. Synchronize before retrying.',
      );
    }
    return snapshot;
  }

  Future<void> exit(String token) async {
    final data = await _request('exit', token: token, body: 'EXIT');
    if (data['exiting'] != true) {
      throw const SoftAPDirectException('Exit not confirmed.');
    }
  }

  void close() {
    _closed = true;
    _activeClient?.close();
  }
}
