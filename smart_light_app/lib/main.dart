import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';

import 'voice_control_platform.dart';

import 'package:mqtt_client/mqtt_client.dart';
import 'package:mqtt_client/mqtt_server_client.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'screens/network_setup_page.dart';
import 'screens/gateway_control_page.dart';
import 'screens/ble_direct_page.dart';
import 'widgets/broker_discovery_button.dart';
import 'services/network_monitor_service.dart';
import 'services/broker_discovery_service.dart';

void main() => runApp(const SmartLightApp());

const controlTopic = 'exercise202/relay/control';
const statusTopic = 'exercise202/relay/status';
const deviceTopic = 'exercise202/device/status';
const accent = Color(0xff10b981);

class SmartLightApp extends StatefulWidget {
  const SmartLightApp({super.key});
  @override
  State<SmartLightApp> createState() => _SmartLightAppState();
}

class _SmartLightAppState extends State<SmartLightApp> {
  bool dark = true;
  @override
  Widget build(BuildContext context) => MaterialApp(
    debugShowCheckedModeBanner: false,
    title: 'Smart Light',
    theme: ThemeData(
      useMaterial3: true,
      colorScheme: ColorScheme.fromSeed(seedColor: accent),
      scaffoldBackgroundColor: const Color(0xfff3f6fa),
    ),
    darkTheme: ThemeData(
      useMaterial3: true,
      colorScheme: ColorScheme.fromSeed(
        seedColor: accent,
        brightness: Brightness.dark,
      ),
      scaffoldBackgroundColor: const Color(0xff0b1220),
    ),
    themeMode: dark ? ThemeMode.dark : ThemeMode.light,

    home: kIsWeb
        ? GatewayControlPage(
            dark: dark,
            toggleTheme: () => setState(() => dark = !dark),
          )
        : ControlPage(
            dark: dark,
            toggleTheme: () => setState(() => dark = !dark),
          ),
  );
}

class LogEntry {
  final DateTime time;
  final String title, detail;
  final IconData icon;
  LogEntry(this.title, this.detail, this.icon) : time = DateTime.now();
}

class ControlPage extends StatefulWidget {
  final bool dark;
  final VoidCallback toggleTheme;
  const ControlPage({super.key, required this.dark, required this.toggleTheme});
  @override
  State<ControlPage> createState() => _ControlPageState();
}

class _ControlPageState extends State<ControlPage> {
  final _networkMonitor = NetworkMonitorService();

  final _brokerDiscovery = BrokerDiscoveryService();

  Timer? _networkTimer;

  WifiNetworkSnapshot? _wifiSnapshot;

  bool _networkKnown = false;

  bool _networkPollBusy = false;

  bool _networkScanBusy = false;

  bool _networkRecoveryWanted = false;

  int _networkGeneration = 0;

  DateTime? _lastNetworkScan;

  String networkStatus = 'Checking Wi-Fi...';

  List<DiscoveredBroker> networkBrokerCandidates = [];

  bool get wifiReady => !_offlineMode && _networkKnown && _wifiSnapshot != null;

  final host = TextEditingController();
  final prefs = SharedPreferencesAsync();
  bool loadingSettings = true;
  final port = TextEditingController(text: '1884');
  final username = TextEditingController(text: 'labuser');
  final password = TextEditingController();
  final logs = <LogEntry>[];
  MqttServerClient? client;
  StreamSubscription? subscription;
  Timer? timeout;
  bool demo = true, connected = false, connecting = false, obscure = true;
  bool reconnecting = false, manualDisconnect = false, disposing = false;
  DateTime? disconnectedAt;
  int reconnectCount = 0;
  bool get mqttBusy => connecting || reconnecting;
  bool get mqttReady =>
      wifiReady &&
      !disposing &&
      !manualDisconnect &&
      connected &&
      !connecting &&
      !reconnecting &&
      client?.connectionStatus?.state == MqttConnectionState.connected;
  bool? output = false;
  bool? online = true;
  String? pending;
  String? error;
  int page = 0;
  int generation = 0;
  // Phase 14A: explicit transport policy; no automatic pairing or replay.
  bool _offlineMode = false;
  bool _blePageOpen = false;
  bool _voiceOpen = false;
  int _voiceDeviceEpoch = 0;
  bool get _voiceSupported =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  @override
  void initState() {
    super.initState();
    unawaited(loadMqttSettings());
    startNetworkMonitor();
  }

  void startNetworkMonitor() {
    _networkTimer?.cancel();
    _networkTimer = null;

    // Web does not use the Android Wi-Fi MethodChannel.
    if (kIsWeb) {
      networkStatus = 'Web mode: MQTT Gateway not configured';
      debugPrint('[NETWORK_MONITOR] Disabled on Web');
      return;
    }

    unawaited(checkNetwork());

    _networkTimer = Timer.periodic(const Duration(seconds: 2), (_) {
      unawaited(checkNetwork());
    });

    debugPrint('[NETWORK_MONITOR] Started');
  }

