import 'gateway_service.dart';
import 'softap_direct_service.dart';

enum ConnectionMode { gateway, direct }

class ConnectionSnapshot {
  final bool? brokerReady;
  final bool online;
  final String? state;
  final String detail;
  const ConnectionSnapshot({
    required this.brokerReady,
    required this.online,
    required this.state,
    required this.detail,
  });
}

/// Routes exactly one request at a time. Tokens are passed by the caller,
/// never stored here. Mode changes are rejected while a request is active.
class ConnectionManager {
  ConnectionManager({GatewayService? gateway, SoftAPDirectService? direct})
    : _gateway = gateway ?? GatewayService(),
      _direct = direct ?? SoftAPDirectService();
  final GatewayService _gateway;
  final SoftAPDirectService _direct;
  ConnectionMode _mode = ConnectionMode.gateway;
  ConnectionMode get mode => _mode;
  bool _busy = false;
  bool _closed = false;

  void select(ConnectionMode mode) {
    if (_closed || _busy) throw StateError('Connection manager unavailable.');
    _mode = mode;
  }

  Future<T> _run<T>(Future<T> Function(ConnectionMode) operation) async {
    if (_closed || _busy) throw StateError('Connection manager unavailable.');
    _busy = true;
    try {
      return await operation(_mode);
    } finally {
      _busy = false;
    }
  }

  String? _validState(Map<String, dynamic> data) {
    final value = data['state'];
    return value == 'ON' || value == 'OFF' ? value as String : null;
  }

  ConnectionSnapshot _gatewayState(Map<String, dynamic> data) {
    final broker =
        data['broker_connected'] == true && data['subscriptions_ready'] == true;
    final state = _validState(data);
    final online = broker && data['device_online'] == true && state != null;
    return ConnectionSnapshot(
      brokerReady: broker,
      online: online,
      state: online ? state : null,
      detail: online
          ? 'Fresh MQTT state'
          : 'Device or broker unavailable / unknown',
    );
  }

  ConnectionSnapshot _gatewaySync(Map<String, dynamic> data, {String? target}) {
    final state = _validState(data);
    if (data['device_online'] != true ||
        data['state_source'] != 'sync_response' ||
        data['request_id'] is! String ||
        state == null ||
        (target != null &&
            (state != target ||
                ![
                  'state_confirmed',
                  'already_in_state',
                ].contains(data['result'])))) {
      throw const GatewayException('Device state not confirmed.');
    }
    return ConnectionSnapshot(
      brokerReady: true,
      online: true,
      state: state,
      detail: target == null
          ? 'Fresh controller state: $state'
          : data['result'] == 'already_in_state'
          ? 'Already in requested state; no command sent'
          : 'State confirmed via Gateway',
    );
  }

  ConnectionSnapshot _directState(DirectSnapshot data) => ConnectionSnapshot(
    brokerReady: null,
    online: true,
    state: data.state,
    detail: 'HTTPS Direct · revision ${data.revision}',
  );

  Future<ConnectionSnapshot> connect(String token) => _run((mode) async {
    if (mode == ConnectionMode.direct) {
      await _direct.health();
      return _directState(await _direct.state(token));
    }
    return _gatewayState(await _gateway.state(token));
  });

  Future<ConnectionSnapshot> state(String token) => _run((mode) async {
    return mode == ConnectionMode.direct
        ? _directState(await _direct.state(token))
        : _gatewayState(await _gateway.state(token));
  });

  Future<ConnectionSnapshot> sync(String token) => _run((mode) async {
    return mode == ConnectionMode.direct
        ? _directState(await _direct.sync(token))
        : _gatewaySync(await _gateway.sync(token));
  });

  Future<ConnectionSnapshot> control(String token, String target) => _run((
    mode,
  ) async {
    if (target != 'ON' && target != 'OFF')
      throw ArgumentError('Expected ON or OFF.');
    return mode == ConnectionMode.direct
        ? _directState(await _direct.control(token, target))
        : _gatewaySync(await _gateway.control(token, target), target: target);
  });

  Future<void> exitDirect(String token) => _run<void>((mode) async {
    if (mode != ConnectionMode.direct) throw StateError('Not in Direct mode.');
    await _direct.exit(token);
  });

  void close() {
    if (_closed) return;
    _closed = true;
    _gateway.close();
    _direct.close();
  }
}
