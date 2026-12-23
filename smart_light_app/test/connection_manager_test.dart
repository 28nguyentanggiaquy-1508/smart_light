import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:smart_light_app/services/connection_manager.dart';
import 'package:smart_light_app/services/gateway_service.dart';
import 'package:smart_light_app/services/softap_direct_service.dart';

class FakeGateway extends GatewayService {
  final calls = <String>[];
  Map<String, dynamic> snapshot = {
    'broker_connected': true,
    'subscriptions_ready': true,
    'device_online': true,
    'state': 'OFF',
  };
  Map<String, dynamic> reply = {
    'device_online': true,
    'state_source': 'sync_response',
    'request_id': 'test',
    'state': 'ON',
    'result': 'state_confirmed',
  };
  Completer<Map<String, dynamic>>? pending;
  @override
  Future<Map<String, dynamic>> state(String token) async {
    calls.add('state:$token');
    final wait = pending;
    if (wait != null) return wait.future;
    return snapshot;
  }

  @override
  Future<Map<String, dynamic>> sync(String token) async {
    calls.add('sync:$token');
    return reply;
  }

  @override
  Future<Map<String, dynamic>> control(String token, String state) async {
    calls.add('control:$token:$state');
    return reply;
  }
}

void main() {
  final directToken = List.filled(64, 'a').join();
  const gatewayToken = 'dummy-gateway-token';
  late FakeGateway gateway;
  late List<http.Request> directCalls;
  late ConnectionManager manager;
  late int directStatus;
  setUp(() {
    gateway = FakeGateway();
    directCalls = [];
    directStatus = 200;
    final direct = SoftAPDirectService(
      clientFactory: () => MockClient((r) async {
        directCalls.add(r);
        if (directStatus != 200) return http.Response('denied', directStatus);
        if (r.url.path.endsWith('/health'))
          return http.Response(
            '{"status":"ok","mode":"softap_direct","transport":"https"}',
            200,
          );
        if (r.url.path.endsWith('/exit'))
          return http.Response('{"exiting":true}', 200);
        final state = r.url.path.endsWith('/control') ? r.body : 'OFF';
        return http.Response('{"state":"$state","revision":1}', 200);
      }),
    );
    manager = ConnectionManager(gateway: gateway, direct: direct);
    addTearDown(manager.close);
  });
  test('Gateway default, no Direct request', () async {
    final s = await manager.connect(gatewayToken);
    expect(s.online, true);
    expect(s.state, 'OFF');
    expect(s.brokerReady, true);
    expect(directCalls, isEmpty);
    expect(gateway.calls, ['state:$gatewayToken']);
  });
  test('Gateway stale state becomes unknown', () async {
    gateway.snapshot['device_online'] = false;
    final s = await manager.state(gatewayToken);
    expect(s.online, false);
    expect(s.state, isNull);
  });
  test(
    'Direct connect uses health then authenticated state, no Gateway',
    () async {
      manager.select(ConnectionMode.direct);
      final s = await manager.connect(directToken);
      expect(s.online, true);
      expect(s.brokerReady, isNull);
      expect(directCalls.map((r) => r.url.path), [
        '/api/direct/health',
        '/api/direct/state',
      ]);
      expect(directCalls.first.headers['authorization'], isNull);
      expect(directCalls.last.headers['authorization'], 'Bearer $directToken');
      expect(gateway.calls, isEmpty);
    },
  );
  test('Direct control then sync sends only explicit command', () async {
    manager.select(ConnectionMode.direct);
    expect((await manager.control(directToken, 'ON')).state, 'ON');
    await manager.sync(directToken);
    expect(directCalls.map((r) => r.method), ['POST', 'GET']);
    expect(directCalls.first.body, 'ON');
    expect(gateway.calls, isEmpty);
  });
  test('Gateway control rejects mismatched reply, no fallback', () async {
    await expectLater(
      manager.control(gatewayToken, 'OFF'),
      throwsA(isA<GatewayException>()),
    );
    expect(gateway.calls.length, 1);
    expect(directCalls, isEmpty);
  });
  test('Direct forbidden does not fallback or retry', () async {
    manager.select(ConnectionMode.direct);
    directStatus = 403;
    await expectLater(
      manager.control(directToken, 'ON'),
      throwsA(isA<SoftAPDirectException>()),
    );
    expect(directCalls.length, 1);
    expect(gateway.calls, isEmpty);
  });
  test(
    'mode switch and overlapping request rejected during active request',
    () async {
      gateway.pending = Completer<Map<String, dynamic>>();
      final first = manager.state(gatewayToken);
      expect(() => manager.select(ConnectionMode.direct), throwsStateError);
      await expectLater(manager.control(gatewayToken, 'ON'), throwsStateError);
      gateway.pending!.complete(gateway.snapshot);
      await first;
      manager.select(ConnectionMode.direct);
      expect(manager.mode, ConnectionMode.direct);
      expect(directCalls, isEmpty);
    },
  );
  test(
    'exit only in Direct mode; switching mode alone sends no request',
    () async {
      await expectLater(manager.exitDirect(gatewayToken), throwsStateError);
      manager.select(ConnectionMode.direct);
      expect(directCalls, isEmpty);
      await manager.exitDirect(directToken);
      expect(directCalls.single.body, 'EXIT');
      manager.select(ConnectionMode.gateway);
      await manager.state(gatewayToken);
      expect(gateway.calls.single, 'state:$gatewayToken');
      expect(directCalls.length, 1);
    },
  );
  test('invalid command and closed manager issue no requests', () async {
    await expectLater(
      manager.control(gatewayToken, 'TOGGLE'),
      throwsArgumentError,
    );
    manager.close();
    await expectLater(manager.state(gatewayToken), throwsStateError);
    expect(directCalls, isEmpty);
    expect(gateway.calls, isEmpty);
  });
}