  Future<void> checkNetwork() async {
    if (kIsWeb || !mounted || disposing || _offlineMode || _networkPollBusy) {
      return;
    }

    _networkPollBusy = true;
    final pollGeneration = _networkGeneration;

    try {
      WifiNetworkSnapshot? next;

      try {
        next = await _networkMonitor.getSnapshot();
      } catch (e) {
        debugPrint('[NETWORK_MONITOR] Snapshot unavailable: $e');

        // Fail closed when network state is unknown.
        next = null;
      }

      if (!mounted ||
          disposing ||
          _offlineMode ||
          pollGeneration != _networkGeneration)
        return;

      final previousSignature = _wifiSnapshot?.signature;
      final nextSignature = next?.signature;
      final firstSnapshot = !_networkKnown;
      final changed = !firstSnapshot && previousSignature != nextSignature;

      if (firstSnapshot || changed) {
        final hadSession =
            connected || connecting || reconnecting || _networkRecoveryWanted;

        _networkGeneration++;

        setState(() {
          _networkKnown = true;
          _wifiSnapshot = next;
          networkBrokerCandidates = [];
          networkStatus = next == null
              ? 'Wi-Fi unavailable'
              : 'Wi-Fi ready: ${next.addresses.join(", ")}';
        });

        _lastNetworkScan = null;

        debugPrint(
          '[NETWORK_MONITOR] Wi-Fi: $previousSignature '
          '-> $nextSignature',
        );

        if (changed) {
          debugPrint('[NETWORK_MONITOR] Network changed');

          if (hadSession) {
            // Stop the previous MQTT session before
            // using another network.
            disconnectMqtt(forNetworkChange: true);

            _networkRecoveryWanted = true;

            password.clear();

            setState(() {
              networkStatus = next == null
                  ? 'Wi-Fi lost. Waiting for network...'
                  : 'Network changed. Finding MQTT Broker...';
            });
          }
        }
      }

      if (!wifiReady) {
        return;
      }

      final longReconnect =
          reconnecting &&
          !manualDisconnect &&
          disconnectedAt != null &&
          DateTime.now().difference(disconnectedAt!).inSeconds >= 30;

      if (!_offlineMode && (_networkRecoveryWanted || longReconnect)) {
        unawaited(rediscoverNetworkBroker());
      }
    } finally {
      _networkPollBusy = false;
    }
  }

  Future<void> rediscoverNetworkBroker() async {
    if (!mounted || disposing || !wifiReady || _networkScanBusy) {
      return;
    }

    if (!_networkRecoveryWanted && (!reconnecting || manualDisconnect)) {
      return;
    }

    final now = DateTime.now();

    if (_lastNetworkScan != null &&
        now.difference(_lastNetworkScan!).inSeconds < 30) {
      return;
    }

    _lastNetworkScan = now;

    final generation = _networkGeneration;
    final signature = _wifiSnapshot?.signature;

    setState(() {
      _networkScanBusy = true;
      networkStatus = 'Searching for MQTT Broker...';
      networkBrokerCandidates = [];
    });

    debugPrint('[NETWORK_MONITOR] Automatic broker rediscovery');

    try {
      final brokers = await _brokerDiscovery.discoverBrokers();

      if (!mounted || disposing || generation != _networkGeneration) {
        return;
      }

      // Validate that the network has not changed
      // during the asynchronous discovery.
      final current = await _networkMonitor.getSnapshot();

      if (!mounted ||
          disposing ||
          generation != _networkGeneration ||
          current?.signature != signature) {
        return;
      }

      if (!_networkRecoveryWanted && (!reconnecting || manualDisconnect)) {
        return;
      }

      final candidates = brokers.where((broker) {
        if (_networkRecoveryWanted) {
          return true;
        }

        return broker.host != host.text.trim() ||
            broker.port.toString() != port.text.trim();
      }).toList();

      setState(() {
        networkBrokerCandidates = candidates;

        if (candidates.isNotEmpty) {
          networkStatus = 'MQTT Broker found. Confirm address.';
        } else if (brokers.isNotEmpty) {
          networkStatus = 'Existing broker found. Waiting for reconnect.';
        } else {
          networkStatus = 'No reachable broker found. Retrying...';
        }
      });

      for (final broker in candidates) {
        debugPrint(
          '[NETWORK_MONITOR] Broker candidate: '
          '${broker.uri}',
        );
      }
    } catch (e) {
      if (!mounted || disposing || generation != _networkGeneration) {
        return;
      }

      setState(() {
        networkStatus = 'Broker discovery unavailable. Retrying...';
      });

      debugPrint('[NETWORK_MONITOR] Discovery error: $e');
    } finally {
      _networkScanBusy = false;

      if (mounted && !disposing) {
        setState(() {});
      }
    }
  }

  Future<void> loadMqttSettings() async {
    try {
      final savedHost = await prefs.getString('mqtt_host') ?? '';

      final savedPort = await prefs.getInt('mqtt_port') ?? 1884;

      if (!mounted) return;

      setState(() {
        host.text = savedHost;
        port.text = savedPort.toString();
      });
    } catch (_) {
      if (!mounted) return;

      setState(() {
        error = 'Không đọc được cấu hình MQTT đã lưu.';
      });
    } finally {
      if (mounted) {
        setState(() => loadingSettings = false);
      }
    }
  }

