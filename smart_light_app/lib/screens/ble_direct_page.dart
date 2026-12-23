import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter_blue_plus/flutter_blue_plus.dart';

import '../services/ble_direct_service.dart';
import '../voice_control_platform.dart';

class BleDirectPage extends StatefulWidget {
  const BleDirectPage({super.key});

  @override
  State<BleDirectPage> createState() => _BleDirectPageState();
}

class _BleDirectPageState extends State<BleDirectPage> {
  bool _writing = false;
  bool _voiceOpen = false;
  int _voiceSessionEpoch = 0;

  bool _notificationsEnabled = false;

  Timer? _stateTimer;

  StreamSubscription<List<int>>? _valueSubscription;
  final _bleService = BleDirectService();

  StreamSubscription<List<ScanResult>>? _scanSubscription;

  StreamSubscription<BluetoothConnectionState>? _connectionSubscription;

  BluetoothDevice? _device;

  BluetoothCharacteristic? _controlCharacteristic;

  List<ScanResult> _devices = [];

  bool _scanning = false;

  bool _connecting = false;

  bool _reading = false;

  bool _disconnecting = false;

  bool _verified = false;

  bool _disposing = false;

  bool? _lightState;

  String _status = 'Ready to scan';

  bool get _busy =>
      _scanning || _connecting || _reading || _writing || _disconnecting || _voiceOpen;

  bool get _canControl =>
      _connected && !_busy && _lightState != null && !_disposing;

  bool get _connected => _device?.isConnected == true && _verified;

  bool get _androidSupported =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  // =========================================
  // Update status
  // =========================================

  void _setStatus(String value) {
    if (!mounted || _disposing) return;

    setState(() {
      _status = value;
    });

    debugPrint('[BLE_DIRECT] $value');
  }

  // =========================================
  // Scan for ESP32
  // =========================================

  Future<void> _scan() async {
    if (_busy || _device != null || _disposing) {
      return;
    }

    if (!_androidSupported) {
      _setStatus('BLE Direct currently supports Android');

      return;
    }

    if (FlutterBluePlus.isScanningNow) {
      _setStatus('Another Bluetooth scan is active');

      return;
    }

    setState(() {
      _scanning = true;

      _devices = [];

      _status = 'Searching for SmartLight-BLE...';
    });

    Object? scanError;

    try {
      await _scanSubscription?.cancel();

      _scanSubscription = FlutterBluePlus.onScanResults.listen(
        (results) {
          if (!mounted || _disposing || !_scanning) {
            return;
          }

          final unique = <String, ScanResult>{};

          for (final result in results) {
            unique[result.device.remoteId.toString()] = result;
          }

          final sorted = unique.values.toList()
            ..sort((a, b) => b.rssi.compareTo(a.rssi));

          setState(() {
            _devices = sorted;
          });
        },

        onError: (Object error) {
          scanError = error;

          _setStatus('BLE scan failed: $error');
        },
      );

      await _bleService.startScan();

      if (FlutterBluePlus.isScanningNow) {
        await FlutterBluePlus.isScanning
            .where((scanning) => !scanning)
            .first
            .timeout(const Duration(seconds: 12));
      }

      if (scanError == null) {
        _setStatus(
          _devices.isEmpty
              ? 'No Smart Light devices found'
              : '${_devices.length} device(s) found',
        );
      }
    } catch (e) {
      _setStatus('Scan failed: $e');
    } finally {
      try {
        await _bleService.stopScan();
      } catch (e) {
        debugPrint('[BLE_DIRECT] Stop scan: $e');
      }

      await _scanSubscription?.cancel();

      _scanSubscription = null;

      if (mounted && !_disposing) {
        setState(() {
          _scanning = false;
        });
      }
    }
  }

  // =========================================
  // Observe BLE disconnection
  // =========================================

