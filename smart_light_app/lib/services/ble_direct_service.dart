import 'dart:convert';

import 'package:flutter_blue_plus/flutter_blue_plus.dart';

class BleDirectService {
  bool decodeLightState(List<int> bytes) {
    final value = utf8.decode(bytes);

    if (value == 'ON') {
      return true;
    }

    if (value == 'OFF') {
      return false;
    }

    throw const FormatException('Invalid device state');
  }

  static const String deviceName = 'SmartLight-BLE';

  // ESP32 GATT Service UUID
  static final Guid serviceUuid = Guid('e2020001-7a61-4a22-9f4e-85b1a223c001');

  // Control & State Characteristic UUID
  static final Guid characteristicUuid = Guid(
    'e2020002-7a61-4a22-9f4e-85b1a223c001',
  );

  static const Duration scanTimeout = Duration(seconds: 8);

  static const Duration connectionTimeout = Duration(seconds: 20);

  // =========================================
  // Start scanning
  // =========================================

  Future<void> startScan() async {
    if (!await FlutterBluePlus.isSupported) {
      throw StateError('Bluetooth LE is not supported');
    }

    await FlutterBluePlus.startScan(
      withServices: [serviceUuid],
      timeout: scanTimeout,
      androidUsesFineLocation: false,
      androidCheckLocationServices: false,
    );
  }

  // =========================================
  // Stop scanning
  // =========================================

  Future<void> stopScan() async {
    if (FlutterBluePlus.isScanningNow) {
      await FlutterBluePlus.stopScan();
    }
  }

  // =========================================
  // Connect to selected ESP32
  // =========================================

  Future<void> connect(BluetoothDevice device) async {
    await device.connect(
      license: License.nonprofit,
      timeout: connectionTimeout,
      autoConnect: false,
      mtu: null,
    );

    if (!device.isConnected) {
      throw StateError('BLE connection failed');
    }
  }

  // =========================================
  // Discover control characteristic
  // =========================================

  Future<BluetoothCharacteristic> discoverControlCharacteristic(
    BluetoothDevice device,
  ) async {
    final services = await device.discoverServices();

    for (final service in services) {
      if (service.uuid != serviceUuid) {
        continue;
      }

      for (final characteristic in service.characteristics) {
        if (characteristic.uuid != characteristicUuid) {
          continue;
        }

        if (!characteristic.properties.read ||
            !characteristic.properties.write) {
          throw StateError('Unsupported GATT characteristic');
        }

        return characteristic;
      }
    }

    throw StateError('Smart Light GATT characteristic not found');
  }

  // =========================================
  // Android bonding
  // =========================================

  Future<void> ensureBonded(BluetoothDevice device) async {
    final state = await device.bondState.first.timeout(
      const Duration(seconds: 5),
    );

    if (state == BluetoothBondState.bonded) {
      return;
    }

    await device.createBond(timeout: 90);

    final result = await device.bondState.first.timeout(
      const Duration(seconds: 5),
    );

    if (result != BluetoothBondState.bonded) {
      throw StateError('Bluetooth pairing was not completed');
    }
  }

  // =========================================
  // Read authenticated device state
  // =========================================

  Future<bool> readLightState(BluetoothCharacteristic characteristic) async {
    final bytes = await characteristic.read(timeout: 10);

    return decodeLightState(bytes);
  }

  // =========================================
  // Disconnect
  // =========================================

  Future<void> disconnect(BluetoothDevice device) async {
    await device.disconnect(timeout: 10, queue: false);
  }

  Future<void> writeLightState(
    BluetoothCharacteristic characteristic,
    bool on,
  ) async {
    if (!characteristic.properties.write) {
      throw StateError('Write with response is not supported');
    }

    final command = on ? 'ON' : 'OFF';

    await characteristic.write(
      utf8.encode(command),
      withoutResponse: false,
      allowLongWrite: false,
      timeout: 10,
    );
  }

  Future<bool> enableNotifications(
    BluetoothCharacteristic characteristic,
  ) async {
    if (!characteristic.properties.notify) {
      return false;
    }

    return await characteristic.setNotifyValue(true, timeout: 10);
  }
}