  Future<void> saveMqttSettings(String broker, int brokerPort) async {
    final mqtt = client;
    final token = generation;

    try {
      await prefs.setString('mqtt_host', broker);
      await prefs.setInt('mqtt_port', brokerPort);
    } catch (_) {
      if (!mounted ||
          disposing ||
          manualDisconnect ||
          token != generation ||
          !identical(client, mqtt)) {
        return;
      }

      setState(() {
        addLog(
          'Settings warning',
          'Không lưu được cấu hình MQTT.',
          Icons.warning_amber_outlined,
        );
      });
    }
  }

  void addLog(String title, String detail, IconData icon) {
    logs.insert(0, LogEntry(title, detail, icon));
    if (logs.length > 100) logs.removeLast();
  }

  void closeConnection() {
    generation++;
    timeout?.cancel();
    subscription?.cancel();
    subscription = null;
    final old = client;
    client = null;
    if (old != null) {
      old.autoReconnect = false;
      old.onAutoReconnect = null;
      old.onAutoReconnected = null;
      old.onDisconnected = null;
      old.disconnect();
    }
    connected = false;
    connecting = false;
    reconnecting = false;
    disconnectedAt = null;
    pending = null;
    online = null;
    output = null;
  }

  void disconnectMqtt({bool forNetworkChange = false}) {
    _networkGeneration++;

    if (!forNetworkChange) {
      _networkRecoveryWanted = false;
      networkBrokerCandidates = [];
      _lastNetworkScan = null;
    }
    manualDisconnect = true;
    generation++;
    timeout?.cancel();

    final mqtt = client;

    // Ignore callbacks from the old client.
    client = null;

    if (mqtt != null) {
      mqtt.autoReconnect = false;

      mqtt.onAutoReconnect = null;
      mqtt.onAutoReconnected = null;
      mqtt.onDisconnected = null;

      mqtt.disconnect();
    }

    // Cancel the existing updates subscription here.
    subscription?.cancel();
    subscription = null;

    disconnectedAt = null;

    if (!mounted || disposing) {
      return;
    }

    setState(() {
      connected = false;
      connecting = false;
      reconnecting = false;
      pending = null;
      online = null;
      output = null;
      addLog(
        'Disconnected',
        forNetworkChange ? 'Mạng Wi-Fi thay đổi' : 'Người dùng ngắt kết nối',
        Icons.cloud_off,
      );
    });

    debugPrint(
      forNetworkChange
          ? '[MQTT_SUPERVISOR] Network change disconnect'
          : '[MQTT_SUPERVISOR] Manual disconnect',
    );

    debugPrint('[MQTT_SUPERVISOR] Automatic reconnect stopped');
  }

  void enableDemo() {
    if (_blePageOpen || _voiceOpen || disposing) return;
    _networkRecoveryWanted = false;
    _networkGeneration++;
    networkBrokerCandidates = [];
    setState(() {
      closeConnection();
      demo = true;
      output = false;
      online = true;
      error = null;
      logs.clear();
      addLog('Demo mode', 'Không gửi bản tin ra mạng', Icons.science_outlined);
    });
  }