  void _observeConnection(BluetoothDevice device) {
    _connectionSubscription = device.connectionState.listen((state) {
      if (!mounted || _disposing || !identical(_device, device)) {
        return;
      }

      if (state == BluetoothConnectionState.disconnected) {
        _voiceSessionEpoch++;
        unawaited(_stopStateSync());

        setState(() {
          _device = null;

          _controlCharacteristic = null;

          _verified = false;

          _lightState = null;

          _status = 'BLE disconnected';
        });

        debugPrint('[BLE_DIRECT] Connection lost');
      }
    });
  }

  // =========================================
  // Validate current session
  // =========================================

  void _ensureCurrent(BluetoothDevice device) {
    if (!mounted ||
        _disposing ||
        !identical(_device, device) ||
        !device.isConnected) {
      throw StateError('BLE session is no longer active');
    }
  }

  // =========================================
  // Connect and pair
  // =========================================

  Future<void> _connect(ScanResult result) async {
    if (_busy || _device != null || _disposing) {
      return;
    }

    final device = result.device;

    setState(() {
      _connecting = true;

      _device = device;

      _verified = false;

      _lightState = null;

      _controlCharacteristic = null;

      _status = 'Connecting to Smart Light...';
    });

    try {
      await _connectionSubscription?.cancel();

      _connectionSubscription = null;

      await _bleService.stopScan();

      await _bleService.connect(device);

      _ensureCurrent(device);

      _observeConnection(device);

      _setStatus('Discovering GATT services...');

      final characteristic = await _bleService.discoverControlCharacteristic(
        device,
      );

      _ensureCurrent(device);

      _setStatus('Checking Bluetooth pairing...');

      await _bleService.ensureBonded(device);

      _ensureCurrent(device);

      _setStatus('Verifying device access...');

      await _bleService.readLightState(characteristic);
      _ensureCurrent(device);

      _setStatus('Synchronizing device state...');
      final notificationsEnabled = await _subscribeStateUpdates(
        device,
        characteristic,
      );
      _ensureCurrent(device);

      final state = await _bleService.readLightState(characteristic);
      _ensureCurrent(device);

      setState(() {
        _controlCharacteristic = characteristic;
        _lightState = state;
        _verified = true;
        _notificationsEnabled = notificationsEnabled;
        _status = 'BLE CONNECTED - VERIFIED';
      });

      _startStatePolling();

      debugPrint('[BLE_DIRECT] Connection verified');

      debugPrint(
        '[BLE_DIRECT] Light state: '
        '${state ? "ON" : "OFF"}',
      );
    } catch (e) {
      await _closeConnection();

      // Also clean up the selected device if
      // the connection completed late.
      if (device.isConnected) {
        try {
          await _bleService.disconnect(device);
        } catch (_) {
          // Connection cleanup is best effort.
        }
      }

      _setStatus('Connection failed: $e');
    } finally {
      if (mounted && !_disposing) {
        setState(() {
          _connecting = false;
        });
      }
    }
  }

  // =========================================
  // Read current light state
  // =========================================

  Future<void> _openVoiceControl() async {
    if (!_androidSupported || !_canControl || _voiceOpen) return;
    final device = _device;
    final characteristic = _controlCharacteristic;
    final epoch = _voiceSessionEpoch;
    if (device == null || characteristic == null) return;
    String? intent;
    setState(() => _voiceOpen = true);
    try {
      intent = await Navigator.of(context).push<String>(
        MaterialPageRoute<String>(builder: (_) =>
          const VoiceControlPage(returnSelection: true)),
      );
    } finally {
      if (mounted && !_disposing) setState(() => _voiceOpen = false);
    }
    if (intent != 'turn_on' && intent != 'turn_off') return;
    if (!mounted || _disposing) return;
    bool sameSession() => mounted && !_disposing && _canControl &&
        epoch == _voiceSessionEpoch && identical(device, _device) &&
        identical(characteristic, _controlCharacteristic) &&
        ModalRoute.of(context)?.isCurrent == true &&
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
    if (!sameSession()) {
      _setStatus('Voice command cancelled: BLE session changed.');
      return;
    }
    // Refresh the verified state before sending, then reuse write/readback.
    await _readState();
    if (!sameSession()) {
      _setStatus('Voice command cancelled: BLE state unavailable.');
      return;
    }
    debugPrint('[BLE_DIRECT] Accepted voice intent: $intent');
    await _sendCommand(intent == 'turn_on');
  }

