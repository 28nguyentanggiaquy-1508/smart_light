import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import 'device_provisioning_page.dart';
import '../services/provisioning_service.dart';

class NetworkSetupPage extends StatefulWidget {
  const NetworkSetupPage({super.key});

  @override
  State<NetworkSetupPage> createState() => _NetworkSetupPageState();
}

class _NetworkSetupPageState extends State<NetworkSetupPage> {
  final ProvisioningService service = ProvisioningService();

  List<ProvisioningDevice> devices = [];

  bool scanning = false;

  String status = 'Ready to scan';

  Future<void> scan() async {
    if (scanning) return;

    setState(() {
      scanning = true;
      devices = [];
      status = 'Searching for ESP32 devices...';
    });

    try {
      await service.ping();

      final found = await service.scanDevices();

      if (!mounted) return;

      setState(() {
        devices = found;
        status = found.isEmpty
            ? 'No provisioning devices found'
            : 'Found ${found.length} device(s)';
      });
    } on PlatformException catch (e) {
      if (!mounted) return;

      setState(() {
        status = e.message ?? e.code;
      });
    } catch (e) {
      if (!mounted) return;

      setState(() {
        status = 'Scan error: $e';
      });
    } finally {
      if (mounted) {
        setState(() {
          scanning = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Network Setup')),
      body: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          children: [
            const Icon(Icons.bluetooth_searching, size: 72),

            const SizedBox(height: 20),

            const Text(
              'Find your Smart Light',
              style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
            ),

            const SizedBox(height: 12),

            Text(status, textAlign: TextAlign.center),

            const SizedBox(height: 24),

            SizedBox(
              width: double.infinity,
              child: FilledButton.icon(
                onPressed: scanning ? null : scan,

                icon: scanning
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.search),

                label: Text(scanning ? 'SCANNING...' : 'SCAN DEVICES'),
              ),
            ),

            const SizedBox(height: 24),

            Expanded(
              child: ListView.builder(
                itemCount: devices.length,
                itemBuilder: (context, index) {
                  final device = devices[index];

                  return Card(
                    child: ListTile(
                      leading: const Icon(Icons.developer_board),

                      title: Text(device.name),

                      subtitle: Text(
                        '${device.address}\n'
                        'RSSI: ${device.rssi} dBm',
                      ),

                      isThreeLine: true,

                      trailing: const Icon(Icons.bluetooth),
                      onTap: () {
                        Navigator.of(context).push(
                          MaterialPageRoute(
                            builder: (_) =>
                                DeviceProvisioningPage(device: device),
                          ),
                        );
                      },
                    ),
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}