  Future<void> connect() async {
    if (_offlineMode ||
        _blePageOpen ||
        _voiceOpen ||
        disposing ||
        connecting ||
        reconnecting ||
        connected) {
      return;
    }
    if (loadingSettings) return;

    if (!wifiReady) {
      setState(() {
        networkStatus = 'Connect to Wi-Fi first';
      });
      return;
    }

    _networkGeneration++;
    _networkRecoveryWanted = false;
    networkBrokerCandidates = [];

    manualDisconnect = false;

    disconnectedAt = null;
    final broker = host.text.trim();
    final p = int.tryParse(port.text.trim());
    if (broker.isEmpty ||
        broker.contains('://') ||
        p == null ||
        p < 1 ||
        p > 65535 ||
        username.text.trim().isEmpty ||
        password.text.isEmpty) {
      setState(
        () => error =
            'Nhập host (không có mqtt://), port và tài khoản MQTT hợp lệ.',
      );
      return;
    }
    FocusScope.of(context).unfocus();
    setState(() {
      closeConnection();
      demo = false;
      connecting = true;
      error = null;
      logs.clear();
    });
    final token = generation;
    final id = 'smartlight-${DateTime.now().microsecondsSinceEpoch}';
    final c = MqttServerClient(broker, id);
    client = c;
    c.port = p;
    c.keepAlivePeriod = 15;
    c.autoReconnect = false;
    c.logging(on: false);
    c.setProtocolV311();
    c.connectionMessage = MqttConnectMessage()
        .withClientIdentifier(id)
        .startClean();
    configureMqttReconnection(c);

    bool isCurrentMqtt() =>
        mounted &&
        !disposing &&
        !manualDisconnect &&
        token == generation &&
        identical(client, c);

    c.onDisconnected = () {
      if (!isCurrentMqtt()) {
        return;
      }

      setState(() {
        timeout?.cancel();
        connected = false;
        connecting = false;
        reconnecting = false;

        disconnectedAt = null;
        online = null;
        output = null;
        pending = null;
        _voiceDeviceEpoch++;
        _networkRecoveryWanted = true;
        _lastNetworkScan = null;
        networkStatus = 'Mất Broker. Đang tìm lại địa chỉ.';
        error = 'Mất kết nối Broker. Có thể chuyển sang BLE.';
        addLog('Disconnected', 'MQTT broker', Icons.cloud_off_outlined);
      });
    };

    try {
      final attempt = c.connect(username.text.trim(), password.text);
      // If the socket finishes after cancellation/timeout, close only this client.
      unawaited(
        attempt.then<void>((_) {
          if (!isCurrentMqtt()) {
            c.autoReconnect = false;
            c.disconnect();
          }
        }, onError: (Object _, StackTrace __) {}),
      );
      await attempt.timeout(const Duration(seconds: 15));
      if (!isCurrentMqtt()) {
        c.disconnect();
        return;
      }
      if (c.connectionStatus?.state != MqttConnectionState.connected) {
        throw StateError('MQTT connection rejected');
      }
      subscription = c.updates!.listen((messages) {
        if (!isCurrentMqtt()) return;
        for (final message in messages) {
          final packet = message.payload;
          if (packet is! MqttPublishMessage) continue;
          final value = MqttPublishPayload.bytesToStringAsString(
            packet.payload.message,
          ).trim().toUpperCase();
          setState(() {
            if (message.topic == deviceTopic &&
                (value == 'ONLINE' || value == 'OFFLINE')) {
              online = value == 'ONLINE';
              if (online == false) {
                _voiceDeviceEpoch++;
                output = null;
                pending = null;
                timeout?.cancel();
              }
            } else if (message.topic == statusTopic &&
                (value == 'ON' || value == 'OFF')) {
              if (online != false) output = value == 'ON';
              if (pending == value &&
                  online == true &&
                  packet.header?.retain != true) {
                pending = null;
                timeout?.cancel();
                error = null;
              }
            }
            addLog('RX · $value', message.topic, Icons.call_received);
          });
        }
      });
      c.onSubscribeFail = (topic) {
        if (!isCurrentMqtt()) return;
        setState(() => error = 'Không đăng ký được topic: $topic');
      };
      // Attach the update listener before subscribing to retained status.
      c.subscribe(deviceTopic, MqttQos.atLeastOnce);
      c.subscribe(statusTopic, MqttQos.atLeastOnce);
      unawaited(saveMqttSettings(broker, p));
      setState(() {
        connected = true;
        connecting = false;
        error = null;
        page = 0;
        addLog(
          'Connected',
          '$broker:$p · MQTT 3.1.1',
          Icons.cloud_done_outlined,
        );
      });
    } catch (_) {
      if (!isCurrentMqtt()) return;
      setState(() {
        closeConnection();
        _networkRecoveryWanted = true;
        _lastNetworkScan = null;
        networkStatus =
            'Kết nối thất bại. Đang tìm Broker trong mạng hiện tại.';
        error =
            'Kiểm tra IP, port, tài khoản và Firewall. Có thể chuyển sang BLE.';
        addLog('Connection failed', '$broker:$p', Icons.error_outline);
      });
    }
  }

  bool get canControl =>
      demo ||
      (mqttReady && online == true && output != null && pending == null);

  // Use the existing controller, not a second MQTT client.
  Future<void> _openVoiceControl() async {
    if (!_voiceSupported || _voiceOpen || !canControl || disposing) return;
    final wasDemo = demo;
    final session = client;
    final sessionGeneration = generation;
    final networkGeneration = _networkGeneration;
    final deviceEpoch = _voiceDeviceEpoch;
    final signature = _wifiSnapshot?.signature;
    final recoveryCount = reconnectCount;
    setState(() => _voiceOpen = true);
    bool sameSession() =>
        mounted &&
        !disposing &&
        canControl &&
        demo == wasDemo &&
        generation == sessionGeneration &&
        identical(client, session) &&
        _networkGeneration == networkGeneration &&
        _voiceDeviceEpoch == deviceEpoch &&
        reconnectCount == recoveryCount &&
        ModalRoute.of(context)?.isCurrent == true &&
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
    try {
      final intent = await Navigator.of(context).push<String>(
        MaterialPageRoute<String>(
          builder: (_) =>
              VoiceControlPage(returnSelection: true, autoEnglishDemo: wasDemo),
        ),
      );
      if (intent != 'turn_on' && intent != 'turn_off') return;
      if (!mounted || disposing) return;
      // Recheck the actual Wi-Fi snapshot just before handing off the command.
      bool networkValid = wasDemo;
      if (!wasDemo && sameSession()) {
        try {
          final current = await _networkMonitor.getSnapshot().timeout(
            const Duration(seconds: 3),
          );
          networkValid = current != null && current.signature == signature;
        } catch (_) {
          networkValid = false;
        }
      }
      if (!mounted || disposing) return;
      if (!networkValid || !sameSession()) {
        setState(
          () =>
              error = 'Lệnh Voice đã hủy: kết nối hoặc trạng thái đã thay đổi.',
        );
        return;
      }
      setState(
        () => addLog(
          'VOICE · ${intent == "turn_on" ? "ON" : "OFF"}',
          wasDemo ? 'Demo · Voice' : 'MQTT · Voice',
          Icons.mic,
        ),
      );
      send(intent == 'turn_on');
    } finally {
      if (mounted && !disposing) setState(() => _voiceOpen = false);
    }
  }

