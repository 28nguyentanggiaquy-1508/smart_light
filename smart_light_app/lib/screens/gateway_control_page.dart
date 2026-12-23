import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'bien_preview_page.dart';

import '../services/gateway_service.dart';
import '../services/softap_direct_service.dart';
import '../services/connection_manager.dart';

const _accent = Color(0xff10b981);

class _ActivityEntry {
  final DateTime time = DateTime.now();
  final String title;
  final String detail;
  final IconData icon;

  _ActivityEntry(this.title, this.detail, this.icon);
}

class GatewayControlPage extends StatefulWidget {
  final bool dark;
  final VoidCallback toggleTheme;
  const GatewayControlPage({
    super.key,
    required this.dark,
    required this.toggleTheme,
  });

  @override
  State<GatewayControlPage> createState() => _GatewayControlPageState();
}

class _GatewayControlPageState extends State<GatewayControlPage> {
  final _connection = ConnectionManager();
  bool get _direct => _connection.mode == ConnectionMode.direct;
  String get _transport => _direct ? 'Direct' : 'Gateway';
  final _tokenInput = TextEditingController();
  String? _token;
  Timer? _timer;
  bool _busy = false;
  bool _broker = false;
  bool _online = false;
  String? _state;
  String? _notice;
  bool _noticeError = false;
  int _page = 0;
  bool _obscureToken = true;
  String? _target;
  bool _polling = false;
  final _logs = <_ActivityEntry>[];

  // Called only within setState; no credentials or raw API responses are logged.
  void _record(String title, String detail, IconData icon) {
    _logs.insert(0, _ActivityEntry(title, detail, icon));
    if (_logs.length > 100) _logs.removeLast();
  }

  void _applySnapshot(ConnectionSnapshot data) {
    _broker = data.brokerReady == true;
    _online = data.online;
    _state = data.online ? data.state : null;
  }

  void _clearSession() {
    _timer?.cancel();
    _timer = null;
    _token = null;
    _tokenInput.clear();
    _broker = false;
    _online = false;
    _state = null;
    _logs.clear();
    _obscureToken = true;
  }

  void _handleError(Object error, {bool action = false}) {
    final wasOnline = _online;
    final wasBroker = _broker;
    _online = false;
    _state = null;
    _noticeError = true;
    _broker =
        false; // Unknown after a failed request, not proof broker is down.
    if (error is GatewayException) {
      if (error.statusCode == 401) _clearSession();
      _notice = action
          ? '${error.message} No automatic command retry.'
          : error.message;
    } else if (error is SoftAPDirectException) {
      if (error.statusCode == 403) _clearSession();
      _notice = action
          ? '${error.message} No automatic command retry.'
          : error.message;
    } else {
      _notice = action
          ? 'Connection or response error. State unknown. No automatic command retry.'
          : 'Connection or response error. State unknown.';
    }
    if (_token != null && (action || wasOnline || wasBroker || !_polling)) {
      _record('Request not confirmed', _notice!, Icons.info_outline);
    }
  }

