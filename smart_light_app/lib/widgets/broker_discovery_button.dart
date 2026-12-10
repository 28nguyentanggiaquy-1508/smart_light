import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import '../services/broker_discovery_service.dart';

class BrokerDiscoveryButton extends StatefulWidget {
  final bool enabled;

  final ValueChanged<DiscoveredBroker> onSelected;

  const BrokerDiscoveryButton({
    super.key,
    this.enabled = true,
    required this.onSelected,
  });

  @override
  State<BrokerDiscoveryButton> createState() => _BrokerDiscoveryButtonState();
}

class _BrokerDiscoveryButtonState extends State<BrokerDiscoveryButton> {
  final service = BrokerDiscoveryService();

  bool searching = false;

  String status = '';

  Future<void> discover() async {
    if (searching || !widget.enabled) {
      return;
    }

    setState(() {
      searching = true;
      status = 'Searching for MQTT Broker...';
    });

    try {
      final brokers = await service.discoverBrokers();

      if (!mounted || !widget.enabled) {
        return;
      }

      if (brokers.isEmpty) {
        setState(() {
          status =
              'No reachable Exercise202 broker found. '
              'You can enter the address manually.';
        });

        return;
      }

      final selected = await showDialog<DiscoveredBroker>(
        context: context,
        builder: (dialogContext) {
          return AlertDialog(
            title: const Text('Select MQTT Broker'),
            content: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Text(
                    'Select your trusted lab broker. '
                    'Discovery does not verify '
                    'server identity.',
                  ),

                  const SizedBox(height: 16),

                  ...brokers.map(
                    (broker) => Card(
                      child: ListTile(
                        leading: const Icon(Icons.dns),
                        title: Text(broker.name),
                        subtitle: Text(broker.uri),
                        onTap: () {
                          Navigator.of(dialogContext).pop(broker);
                        },
                      ),
                    ),
                  ),
                ],
              ),
            ),
            actions: [
              TextButton(
                onPressed: () {
                  Navigator.of(dialogContext).pop();
                },
                child: const Text('CANCEL'),
              ),
            ],
          );
        },
      );

      if (!mounted || !widget.enabled) {
        return;
      }

      if (selected == null) {
        setState(() {
          status = 'No broker selected';
        });

        return;
      }

      widget.onSelected(selected);

      setState(() {
        status = 'Exercise202 found: ${selected.uri}';
      });
    } on PlatformException catch (e) {
      if (!mounted) return;

      setState(() {
        status = e.message ?? 'Discovery failed';
      });
    } catch (_) {
      if (!mounted) return;

      setState(() {
        status =
            'Discovery unavailable. '
            'Enter the broker manually.';
      });
    } finally {
      if (mounted) {
        setState(() {
          searching = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        OutlinedButton.icon(
          onPressed: searching || !widget.enabled ? null : discover,
          icon: Icon(searching ? Icons.hourglass_top : Icons.wifi_find),
          label: Text(searching ? 'SEARCHING...' : 'FIND MQTT BROKER'),
        ),

        if (searching)
          const Padding(
            padding: EdgeInsets.only(top: 12),
            child: LinearProgressIndicator(),
          ),

        if (status.isNotEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 12, bottom: 8),
            child: Text(
              status,
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 13),
            ),
          ),
      ],
    );
  }
}
