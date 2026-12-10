import 'dart:io';

import 'package:flutter/services.dart';

class DiscoveredBroker {
  final String name;
  final String host;
  final int port;
  final String brokerId;

  const DiscoveredBroker({
    required this.name,
    required this.host,
    required this.port,
    required this.brokerId,
  });

  String get uri => 'mqtt://$host:$port';

  factory DiscoveredBroker.fromMap(Map<dynamic, dynamic> map) {
    return DiscoveredBroker(
      name: map['name'] as String,
      host: map['host'] as String,
      port: map['port'] as int,
      brokerId: map['brokerId'] as String,
    );
  }
}

class BrokerDiscoveryService {
  static const MethodChannel _channel = MethodChannel(
    'exercise202/broker_discovery',
  );

  Future<bool> _tcpProbe(DiscoveredBroker broker) async {
    Socket? socket;

    try {
      socket = await Socket.connect(
        broker.host,
        broker.port,
        timeout: const Duration(milliseconds: 1500),
      );

      return true;
    } catch (_) {
      return false;
    } finally {
      socket?.destroy();
    }
  }

  Future<List<DiscoveredBroker>> discoverBrokers() async {
    if (!Platform.isAndroid) {
      throw UnsupportedError('Broker discovery currently supports Android');
    }

    final response = await _channel
        .invokeListMethod<dynamic>('discoverBrokers')
        .timeout(const Duration(seconds: 15));

    final candidates = (response ?? [])
        .map((item) => DiscoveredBroker.fromMap(item as Map<dynamic, dynamic>))
        .where(
          (broker) =>
              broker.brokerId == 'exercise202-main' &&
              broker.port > 0 &&
              broker.port <= 65535,
        );

    final unique = <String, DiscoveredBroker>{};

    for (final broker in candidates) {
      unique[broker.uri] = broker;
    }

    final reachable = <DiscoveredBroker>[];

    for (final broker in unique.values) {
      if (await _tcpProbe(broker)) {
        reachable.add(broker);
      }
    }

    return reachable;
  }
}
