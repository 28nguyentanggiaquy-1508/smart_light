import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import '../services/provisioning_service.dart';
import '../widgets/broker_discovery_button.dart';

class DeviceProvisioningPage extends StatefulWidget {
  final ProvisioningDevice device;

  const DeviceProvisioningPage({super.key, required this.device});

  @override
  State<DeviceProvisioningPage> createState() => _DeviceProvisioningPageState();
}

class _DeviceProvisioningPageState extends State<DeviceProvisioningPage> {
  final service = ProvisioningService();

  final popController = TextEditingController();
  final ssidController = TextEditingController();
  final wifiPasswordController = TextEditingController();

  final hostController = TextEditingController();
  final portController = TextEditingController(text: '1884');

  bool busy = false;
  bool completed = false;
  bool obscurePop = true;
  bool obscurePassword = true;

  String status = 'Enter your network configuration';

  Future<void> submit() async {
    if (busy || completed) return;

    FocusScope.of(context).unfocus();

    final port = int.tryParse(portController.text.trim());

    if (popController.text.isEmpty ||
        ssidController.text.trim().isEmpty ||
        hostController.text.trim().isEmpty ||
        port == null ||
        port < 1 ||
        port > 65535) {
      setState(() {
        status = 'Please check all configuration fields';
      });
      return;
    }

    setState(() {
      busy = true;
      status = 'Connecting and configuring ESP32...';
    });

    try {
      await service.provisionDevice(
        device: widget.device,
        pop: popController.text,
        ssid: ssidController.text.trim(),
        wifiPassword: wifiPasswordController.text,
        brokerHost: hostController.text.trim(),
        brokerPort: port,
      );

      if (!mounted) return;

      popController.clear();
      wifiPasswordController.clear();

      setState(() {
        completed = true;
        status =
            'Wi-Fi provisioned and MQTT configuration saved. '
            'Check MQTT connection in Smart Light.';
      });
    } on PlatformException catch (e) {
      if (!mounted) return;

      setState(() {
        status = '${e.code}: ${e.message ?? "Configuration failed"}';
      });
    } catch (_) {
      if (!mounted) return;

      setState(() {
        status = 'Unexpected provisioning error';
      });
    } finally {
      if (mounted) {
        setState(() {
          busy = false;
        });
      }
    }
  }

  @override
  void dispose() {
    popController.dispose();
    ssidController.dispose();
    wifiPasswordController.dispose();
    hostController.dispose();
    portController.dispose();
    super.dispose();
  }

  Widget section(String title) {
    return Padding(
      padding: const EdgeInsets.only(top: 24, bottom: 12),
      child: Text(
        title,
        style: const TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
      ),
    );
  }

  Widget field(
    TextEditingController controller,
    String label, {
    bool obscure = false,
    Widget? suffix,
    TextInputType? keyboardType,
  }) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: TextField(
        controller: controller,
        enabled: !busy && !completed,
        obscureText: obscure,
        keyboardType: keyboardType,
        autocorrect: false,
        enableSuggestions: false,
        decoration: InputDecoration(
          labelText: label,
          border: const OutlineInputBorder(),
          suffixIcon: suffix,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: !busy,
      child: Scaffold(
        appBar: AppBar(title: const Text('Configure Smart Light')),
        body: ListView(
          padding: EdgeInsets.fromLTRB(
            20,
            20,
            20,
            32 + MediaQuery.of(context).viewPadding.bottom,
          ),
          children: [
            Card(
              child: ListTile(
                leading: const Icon(Icons.developer_board),
                title: Text(widget.device.name),
                subtitle: Text(widget.device.address),
                trailing: const Icon(Icons.bluetooth),
              ),
            ),

            section('Device authentication'),

            field(
              popController,
              'Proof of Possession',
              obscure: obscurePop,
              suffix: IconButton(
                onPressed: busy
                    ? null
                    : () {
                        setState(() {
                          obscurePop = !obscurePop;
                        });
                      },
                icon: Icon(
                  obscurePop ? Icons.visibility : Icons.visibility_off,
                ),
              ),
            ),

            section('Wi-Fi configuration'),

            field(ssidController, 'Wi-Fi SSID'),

            field(
              wifiPasswordController,
              'Wi-Fi password',
              obscure: obscurePassword,
              suffix: IconButton(
                onPressed: busy
                    ? null
                    : () {
                        setState(() {
                          obscurePassword = !obscurePassword;
                        });
                      },
                icon: Icon(
                  obscurePassword ? Icons.visibility : Icons.visibility_off,
                ),
              ),
            ),

            section('MQTT configuration'),

            BrokerDiscoveryButton(
              enabled: !busy && !completed,

              onSelected: (broker) {
                setState(() {
                  hostController.text = broker.host;

                  portController.text = broker.port.toString();
                });
              },
            ),

            const SizedBox(height: 12),

            field(hostController, 'Broker host'),

            field(
              portController,
              'Broker port',
              keyboardType: TextInputType.number,
            ),

            const SizedBox(height: 16),

            if (busy) const LinearProgressIndicator(),

            const SizedBox(height: 12),

            Text(status, textAlign: TextAlign.center),

            const SizedBox(height: 20),

            FilledButton.icon(
              onPressed: busy
                  ? null
                  : completed
                  ? () => Navigator.of(context).pop()
                  : submit,
              icon: Icon(completed ? Icons.check_circle : Icons.settings),
              label: Text(
                busy
                    ? 'CONFIGURING...'
                    : completed
                    ? 'DONE'
                    : 'SAVE & CONNECT',
              ),
            ),
          ],
        ),
      ),
    );
  }
}