  void send(bool on) {
    if (!canControl) return;
    final value = on ? 'ON' : 'OFF';
    if (demo) {
      setState(() {
        output = on;
        addLog('DEMO · RX $value', statusTopic, Icons.call_received);
        addLog('DEMO · TX $value', controlTopic, Icons.call_made);
      });
      return;
    }
    if (!mqttReady) {
      debugPrint('[MQTT_SUPERVISOR] Command blocked: MQTT unavailable');
      return;
    }
    final c = client;
    if (c == null ||
        c.connectionStatus?.state != MqttConnectionState.connected) {
      return;
    }
    final builder = MqttClientPayloadBuilder()..addString(value);
    setState(() {
      pending = value;
      error = null;
    });
    try {
      final mid = c.publishMessage(
        controlTopic,
        MqttQos.atLeastOnce,
        builder.payload!,
        retain: false,
      );
      if (mid < 0) throw StateError('Publish failed');
      setState(() => addLog('TX · $value', controlTopic, Icons.call_made));
      timeout?.cancel();
      timeout = Timer(const Duration(seconds: 5), () {
        if (!mounted || pending == null) return;
        setState(() {
          pending = null;
          output = null;
          error = 'Chưa nhận phản hồi trong 5 giây. Trạng thái đầu ra chưa xác định.';
          addLog('Response timeout', statusTopic, Icons.timer_off_outlined);
        });
      });
    } catch (_) {
      setState(() {
        pending = null;
        error = 'Không gửi được lệnh.';
      });
    }
  }

  @override
  void dispose() {
    disposing = true;
    _networkTimer?.cancel();
    _networkTimer = null;
    _networkRecoveryWanted = false;
    _networkGeneration++;

    manualDisconnect = true;

    final mqtt = client;

    client = null;

    if (mqtt != null) {
      mqtt.autoReconnect = false;

      mqtt.onAutoReconnect = null;
      mqtt.onAutoReconnected = null;
      mqtt.onDisconnected = null;

      mqtt.disconnect();
    }
    closeConnection();
    host.dispose();
    port.dispose();
    username.dispose();
    password.dispose();
    super.dispose();
  }

