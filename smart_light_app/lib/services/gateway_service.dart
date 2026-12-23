import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

class GatewayException implements Exception {
  final int? statusCode;
  final String message;
  const GatewayException(this.message, {this.statusCode});
}

class GatewayService {
  final http.Client _client = http.Client();

  Future<Map<String, dynamic>> _request(
    String path,
    String token, {
    bool post = false,
    Map<String, String>? body,
  }) async {
    final uri = Uri.base.resolve(path);
    final headers = <String, String>{
      'Accept': 'application/json',
      'Authorization': 'Bearer $token',
      if (body != null) 'Content-Type': 'application/json',
    };
    late http.Response response;
    try {
      response =
          await (post
                  ? _client.post(
                      uri,
                      headers: headers,
                      body: body == null ? null : jsonEncode(body),
                    )
                  : _client.get(uri, headers: headers))
              .timeout(const Duration(seconds: 15));
    } on TimeoutException {
      throw const GatewayException('Gateway request timed out.');
    } on http.ClientException {
      throw const GatewayException('Cannot reach the Gateway.');
    }
    if (response.statusCode != 200) {
      final message = switch (response.statusCode) {
        401 => 'Invalid or expired Gateway token.',
        409 => 'Another request is being processed.',
        422 => 'Invalid request.',
        503 => 'MQTT or device connection unavailable.',
        504 => 'Device response not confirmed. Synchronize before retrying.',
        _ => 'Gateway request failed (HTTP ${response.statusCode}).',
      };
      throw GatewayException(message, statusCode: response.statusCode);
    }
    try {
      final decoded = jsonDecode(utf8.decode(response.bodyBytes));
      if (decoded is Map<String, dynamic>) return decoded;
    } on FormatException {
      // Never display the response body or credentials in the UI.
    }
    throw const GatewayException('Invalid Gateway response.');
  }

  Future<Map<String, dynamic>> state(String token) =>
      _request('/api/device/state', token);

  Future<Map<String, dynamic>> sync(String token) =>
      _request('/api/device/sync', token, post: true);

  Future<Map<String, dynamic>> control(String token, String state) => _request(
    '/api/device/control',
    token,
    post: true,
    body: {'state': state},
  );

  void close() => _client.close();
}
