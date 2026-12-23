import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:smart_light_app/services/softap_direct_service.dart';

void main() {
  final token = List.filled(64, 'a').join(); // Dummy test token only.
  const base = 'https://192.168.4.1/api/direct';
  SoftAPDirectService service(Future<http.Response> Function(http.Request) f) {
    final api = SoftAPDirectService(clientFactory: () => MockClient(f));
    addTearDown(api.close);
    return api;
  }

  String? header(http.Request r, String key) => r.headers[key.toLowerCase()];
  test('health is GET without token', () async {
    final api = service((r) async {
      expect(r.url.toString(), '$base/health');
      expect(r.method, 'GET');
      expect(header(r, 'authorization'), isNull);
      return http.Response(
        '{"status":"ok","mode":"softap_direct","transport":"https"}',
        200,
      );
    });
    await api.health();
  });
  test('state parses authenticated response', () async {
    final api = service((r) async {
      expect(r.method, 'GET');
      expect(r.url.toString(), '$base/state');
      expect(header(r, 'authorization'), 'Bearer $token');
      return http.Response('{"state":"OFF","revision":1}', 200);
    });
    final s = await api.state(token);
    expect(s.state, 'OFF');
    expect(s.revision, 1);
  });
  for (final target in ['ON', 'OFF']) {
    test('control $target uses exact plain text contract', () async {
      final api = service((r) async {
        expect(r.url.toString(), '$base/control');
        expect(r.method, 'POST');
        expect(header(r, 'authorization'), 'Bearer $token');
        expect(header(r, 'content-type'), 'text/plain');
        expect(header(r, 'x-smartlight-direct'), '1');
        expect(r.body, target);
        return http.Response('{"state":"$target","revision":2}', 200);
      });
      expect((await api.control(token, target)).state, target);
    });
  }
  test('sync only reads state', () async {
    final api = service((r) async {
      expect(r.method, 'GET');
      expect(r.url.toString(), '$base/state');
      return http.Response('{"state":"ON","revision":5}', 200);
    });
    expect((await api.sync(token)).revision, 5);
  });
  test('exit requires positive acknowledgement', () async {
    final api = service((r) async {
      expect(r.url.toString(), '$base/exit');
      expect(r.method, 'POST');
      expect(r.body, 'EXIT');
      expect(header(r, 'content-type'), 'text/plain');
      expect(header(r, 'x-smartlight-direct'), '1');
      return http.Response('{"exiting":true}', 200);
    });
    await api.exit(token);
  });
  test('invalid token and command send no requests', () async {
    final api = service((r) async => throw StateError('Unexpected request'));
    await expectLater(api.state('bad'), throwsA(isA<SoftAPDirectException>()));
    await expectLater(
      api.control(token, 'TOGGLE'),
      throwsA(isA<SoftAPDirectException>()),
    );
  });
  for (final status in [403, 503]) {
    test('HTTP $status is not success', () async {
      final api = service((r) async => http.Response('not JSON', status));
      await expectLater(
        api.state(token),
        throwsA(
          isA<SoftAPDirectException>().having(
            (e) => e.statusCode,
            'status',
            status,
          ),
        ),
      );
    });
  }
  test('malformed state is rejected', () async {
    final api = service(
      (r) async => http.Response('{"state":"UNKNOWN","revision":1}', 200),
    );
    await expectLater(api.state(token), throwsA(isA<SoftAPDirectException>()));
  });
  test('mismatched control response never retried', () async {
    var calls = 0;
    final api = service((r) async {
      calls++;
      return http.Response('{"state":"OFF","revision":1}', 200);
    });
    await expectLater(
      api.control(token, 'ON'),
      throwsA(isA<SoftAPDirectException>()),
    );
    expect(calls, 1);
  });
  test('network failure never retries command', () async {
    var calls = 0;
    final api = service((r) async {
      calls++;
      throw http.ClientException('offline');
    });
    await expectLater(
      api.control(token, 'ON'),
      throwsA(isA<SoftAPDirectException>()),
    );
    expect(calls, 1);
  });
  test('concurrent requests are rejected', () async {
    final pending = Completer<http.Response>();
    final api = service((r) => pending.future);
    final first = api.state(token);
    await expectLater(
      api.control(token, 'ON'),
      throwsA(isA<SoftAPDirectException>()),
    );
    pending.complete(http.Response('{"state":"OFF","revision":1}', 200));
    await first;
  });
  test('timeout never retries command', () async {
    var calls = 0;
    final pending = Completer<http.Response>();
    final api = SoftAPDirectService(
      timeout: const Duration(milliseconds: 20),
      clientFactory: () => MockClient((r) {
        calls++;
        return pending.future;
      }),
    );
    addTearDown(api.close);
    await expectLater(
      api.control(token, 'ON'),
      throwsA(isA<SoftAPDirectException>()),
    );
    expect(calls, 1);
    pending.complete(http.Response('{"state":"ON","revision":2}', 200));
  });
  test('closed service refuses requests', () async {
    final api = service((r) async => throw StateError('Unexpected request'));
    api.close();
    await expectLater(api.state(token), throwsA(isA<SoftAPDirectException>()));
  });
}