  Future<void> _sendCommand(bool on) async {
    final device = _device;

    final characteristic = _controlCharacteristic;

    if (!_canControl || device == null || characteristic == null) {
      return;
    }

    final command = on ? 'ON' : 'OFF';

    setState(() {
      _writing = true;

      _lightState = null;

      _status = 'Sending $command...';
    });

    try {
      await _bleService.writeLightState(characteristic, on);

      _ensureCurrent(device);

      debugPrint('[BLE_DIRECT] Write response: $command');

      _setStatus('Verifying device state...');

      final actualState = await _bleService.readLightState(characteristic);

      _ensureCurrent(device);

      setState(() {
        _lightState = actualState;

        _status = actualState == on
            ? 'Command confirmed: $command'
            : 'Device state changed externally';
      });

      debugPrint(
        '[BLE_DIRECT] Actual state: '
        '${actualState ? "ON" : "OFF"}',
      );
    } catch (e) {
      debugPrint('[BLE_DIRECT] Command failed: $e');

      await _closeConnection();

      _setStatus('Command state unknown. Reconnect to verify.');
    } finally {
      if (mounted && !_disposing) {
        setState(() {
          _writing = false;
        });
      }
    }
  }

  Future<void> _readState({bool periodic = false}) async {
    final device = _device;

    final characteristic = _controlCharacteristic;

    if (_busy || !_connected || device == null || characteristic == null) {
      return;
    }

    setState(() {
      _reading = true;

      if (!periodic) {
        _status = 'Reading device state...';
      }
    });

    try {
      final state = await _bleService.readLightState(characteristic);

      _ensureCurrent(device);

      final changed = _lightState != state;
      setState(() {
        _lightState = state;
        if (!periodic) {
          _status = 'BLE CONNECTED - VERIFIED';
        } else if (changed) {
          _status = 'Device state synchronized';
        }
      });

      if (!periodic || changed) {
        debugPrint('[BLE_DIRECT] State read: ${state ? "ON" : "OFF"}');
      }
    } catch (e) {
      await _closeConnection();

      _setStatus('Read failed: $e');
    } finally {
      if (mounted && !_disposing) {
        setState(() {
          _reading = false;
        });
      }
    }
  }

  // =========================================
  // Close current BLE session
  // =========================================

  Future<void> _closeConnection() async {
    _voiceSessionEpoch++;
    final device = _device;

    _device = null;

    _controlCharacteristic = null;

    _lightState = null;

    _verified = false;

    await _stopStateSync();
    await _connectionSubscription?.cancel();

    _connectionSubscription = null;

    if (device != null) {
      try {
        await _bleService.disconnect(device);
      } catch (e) {
        debugPrint('[BLE_DIRECT] Disconnect: $e');
      }
    }
  }

  // =========================================
  // Manual disconnect
  // =========================================

  Future<void> _disconnect() async {
    if (_busy || _device == null) return;

    setState(() {
      _disconnecting = true;
    });

    try {
      await _closeConnection();

      _setStatus('BLE disconnected');
    } finally {
      if (mounted && !_disposing) {
        setState(() {
          _disconnecting = false;
        });
      }
    }
  }

  // =========================================
  // Connection status card
  // =========================================