  Color get panel => widget.dark ? const Color(0xff172336) : Colors.white;
  Widget surface(
    Widget child, {
    EdgeInsets padding = const EdgeInsets.all(20),
  }) => Container(
    padding: padding,
    decoration: BoxDecoration(
      color: panel,
      borderRadius: BorderRadius.circular(24),
    ),
    child: child,
  );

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
              padding: const EdgeInsets.fromLTRB(20, 10, 20, 24),
              children: [
                if (error != null)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: surface(
                      Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Icon(Icons.info_outline, color: scheme.error),
                          const SizedBox(width: 10),
                          Expanded(child: Text(error!)),
                        ],
                      ),
                    ),
                  ),
                if (page == 0) ...dashboard(),
                if (page == 1) ...activity(),
                if (page == 2) ...settings(),
              ],
            ),
          ),
        ),
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: page,
        onDestinationSelected: (i) => setState(() => page = i),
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

  Widget mqttConnectionIndicator() {
    final String message;
    final Color color;
    final IconData icon;

    if (reconnecting) {
      message = 'MQTT RECONNECTING';
      color = Colors.orange;
      icon = Icons.sync;
    } else if (connecting) {
      message = 'MQTT CONNECTING';
      color = Colors.blue;
      icon = Icons.hourglass_top;
    } else if (connected) {
      message = 'MQTT CONNECTED';
      color = Colors.green;
      icon = Icons.check_circle;
    } else {
      message = 'MQTT DISCONNECTED';
      color = Colors.grey;
      icon = Icons.wifi_off;
    }

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: color.withAlpha(25),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: color),
      ),
      child: Column(
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(icon, color: color, size: 20),
              const SizedBox(width: 8),
              Text(
                message,
                style: TextStyle(color: color, fontWeight: FontWeight.bold),
              ),
            ],
          ),
          if (reconnecting) ...[
            const SizedBox(height: 12),
            const LinearProgressIndicator(),
            const SizedBox(height: 8),
            const Text(
              'Waiting for MQTT Broker...',
              textAlign: TextAlign.center,
            ),
          ],
          if (reconnectCount > 0) ...[
            const SizedBox(height: 8),
            Text('Recovered connections: $reconnectCount'),
          ],
        ],
      ),
    );
  }

  List<Widget> dashboard() {
    final known = output != null && (demo || (connected && online == true));
    final lit = known && output == true;
    final available = demo || (connected && online == true);
    final label = demo
        ? 'Demo · Không kết nối thiết bị'
        : _offlineMode
        ? 'Offline · Mở Bluetooth để điều khiển'
        : !connected
        ? 'Broker disconnected'
        : online == true
        ? 'ESP32-C3 · ONLINE'
        : online == false
        ? 'ESP32-C3 · OFFLINE'
        : 'Chờ trạng thái ESP32-C3';
    return [
      _connectionModeCard(),
      const SizedBox(height: 12),
      surface(
        Row(
          children: [
            Icon(
              available ? Icons.wifi : Icons.wifi_off,
              color: available ? accent : Colors.grey,
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Text(
                label,
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
            ),
            if (demo) const Chip(label: Text('DEMO')),
          ],
        ),
        padding: const EdgeInsets.all(14),
      ),
      const SizedBox(height: 16),
      surface(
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
                          fontWeight: FontWeight.bold,
                          fontSize: 20,
                        ),
                      ),
                      Text('Smart LED · GPIO4'),
                    ],
                  ),
                ),
                Chip(label: Text(known ? (lit ? 'ON' : 'OFF') : 'UNKNOWN')),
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
              known
                  ? (lit ? 'Light is ON' : 'Light is OFF')
                  : 'Light state unknown',
              style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 6),
            Text(
              pending != null
                  ? 'Đang chờ phản hồi $pending…'
                  : demo
                  ? 'Chế độ mô phỏng'
                  : 'Trạng thái đầu ra do firmware báo cáo',
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 22),
            Row(
              children: [
                Expanded(
                  child: FilledButton.icon(
                    style: FilledButton.styleFrom(
                      backgroundColor: accent,
                      foregroundColor: Colors.white,
                      padding: const EdgeInsets.symmetric(vertical: 16),
                    ),
                    onPressed: canControl ? () => send(true) : null,
                    icon: const Icon(Icons.power_settings_new),
                    label: const Text('TURN ON'),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: OutlinedButton.icon(
                    style: OutlinedButton.styleFrom(
                      padding: const EdgeInsets.symmetric(vertical: 16),
                    ),
                    onPressed: canControl ? () => send(false) : null,
                    icon: const Icon(Icons.power_off_outlined),
                    label: const Text('TURN OFF'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
      const SizedBox(height: 12),
      if (_voiceSupported)
        FilledButton.icon(
          onPressed: canControl && !_voiceOpen ? _openVoiceControl : null,
          icon: const Icon(Icons.mic),
          label: Text(demo ? 'VOICE CONTROL · DEMO' : 'VOICE CONTROL · MQTT'),
        ),
      const SizedBox(height: 22),
      const Text(
        'Device information',
        style: TextStyle(fontWeight: FontWeight.bold, fontSize: 18),
      ),
      const SizedBox(height: 12),
      Row(
        children: [
          Expanded(child: info(Icons.memory, 'Device', 'ESP32-C3')),
          const SizedBox(width: 12),
          Expanded(
            child: info(
              Icons.dns_outlined,
              'Broker',
              demo
                  ? 'Demo'
                  : connected
                  ? 'Connected'
                  : 'Disconnected',
            ),
          ),
        ],
      ),
      const SizedBox(height: 12),
      Row(
        children: [
          Expanded(child: info(Icons.hub_outlined, 'Protocol', 'MQTT 3.1.1')),
          const SizedBox(width: 12),
          Expanded(
            child: info(
              Icons.electrical_services,
              'Output',
              known ? (lit ? 'HIGH' : 'LOW') : 'Unknown',
            ),
          ),
        ],
      ),
      const SizedBox(height: 12),
      const Text(
        'Chỉ dùng với LED điện áp thấp. Không kết nối tải điện lưới. Trạng thái MQTT không phải phép đo bóng đèn thực tế.',
        style: TextStyle(fontSize: 12),
      ),
    ];
  }

  Widget info(IconData icon, String label, String value) => surface(
    Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, color: accent),
        const SizedBox(height: 10),
        Text(label, style: const TextStyle(fontSize: 12)),
        const SizedBox(height: 4),
        Text(
          value,
          style: const TextStyle(fontWeight: FontWeight.w700),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
      ],
    ),
    padding: const EdgeInsets.all(16),
  );

  List<Widget> activity() => [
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
          onPressed: () => setState(logs.clear),
          icon: const Icon(Icons.delete_outline),
        ),
      ],
    ),
    const SizedBox(height: 12),
    if (logs.isEmpty)
      surface(const Text('Chưa có hoạt động. Hãy thử ON/OFF ở Home.')),
    for (final e in logs)
      Padding(
        padding: const EdgeInsets.only(bottom: 8),
        child: surface(
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(e.icon, color: accent),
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

  void configureMqttReconnection(MqttServerClient mqtt) {
    mqtt.keepAlivePeriod = 15;

    mqtt.disconnectOnNoResponsePeriod = 10;

    mqtt.autoReconnect = true;

    mqtt.resubscribeOnAutoReconnect = true;

    // Connection was interrupted.
    mqtt.onAutoReconnect = () {
      if (!mounted ||
          disposing ||
          manualDisconnect ||
          !identical(client, mqtt)) {
        return;
      }

      disconnectedAt ??= DateTime.now();

      setState(() {
        connected = false;
        connecting = false;
        reconnecting = true;
        _voiceDeviceEpoch++;
        timeout?.cancel();
        pending = null;
        online = null;
        output = null;
      });

      debugPrint('[MQTT_SUPERVISOR] State: RECONNECTING');

      debugPrint('[MQTT_SUPERVISOR] Waiting for broker');
    };

    // Connection has been restored.
    mqtt.onAutoReconnected = () {
      if (!mounted ||
          disposing ||
          manualDisconnect ||
          !identical(client, mqtt)) {
        return;
      }

      final elapsed = disconnectedAt == null
          ? 0
          : DateTime.now().difference(disconnectedAt!).inSeconds;

      _networkGeneration++;
      _networkRecoveryWanted = false;

      setState(() {
        connected = true;
        connecting = false;
        reconnecting = false;

        reconnectCount++;

        disconnectedAt = null;
        networkBrokerCandidates = [];
        networkStatus = 'MQTT connection restored';
      });

      debugPrint('[MQTT_SUPERVISOR] State: ONLINE');

      debugPrint(
        '[MQTT_SUPERVISOR] Connection recovered '
        'after $elapsed seconds',
      );

      debugPrint(
        '[MQTT_SUPERVISOR] Recovery count: '
        '$reconnectCount',
      );
    };
  }

  void _setOfflineMode(bool enabled) {
    if (!mounted ||
        disposing ||
        _blePageOpen ||
        _voiceOpen ||
        _offlineMode == enabled)
      return;
    disconnectMqtt();
    _networkTimer?.cancel();
    _networkTimer = null;
    password.clear();
    setState(() {
      _offlineMode = enabled;
      _networkKnown = false;
      _wifiSnapshot = null;
      _networkGeneration++;
      _networkRecoveryWanted = !enabled;
      _lastNetworkScan = null;
      networkBrokerCandidates = [];
      demo = false;
      online = null;
      output = null;
      error = null;
      page = enabled ? 0 : 2;
      networkStatus = enabled
          ? 'Offline mode: MQTT and broker discovery paused'
          : 'Checking Wi-Fi...';
    });
    if (!enabled) startNetworkMonitor();
  }

  Future<void> _openOfflineBle() async {
    if (!mounted || disposing || _blePageOpen || _voiceOpen || !_voiceSupported)
      return;
    if (!_offlineMode) _setOfflineMode(true);
    if (!_offlineMode) return;
    setState(() => _blePageOpen = true);
    try {
      await Navigator.of(context).push<void>(
        MaterialPageRoute<void>(builder: (_) => const BleDirectPage()),
      );
    } finally {
      if (mounted && !disposing) {
        setState(() => _blePageOpen = false);
      }
    }
  }

  Widget _connectionModeCard() => surface(
    Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text(
          'Connection mode',
          style: TextStyle(fontWeight: FontWeight.bold),
        ),
        const SizedBox(height: 8),
        Text(_offlineMode ? 'OFFLINE / BLUETOOTH' : 'WI-FI / MQTT'),
        const SizedBox(height: 8),
        Text(
          _offlineMode
              ? 'MQTT và tìm Broker đã tạm dừng trong app. Mở Bluetooth để điều khiển.'
              : 'Kết nối MQTT qua mạng nội bộ. Chuyển BLE nếu mạng không khả dụng.',
        ),
        const SizedBox(height: 12),
        FilledButton.icon(
          onPressed: _voiceSupported && !_blePageOpen && !_voiceOpen
              ? _openOfflineBle
              : null,
          icon: const Icon(Icons.bluetooth),
          label: const Text('OFFLINE / BLUETOOTH'),
        ),
        if (_offlineMode)
          OutlinedButton.icon(
            onPressed: _blePageOpen || _voiceOpen
                ? null
                : () => _setOfflineMode(false),
            icon: const Icon(Icons.wifi),
            label: const Text('RETURN TO WI-FI / MQTT'),
          ),
        if (_offlineMode && !demo)
          OutlinedButton(
            onPressed: enableDemo,
            child: const Text('USE DEMO MODE'),
          ),
      ],
    ),
  );

  Widget networkStatusCard() {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: wifiReady ? Colors.green : Colors.orange),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Icon(
                wifiReady ? Icons.wifi : Icons.wifi_off,
                color: wifiReady ? Colors.green : Colors.orange,
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  wifiReady ? 'WI-FI AVAILABLE' : 'WI-FI UNAVAILABLE',
                  style: const TextStyle(fontWeight: FontWeight.bold),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Text(networkStatus),
          if (_networkScanBusy) ...[
            const SizedBox(height: 12),
            const LinearProgressIndicator(),
          ],
          if (networkBrokerCandidates.isNotEmpty) ...[
            const SizedBox(height: 12),
            const Text(
              'Available MQTT Brokers',
              style: TextStyle(fontWeight: FontWeight.bold),
            ),
            ...networkBrokerCandidates.map(
              (broker) => ListTile(
                leading: const Icon(Icons.dns),
                title: Text(broker.name),
                subtitle: Text(broker.uri),
                trailing: const Icon(Icons.chevron_right),
                onTap: wifiReady ? () => selectRecoveredBroker(broker) : null,
              ),
            ),
          ],
        ],
      ),
    );
  }

  Future<void> selectRecoveredBroker(DiscoveredBroker broker) async {
    final generation = _networkGeneration;

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Confirm MQTT Broker'),
        content: Text(
          'Use ${broker.uri}?\n\n'
          'Confirm this is your trusted lab broker. '
          'Server identity has not been verified.',
        ),
        actions: [
          TextButton(
            onPressed: () {
              Navigator.of(dialogContext).pop(false);
            },
            child: const Text('CANCEL'),
          ),
          TextButton(
            onPressed: () {
              Navigator.of(dialogContext).pop(true);
            },
            child: const Text('USE BROKER'),
          ),
        ],
      ),
    );

    if (confirmed != true ||
        !mounted ||
        disposing ||
        generation != _networkGeneration ||
        !wifiReady) {
      return;
    }

    disconnectMqtt();

    setState(() {
      host.text = broker.host;
      port.text = broker.port.toString();
      password.clear();
      networkBrokerCandidates = [];
      _networkRecoveryWanted = false;
      networkStatus = 'Broker selected. Enter password and connect.';
    });
  }

  List<Widget> settings() => [
    _connectionModeCard(),
    const SizedBox(height: 16),
    if (!_offlineMode) ...[
      const Text(
        'MQTT Settings',
        style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
      ),

      const SizedBox(height: 12),
      mqttConnectionIndicator(),
      const SizedBox(height: 16),

      networkStatusCard(),
      const SizedBox(height: 16),

      BrokerDiscoveryButton(
        enabled:
            wifiReady &&
            !_networkScanBusy &&
            !connected &&
            !mqttBusy &&
            !loadingSettings,

        onSelected: (broker) {
          setState(() {
            final changed =
                host.text.trim() != broker.host ||
                port.text.trim() != broker.port.toString();

            host.text = broker.host;

            port.text = broker.port.toString();

            if (changed) {
              password.clear();
            }
          });
        },
      ),

      const SizedBox(height: 16),

      const SizedBox(height: 12),
      surface(
        Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            TextField(
              controller: host,
              enabled: !connected && !mqttBusy && !loadingSettings,
              decoration: const InputDecoration(
                labelText: 'Broker host',
                hintText: 'Nhập IP hoặc hostname của MQTT Broker',
                prefixIcon: Icon(Icons.dns_outlined),
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 14),
            TextField(
              controller: port,
              enabled: !connected && !mqttBusy && !loadingSettings,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(
                labelText: 'Port',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 14),
            TextField(
              controller: username,
              enabled: !connected && !mqttBusy && !loadingSettings,
              decoration: const InputDecoration(
                labelText: 'Username',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 14),
            TextField(
              controller: password,
              enabled: !connected && !mqttBusy && !loadingSettings,
              obscureText: obscure,
              autocorrect: false,
              enableSuggestions: false,
              decoration: InputDecoration(
                labelText: 'Password',
                border: const OutlineInputBorder(),
                suffixIcon: IconButton(
                  onPressed: () => setState(() => obscure = !obscure),
                  icon: Icon(
                    obscure
                        ? Icons.visibility_outlined
                        : Icons.visibility_off_outlined,
                  ),
                ),
              ),
            ),
            const SizedBox(height: 18),
            const Text('MQTT 3.1.1 · QoS 1 · Retain OFF cho lệnh'),
            const SizedBox(height: 10),
            if (connecting) const LinearProgressIndicator(),
            if (connecting) const SizedBox(height: 10),
            if (connecting)
              OutlinedButton(
                onPressed: disconnectMqtt,
                child: const Text('CANCEL CONNECTION'),
              ),
            FilledButton.icon(
              onPressed: (connecting || loadingSettings)
                  ? null
                  : (connected || reconnecting)
                  ? disconnectMqtt
                  : connect,
              icon: Icon(
                (connected || reconnecting) ? Icons.link_off : Icons.link,
              ),
              label: Text(
                connecting
                    ? 'Connecting…'
                    : (connected || reconnecting)
                    ? 'DISCONNECT'
                    : 'CONNECT BROKER',
              ),
            ),

            OutlinedButton(
              onPressed: enableDemo,
              child: const Text('USE DEMO MODE'),
            ),
          ],
        ),
      ),
      const SizedBox(height: 16),
      surface(
        const Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Topics', style: TextStyle(fontWeight: FontWeight.bold)),
            SizedBox(height: 8),
            Text('TX: $controlTopic'),
            Text('RX: $statusTopic'),
            Text('RX: $deviceTopic'),
            SizedBox(height: 12),
            Text(
              'MQTT TCP không có TLS: chỉ dùng trên mạng lab riêng đáng tin cậy. Mật khẩu chỉ giữ trong bộ nhớ phiên app; không ghi ra file.',
            ),
          ],
        ),
      ),

      if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) ...[
        const SizedBox(height: 16),

        OutlinedButton.icon(
          onPressed: () {
            Navigator.of(context).push(
              MaterialPageRoute(builder: (context) => const NetworkSetupPage()),
            );
          },
          icon: const Icon(Icons.bluetooth_searching),
          label: const Text('NETWORK SETUP'),
        ),

        const SizedBox(height: 16),
      ],
    ],
  ];
}