  Future<void> _connect() async {
    final token = _tokenInput.text.trim();
    if (_busy || token.isEmpty) return;
    setState(() {
      _busy = true;
      _notice = null;
      _noticeError = false;
    });
    try {
      final snapshot = await _connection.connect(token);
      if (!mounted) return;
      setState(() {
        _token = token;
        _tokenInput.clear();
        _applySnapshot(snapshot);
        _page = 0;
        _obscureToken = true;
        _record(
          '$_transport connected',
          _online
              ? 'ESP32-C3 reports $_state'
              : 'Waiting for a fresh device state',
          Icons.link,
        );
      });
      _timer?.cancel();
      _timer = Timer.periodic(
        const Duration(seconds: 3),
        (_) => unawaited(_poll()),
      );
    } catch (error) {
      if (mounted) setState(() => _handleError(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _poll() async {
    final token = _token;
    if (_busy || token == null || !mounted) return;
    setState(() {
      _busy = true;
      _polling = true;
    });
    try {
      final data = await _connection.state(token);
      if (mounted)
        setState(() {
          final oldOnline = _online;
          final oldState = _state;
          final oldBroker = _broker;
          _applySnapshot(data);
          if (_online && !oldOnline) {
            _notice = 'Connection restored. Fresh state: $_state';
            _noticeError = false;
          } else if (!_noticeError &&
              (oldOnline != _online ||
                  oldBroker != _broker ||
                  oldState != _state)) {
            _notice = null;
          }
          if (oldOnline != _online || oldBroker != _broker) {
            _record(
              _online ? 'Device online' : 'Connection status changed',
              _online
                  ? 'Fresh state: $_state'
                  : (_direct
                        ? 'Direct API unavailable / unknown'
                        : 'Device or broker unavailable / unknown'),
              _online ? Icons.wifi : Icons.wifi_off,
            );
          } else if (_online && oldState != _state) {
            _record(
              'State updated: $_state',
              'Reported by ESP32-C3',
              Icons.sync,
            );
          }
        });
    } catch (error) {
      if (mounted) setState(() => _handleError(error));
    } finally {
      if (mounted)
        setState(() {
          _busy = false;
          _polling = false;
        });
    }
  }

  Future<void> _action(String? target) async {
    final token = _token;
    if (_busy || token == null || (target != null && !_online)) return;
    setState(() {
      _busy = true;
      _notice = null;
      _noticeError = false;
      _target = target;
    });
    try {
      final data = target == null
          ? await _connection.sync(token)
          : await _connection.control(token, target);
      if (!mounted) return;
      setState(() {
        _applySnapshot(data);
        _notice = target == null
            ? 'Device state synchronized.'
            : 'Device confirmed: $target';
        _record(
          target == null ? 'State synchronized' : 'Device confirmed: $target',
          data.detail,
          target == null ? Icons.sync : Icons.lightbulb_outline,
        );
      });
    } catch (error) {
      if (mounted) setState(() => _handleError(error, action: target != null));
    } finally {
      if (mounted)
        setState(() {
          _busy = false;
          _target = null;
        });
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    _connection.close();
    _tokenInput.dispose();
    super.dispose();
  }

  Color get _panel => widget.dark ? const Color(0xff172336) : Colors.white;

  Widget _surface(
    Widget child, {
    EdgeInsets padding = const EdgeInsets.all(20),
  }) => Container(
    width: double.infinity,
    padding: padding,
    decoration: BoxDecoration(
      color: _panel,
      borderRadius: BorderRadius.circular(24),
    ),
    child: child,
  );

  void _disconnect() {
    if (_busy) return;
    setState(() {
      _clearSession();
      _notice = null;
      _noticeError = false;
      _page = 2;
    });
  }

  void _selectMode(ConnectionMode mode) {
    if (_busy || _connection.mode == mode) return;
    // No implicit exit, fallback, or replay. Old token and state are discarded.
    setState(() {
      _clearSession();
      _connection.select(mode);
      _page = 2;
      _noticeError = false;
      _notice = _direct
          ? 'Join SmartLight-Direct, then enter Direct Token.'
          : 'Reconnect to normal Wi-Fi and enter Gateway Token.';
    });
  }

  Future<void> _exitDirect() async {
    final token = _token;
    if (!_direct || _busy || token == null) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Exit SoftAP Direct?'),
        content: const Text(
          'ESP32 will turn off the LED and restart into normal MQTT + BLE mode.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('CANCEL'),
          ),
          TextButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('EXIT DIRECT'),
          ),
        ],
      ),
    );
    if (!mounted || confirmed != true || _busy || !_direct || _token != token)
      return;
    setState(() {
      _busy = true;
      _notice = null;
      _noticeError = false;
    });
    try {
      await _connection.exitDirect(token);
      if (!mounted) return;
      setState(() {
        _clearSession();
        _connection.select(ConnectionMode.gateway);
        _page = 2;
        _notice =
            'Exit acknowledged. Rejoin normal Wi-Fi, then reconnect Gateway.';
      });
    } catch (error) {
      if (mounted) setState(() => _handleError(error, action: true));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _connectionModeCard() => _surface(
    Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text(
          'Connection mode',
          style: TextStyle(fontWeight: FontWeight.bold),
        ),
        const SizedBox(height: 8),
        Text(_direct ? 'SOFTAP / DIRECT' : 'WEB / GATEWAY'),
        const SizedBox(height: 8),
        Text(
          _direct
              ? 'HTTPS trực tiếp ESP32-C3. Không cần router, Gateway hoặc MQTT.'
              : 'Điều khiển qua FastAPI và MQTT (Online hoặc LAN tùy địa chỉ Web).',
        ),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: () => setState(() => _page = 2),
          icon: const Icon(Icons.settings_outlined),
          label: const Text('CONNECTION SETTINGS'),
        ),
      ],
    ),
  );

