import 'package:flutter/services.dart';

class WifiNetworkSnapshot {
  final String networkId;
  final List<String> addresses;

  const WifiNetworkSnapshot({required this.networkId, required this.addresses});

  String get signature => '$networkId|${addresses.join(',')}';

  factory WifiNetworkSnapshot.fromMap(Map<dynamic, dynamic> map) {
    final addresses = List<String>.from(map['addresses'] as List)..sort();

    return WifiNetworkSnapshot(
      networkId: map['networkId'] as String,
      addresses: addresses,
    );
  }
}

class NetworkMonitorService {
  static const _channel = MethodChannel('exercise202/broker_discovery');

  Future<WifiNetworkSnapshot?> getSnapshot() async {
    final response = await _channel
        .invokeMapMethod<dynamic, dynamic>('getWifiSnapshot')
        .timeout(const Duration(seconds: 3));

    if (response == null) {
      return null;
    }

    return WifiNetworkSnapshot.fromMap(response);
  }
}
