import 'package:flutter/services.dart';

class ProvisioningDevice {
  final String name;
  final String address;
  final int rssi;
  final String serviceUuid;

  const ProvisioningDevice({
    required this.name,
    required this.address,
    required this.rssi,
    required this.serviceUuid,
  });

  factory ProvisioningDevice.fromMap(Map<dynamic, dynamic> map) {
    return ProvisioningDevice(
      name: map['name'] as String? ?? '',
      address: map['address'] as String? ?? '',
      rssi: map['rssi'] as int? ?? 0,
      serviceUuid: map['serviceUuid'] as String? ?? '',
    );
  }
}

class ProvisioningService {
  Future<void> provisionDevice({
    required ProvisioningDevice device,
    required String pop,
    required String ssid,
    required String wifiPassword,
    required String brokerHost,
    required int brokerPort,
  }) async {
    final result = await _channel.invokeMapMethod<String, dynamic>(
      'provisionDevice',
      {
        'address': device.address,
        'serviceUuid': device.serviceUuid,
        'pop': pop,
        'ssid': ssid,
        'wifiPassword': wifiPassword,
        'brokerHost': brokerHost,
        'brokerPort': brokerPort,
      },
    );

    if (result?['mqttConfigSaved'] != true ||
        result?['wifiProvisioned'] != true) {
      throw PlatformException(
        code: 'PROVISIONING_INCOMPLETE',
        message: 'Network configuration incomplete',
      );
    }
  }

  static const MethodChannel _channel = MethodChannel(
    'exercise202/provisioning',
  );

  Future<String> ping() async {
    final result = await _channel.invokeMethod<String>('ping');

    return result ?? 'No response';
  }

  Future<List<ProvisioningDevice>> scanDevices() async {
    final result = await _channel.invokeListMethod<dynamic>('scanDevices');

    return (result ?? [])
        .map(
          (item) => ProvisioningDevice.fromMap(item as Map<dynamic, dynamic>),
        )
        .toList();
  }
}