  Widget _connectionIndicator() {
    final signedIn = _token != null;
    final color = _online ? _accent : Colors.grey;
    final label = !signedIn
        ? '$_transport chưa kết nối'
        : !_direct && !_broker
        ? 'MQTT unavailable / unknown'
        : _online
        ? 'ESP32-C3 · ONLINE'
        : 'ESP32-C3 · OFFLINE / UNKNOWN';
    return _surface(
      Row(
        children: [
          Icon(_online ? Icons.wifi : Icons.wifi_off, color: color),
          const SizedBox(width: 12),
          Expanded(
            child: Text(
              label,
              style: const TextStyle(fontWeight: FontWeight.w600),
            ),
          ),
        ],
      ),
      padding: const EdgeInsets.all(14),
    );
  }

  Widget _loginCard() => _surface(
    Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          'Connect to $_transport',
          style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold),
        ),
        const SizedBox(height: 8),
        Text(
          _direct
              ? 'Kết nối SmartLight-Direct và nhập Direct Token riêng.'
              : 'Nhập Gateway Token của phiên máy chủ hiện tại.',
        ),
        const SizedBox(height: 14),
        TextField(
          controller: _tokenInput,
          enabled: !_busy,
          obscureText: _obscureToken,
          enableSuggestions: false,
          autocorrect: false,
          decoration: InputDecoration(
            labelText: '$_transport token',
            border: const OutlineInputBorder(),
            prefixIcon: const Icon(Icons.lock_outline),
            suffixIcon: IconButton(
              tooltip: _obscureToken ? 'Hiện token' : 'Ẩn token',
              onPressed: () => setState(() => _obscureToken = !_obscureToken),
              icon: Icon(
                _obscureToken
                    ? Icons.visibility_outlined
                    : Icons.visibility_off_outlined,
              ),
            ),
          ),
          onSubmitted: (_) => unawaited(_connect()),
        ),
        const SizedBox(height: 14),
        FilledButton.icon(
          onPressed: _busy ? null : _connect,
          icon: const Icon(Icons.link),
          label: Text(_direct ? 'CONNECT DIRECT' : 'CONNECT GATEWAY'),
        ),
        const SizedBox(height: 8),
        const Text(
          'Token chỉ giữ trong bộ nhớ của phiên Web.',
          style: TextStyle(fontSize: 12),
        ),
      ],
    ),
  );

  Widget _info(IconData icon, String label, String value) => _surface(
    Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, color: _accent),
        const SizedBox(height: 10),
        Text(label, style: const TextStyle(fontSize: 12)),
        const SizedBox(height: 4),
        Text(value, style: const TextStyle(fontWeight: FontWeight.w700)),
      ],
    ),
    padding: const EdgeInsets.all(16),
  );

  List<Widget> _home() {
    final signedIn = _token != null;
    final known = signedIn && _online && _state != null;
    final lit = known && _state == 'ON';
    final canControl = known && !_busy;
    final label = known ? (lit ? 'ON' : 'OFF') : 'UNKNOWN';
    return [
      _connectionModeCard(),
      const SizedBox(height: 12),
      _connectionIndicator(),
      const SizedBox(height: 16),
      if (!signedIn) ...[_loginCard(), const SizedBox(height: 16)],
      _surface(
        Column(
          children: [
            Row(
              children: [
                const Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'Living Room',
                        style: TextStyle(
                          fontSize: 20,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      Text('Smart LED · GPIO4'),
                    ],
                  ),
                ),
                Chip(label: Text(label)),
              ],
            ),
            const SizedBox(height: 24),
            AnimatedContainer(
              duration: const Duration(milliseconds: 300),
              width: 184,
              height: 184,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: lit
                    ? const Color(0xffffc83d).withValues(alpha: 0.12)
                    : Colors.grey.withValues(alpha: 0.08),
                boxShadow: lit
                    ? [
                        BoxShadow(
                          color: const Color(0xffffc83d)
                              .withValues(alpha: 0.22),
                          blurRadius: 50,
                          spreadRadius: 12,
                        ),
                      ]
                    : [],
              ),
              child: Icon(
                lit ? Icons.lightbulb : Icons.lightbulb_outline,
                size: 104,
                color: lit ? const Color(0xffffd54f) : Colors.blueGrey,
              ),
            ),
            const SizedBox(height: 24),
            Text(
              known ? 'Light is $label' : 'Light state unknown',
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 6),
            Text(
              _target != null
                  ? 'Đang chờ xác nhận $_target…'
                  : 'Trạng thái đầu ra do firmware báo cáo',
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 22),
            // Wrap into a vertical layout on narrow screens or large text sizes.
            LayoutBuilder(
              builder: (context, constraints) {
                final onButton = FilledButton.icon(
                  style: FilledButton.styleFrom(
                    backgroundColor: _accent,
                    foregroundColor: Colors.white,
                    padding: const EdgeInsets.symmetric(
                      vertical: 16,
                      horizontal: 8,
                    ),
                  ),
                  onPressed: canControl ? () => _action('ON') : null,
                  icon: const Icon(Icons.power_settings_new),
                  label: const Text('TURN ON'),
                );
                final offButton = OutlinedButton.icon(
                  style: OutlinedButton.styleFrom(
                    padding: const EdgeInsets.symmetric(
                      vertical: 16,
                      horizontal: 8,
                    ),
                  ),
                  onPressed: canControl ? () => _action('OFF') : null,
                  icon: const Icon(Icons.power_off_outlined),
                  label: const Text('TURN OFF'),
                );
                if (constraints.maxWidth < 340 ||
                    MediaQuery.textScalerOf(context).scale(14) > 19) {
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [onButton, const SizedBox(height: 10), offButton],
                  );
                }
                return Row(
                  children: [
                    Expanded(child: onButton),
                    const SizedBox(width: 12),
                    Expanded(child: offButton),
                  ],
                );
              },
            ),
            const SizedBox(height: 12),
            SizedBox(
              width: double.infinity,
              child: OutlinedButton.icon(
                onPressed: signedIn && !_busy ? () => _action(null) : null,
                icon: const Icon(Icons.sync),
                label: const Text('SYNC STATE'),
              ),
            ),
          ],
        ),
      ),
      const SizedBox(height: 12),
      _surface(
        const Row(
          children: [
            Icon(Icons.mic),
            SizedBox(width: 12),
            Expanded(
              child: Text(
                'Voice control · Chưa hỗ trợ trên Web. Giữ nguyên trên Android.',
              ),
            ),
          ],
        ),
        padding: const EdgeInsets.all(14),
      ),
      const SizedBox(height: 22),
      const Text(
        'Device information',
        style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
      ),
      const SizedBox(height: 12),
      Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(child: _info(Icons.memory, 'Device', 'ESP32-C3')),
          const SizedBox(width: 12),
          Expanded(
            child: _info(
              Icons.dns_outlined,
              'Broker',
              _direct
                  ? 'Not required'
                  : _broker
                  ? 'Connected'
                  : 'Unknown',
            ),
          ),
        ],
      ),
      const SizedBox(height: 12),
      Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(
            child: _info(
              Icons.hub_outlined,
              'Protocol',
              _direct ? 'HTTPS Direct' : 'HTTP / MQTT',
            ),
          ),
          const SizedBox(width: 12),
          Expanded(child: _info(Icons.electrical_services, 'Output', label)),
        ],
      ),
      const SizedBox(height: 12),
      const Text(
        'Chỉ dùng với LED điện áp thấp. Trạng thái được báo cáo không phải phép đo bóng đèn thực tế.',
        style: TextStyle(fontSize: 12),
      ),
    ];
  }

  List<Widget> _activity() => [
    Row(
      children: [
        const Expanded(
          child: Text(
            'Activity history',
            style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
          ),
        ),
        IconButton(
          tooltip: 'Xóa nhật ký phiên',
          onPressed: _logs.isEmpty ? null : () => setState(_logs.clear),
          icon: const Icon(Icons.delete_outline),
        ),
      ],
    ),
    const SizedBox(height: 8),
    const Text('Nhật ký của phiên Web hiện tại (tối đa 100 mục).'),
    const SizedBox(height: 12),
    if (_logs.isEmpty)
      _surface(
        const Text(
          'Chưa có hoạt động. Hãy kết nối thiết bị hoặc thử SYNC STATE ở Home.',
        ),
      ),
    for (final e in _logs)
      Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: _surface(
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(e.icon, color: _accent),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      e.title,
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                    Text(e.detail, style: const TextStyle(fontSize: 12)),
                    Text(
                      '${e.time.hour.toString().padLeft(2, '0')}:${e.time.minute.toString().padLeft(2, '0')}:${e.time.second.toString().padLeft(2, '0')}',
                      style: const TextStyle(fontSize: 11),
                    ),
                  ],
                ),
              ),
            ],
          ),
          padding: const EdgeInsets.all(14),
        ),
      ),
  ];

  List<Widget> _settings() => [
    _surface(
      Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text(
            'Connection mode',
            style: TextStyle(fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 12),
          FilledButton.icon(
            onPressed: _busy || !_direct
                ? null
                : () => _selectMode(ConnectionMode.gateway),
            icon: const Icon(Icons.dns_outlined),
            label: const Text('ONLINE / LOCAL LAN'),
          ),
          const SizedBox(height: 8),
          OutlinedButton.icon(
            onPressed: _busy || _direct
                ? null
                : () => _selectMode(ConnectionMode.direct),
            icon: const Icon(Icons.wifi),
            label: const Text('SOFTAP DIRECT'),
          ),
          const SizedBox(height: 8),
          Text(_direct ? 'Selected: SOFTAP DIRECT' : 'Selected: WEB / GATEWAY'),
          const SizedBox(height: 8),
          Text(
            _direct
                ? 'Giữ BOOT 8 giây rồi thả. Kết nối Wi-Fi SmartLight-Direct. Giữ ứng dụng Web đang mở trong lúc đổi mạng.'
                : 'Web sử dụng API cùng địa chỉ ứng dụng. Không cần nhập IP hoặc mật khẩu MQTT.',
          ),
          const Text(
            'Chuyển chế độ chỉ đổi kết nối trong Flutter, không tự khởi động lại ESP32.',
          ),
        ],
      ),
    ),
    const SizedBox(height: 16),
    Text(
      '$_transport Settings',
      style: const TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
    ),
    const SizedBox(height: 12),
    _connectionIndicator(),
    const SizedBox(height: 12),
    if (_token == null)
      _loginCard()
    else
      _surface(
        Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                const Icon(Icons.lock_outline, color: _accent),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    '$_transport session',
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 10),
            Text(
              _direct
                  ? (_online ? 'DIRECT ONLINE' : 'DIRECT UNAVAILABLE / UNKNOWN')
                  : (_broker ? 'MQTT CONNECTED' : 'MQTT UNAVAILABLE / UNKNOWN'),
            ),
            const SizedBox(height: 8),
            Text(
              _direct
                  ? 'Device: ${SoftAPDirectService.baseUrl}'
                  : 'Gateway: ${Uri.base.origin}',
            ),
            const SizedBox(height: 8),
            const Text('Token chỉ giữ trong bộ nhớ phiên Web.'),
            const SizedBox(height: 12),
            FilledButton.icon(
              onPressed: _busy ? null : () => _action(null),
              icon: const Icon(Icons.sync),
              label: const Text('SYNC STATE'),
            ),
            const SizedBox(height: 8),
            OutlinedButton.icon(
              onPressed: _busy ? null : _disconnect,
              icon: const Icon(Icons.logout),
              label: const Text('DISCONNECT SESSION'),
            ),
            if (_direct) ...[
              const SizedBox(height: 8),
              OutlinedButton.icon(
                onPressed: _busy ? null : _exitDirect,
                icon: const Icon(Icons.power_settings_new),
                label: const Text('EXIT DIRECT TO MQTT / BLE'),
              ),
            ],
          ],
        ),
      ),
    const SizedBox(height: 16),
    _surface(
      const Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Icon(Icons.wifi, color: _accent),
              SizedBox(width: 10),
              Expanded(
                child: Text(
                  'Network Setup · SoftAP',
                  style: TextStyle(fontWeight: FontWeight.bold, fontSize: 18),
                ),
              ),
            ],
          ),
          SizedBox(height: 12),
          Text('1. Khi ESP32-C3 đang chạy, giữ BOOT khoảng 3 giây rồi thả.'),
          SizedBox(height: 8),
          Text(
            '2. Kết nối iPhone với Wi-Fi SmartLight-Setup bằng mật khẩu setup riêng.',
          ),
          SizedBox(height: 8),
          Text(
            '3. Mở Safari và nhập http://192.168.4.1 để cấu hình Wi-Fi và MQTT.',
          ),
          SizedBox(height: 8),
          Text(
            '4. Sau khi lưu, kết nối lại Wi-Fi bình thường và trở về ứng dụng Web.',
          ),
          SizedBox(height: 12),
          Text(
            'Trang cấu hình chỉ chạy trong mạng riêng của ESP32. Không mở qua Ngrok.',
            style: TextStyle(fontSize: 12),
          ),
        ],
      ),
    ),
    const SizedBox(height: 16),
    _surface(
      const Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Web compatibility',
            style: TextStyle(fontWeight: FontWeight.bold),
          ),
          SizedBox(height: 8),
          Text(
            'BLE Direct và Voice AI vẫn thuộc ứng dụng Android. Web chưa có Voice AI. Gateway cần kết nối tới máy chủ; Ngrok cần Internet. Direct cần Wi-Fi ESP32 và ứng dụng Web đã tải. Khởi động Web offline sẽ được triển khai riêng.',
          ),
        ],
      ),
    ),
  ];

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(
        backgroundColor: Colors.transparent,
        title: const Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'EXERCISE 2.02',
              style: TextStyle(fontSize: 10, letterSpacing: 1.5),
            ),
            Text('Smart Light', style: TextStyle(fontWeight: FontWeight.w800)),
          ],
        ),
        actions: [
          IconButton(
            tooltip: 'Biển AI',
            icon: const Icon(Icons.auto_awesome),
            onPressed: () => Navigator.of(context).push<void>(
              MaterialPageRoute<void>(builder: (_) => const BienPreviewPage()),
            ),
          ),
          IconButton(
            onPressed: widget.toggleTheme,
            icon: Icon(
              widget.dark
                  ? Icons.light_mode_outlined
                  : Icons.dark_mode_outlined,
            ),
            tooltip: 'Đổi giao diện',
          ),
          const SizedBox(width: 8),
        ],
      ),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 720),
            child: ListView(
              key: ValueKey(_page),
              padding: const EdgeInsets.fromLTRB(20, 10, 20, 24),
              children: [
                if (_busy && !_polling)
                  const Padding(
                    padding: EdgeInsets.only(bottom: 12),
                    child: LinearProgressIndicator(),
                  ),
                if (_notice != null)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: _surface(
                      Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Icon(
                            _noticeError
                                ? Icons.info_outline
                                : Icons.check_circle,
                            color: _noticeError ? scheme.error : _accent,
                          ),
                          const SizedBox(width: 10),
                          Expanded(child: Text(_notice!)),
                        ],
                      ),
                      padding: const EdgeInsets.all(14),
                    ),
                  ),
                if (_page == 0) ..._home(),
                if (_page == 1) ..._activity(),
                if (_page == 2) ..._settings(),
              ],
            ),
          ),
        ),
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _page,
        onDestinationSelected: (index) => setState(() => _page = index),
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.home_outlined),
            selectedIcon: Icon(Icons.home),
            label: 'Home',
          ),
          NavigationDestination(icon: Icon(Icons.history), label: 'Activity'),
          NavigationDestination(
            icon: Icon(Icons.settings_outlined),
            selectedIcon: Icon(Icons.settings),
            label: 'Settings',
          ),
        ],
      ),
    );
  }
}