  Widget _connectionCard() {
    final color = _connected
        ? Colors.green
        : _busy
        ? Colors.orange
        : Colors.grey;

    return Container(
      width: double.infinity,

      padding: const EdgeInsets.all(16),

      decoration: BoxDecoration(
        color: color.withAlpha(20),

        borderRadius: BorderRadius.circular(16),

        border: Border.all(color: color),
      ),

      child: Column(
        children: [
          Icon(
            _connected ? Icons.bluetooth_connected : Icons.bluetooth,

            size: 36,

            color: color,
          ),

          const SizedBox(height: 12),

          Text(
            _connected
                ? 'BLE CONNECTED'
                : _connecting
                ? 'BLE CONNECTING'
                : 'BLE DISCONNECTED',

            style: TextStyle(color: color, fontWeight: FontWeight.bold),
          ),

          const SizedBox(height: 8),

          Text(_status, textAlign: TextAlign.center),

          if (_busy) ...[
            const SizedBox(height: 16),

            const LinearProgressIndicator(),
          ],
        ],
      ),
    );
  }

  // =========================================
  // Device state card
  // =========================================

  Widget _stateCard() {
    final state = _connected ? _lightState : null;

    final text = state == null
        ? 'UNKNOWN'
        : state
        ? 'ON'
        : 'OFF';

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(24),

        child: Column(
          children: [
            Icon(
              state == true ? Icons.lightbulb : Icons.lightbulb_outline,

              size: 80,

              color: state == true ? Colors.amber : Colors.grey,
            ),

            const SizedBox(height: 12),

            Text(
              'LIGHT $text',

              style: const TextStyle(fontSize: 24, fontWeight: FontWeight.bold),
            ),

            const SizedBox(height: 8),

            const Text('Last verified device state'),

            const SizedBox(height: 16),

            SizedBox(
              width: double.infinity,

              child: OutlinedButton.icon(
                onPressed: _connected && !_busy ? _readState : null,

                icon: const Icon(Icons.refresh),

                label: const Text('READ STATE'),
              ),
            ),
          ],
        ),
      ),
    );
  }

  // =========================================
  // BLE control buttons
  // =========================================

  Widget _controlButtons() {
    return Column(
      children: [
        Row(
          children: [
            Expanded(
              child: ElevatedButton.icon(
                onPressed: _canControl ? () => _sendCommand(true) : null,
                icon: const Icon(Icons.power_settings_new),
                label: const Text('TURN ON'),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: OutlinedButton.icon(
                onPressed: _canControl ? () => _sendCommand(false) : null,
                icon: const Icon(Icons.power_settings_new),
                label: const Text('TURN OFF'),
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),
        SizedBox(
          width: double.infinity,
          child: FilledButton.icon(
            onPressed: _canControl ? _openVoiceControl : null,
            icon: const Icon(Icons.mic),
            label: const Text('VOICE CONTROL · BLE'),
          ),
        ),
        if (_writing) ...[
          const SizedBox(height: 16),
          const LinearProgressIndicator(),
          const SizedBox(height: 8),
          const Text('Waiting for device confirmation...'),
        ],
        const SizedBox(height: 12),
        Text(
          _notificationsEnabled
              ? 'Automatic state updates enabled'
              : 'Periodic state synchronization',
          textAlign: TextAlign.center,
        ),
      ],
    );
  }

  // =========================================
  // Discovered devices
  // =========================================

  Widget _deviceCard(ScanResult result) {
    final advertisedName = result.advertisementData.advName;

    final name = advertisedName.isEmpty
        ? BleDirectService.deviceName
        : advertisedName;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(8),

        child: ListTile(
          leading: const Icon(Icons.bluetooth, color: Colors.blue),

          title: Text(name),

          subtitle: Text(
            '${result.device.remoteId}\n'
            'RSSI: ${result.rssi} dBm',
          ),

          trailing: OutlinedButton(
            onPressed: !_busy && _device == null
                ? () => _connect(result)
                : null,

            child: const Text('CONNECT'),
          ),
        ),
      ),
    );
  }

  // =========================================
  // Cleanup
  // =========================================

  Future<void> _cleanup() async {
    try {
      if (_scanning) {
        await _bleService.stopScan();
      }

      await _scanSubscription?.cancel();

      _scanSubscription = null;

      await _closeConnection();
    } catch (e) {
      debugPrint('[BLE_DIRECT] Cleanup: $e');
    }
  }

  @override
  void dispose() {
    _disposing = true;
    _stateTimer?.cancel();

    unawaited(_cleanup());

    super.dispose();
  }

  // =========================================
  // UI
  // =========================================

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: !_busy,

      child: Scaffold(
        appBar: AppBar(title: const Text('BLE Direct Control')),

        body: SafeArea(
          child: ListView(
            padding: const EdgeInsets.all(20),

            children: [
              _connectionCard(),

              const SizedBox(height: 20),

              const Text(
                'OFFLINE MODE',

                style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
              ),

              const SizedBox(height: 8),

              const Text(
                'Connect directly to your ESP32. '
                'Wi-Fi and Internet are not required.',
              ),

              const SizedBox(height: 20),

              if (_device == null) ...[
                SizedBox(
                  width: double.infinity,

                  child: ElevatedButton.icon(
                    onPressed: !_busy ? _scan : null,

                    icon: const Icon(Icons.bluetooth_searching),

                    label: Text(_scanning ? 'SCANNING...' : 'SCAN DEVICES'),
                  ),
                ),

                const SizedBox(height: 20),

                const Text(
                  'Available Devices',

                  style: TextStyle(fontWeight: FontWeight.bold, fontSize: 18),
                ),

                const SizedBox(height: 12),

                if (_devices.isEmpty) const Text('No devices discovered yet'),

                ..._devices.map(_deviceCard),
              ],

              if (_connected) ...[
                _stateCard(),

                const SizedBox(height: 16),

                _controlButtons(),

                const SizedBox(height: 20),

                OutlinedButton(
                  onPressed: !_busy ? _disconnect : null,
                  child: const Text('DISCONNECT'),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  // =========================================
  // State synchronization lifecycle
  // =========================================

  void _startStatePolling() {
    _stateTimer?.cancel();
    _stateTimer = Timer.periodic(const Duration(seconds: 5), (_) {
      if (!mounted || _disposing || !_connected || _busy) return;
      unawaited(_readState(periodic: true));
    });
    debugPrint('[BLE_SYNC] Periodic state check started');
  }

  Future<void> _stopStateSync() async {
    _stateTimer?.cancel();
    _stateTimer = null;
    _notificationsEnabled = false;
    final subscription = _valueSubscription;
    _valueSubscription = null;
    try {
      await subscription?.cancel();
    } catch (e) {
      debugPrint('[BLE_SYNC] Subscription cleanup: $e');
    }
  }

  Future<bool> _subscribeStateUpdates(
    BluetoothDevice device,
    BluetoothCharacteristic characteristic,
  ) async {
    await _valueSubscription?.cancel();

    _valueSubscription = null;

    if (!characteristic.properties.notify) {
      debugPrint(
        '[BLE_SYNC] Notification not supported. '
        'Using periodic read.',
      );

      return false;
    }

    _valueSubscription = characteristic.onValueReceived.listen(
      (bytes) {
        if (!mounted ||
            _disposing ||
            !identical(_device, device) ||
            !_connected ||
            _writing ||
            _reading ||
            _connecting) {
          return;
        }

        try {
          final state = _bleService.decodeLightState(bytes);

          if (_lightState != state) {
            setState(() {
              _lightState = state;

              _status = 'Device state synchronized';
            });

            debugPrint(
              '[BLE_SYNC] State update: '
              '${state ? "ON" : "OFF"}',
            );
          }
        } catch (e) {
          debugPrint('[BLE_SYNC] Invalid state update: $e');
        }
      },
      onError: (Object error) {
        debugPrint('[BLE_SYNC] Notification error: $error');
      },
    );

    try {
      final enabled = await _bleService.enableNotifications(characteristic);

      _ensureCurrent(device);

      if (!enabled) {
        await _valueSubscription?.cancel();

        _valueSubscription = null;

        return false;
      }

      debugPrint('[BLE_SYNC] Notification enabled');

      return true;
    } catch (e) {
      await _valueSubscription?.cancel();

      _valueSubscription = null;

      debugPrint('[BLE_SYNC] Notification unavailable: $e');

      return false;
    }
  }
}
