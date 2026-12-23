import 'package:material_ui/material_ui.dart';

// Compatibility page only. No microphone, inference or device command.
class VoiceControlPage extends StatelessWidget {
  const VoiceControlPage({
    super.key,
    this.returnSelection = false,
    this.autoEnglishDemo = false,
  });

  final bool returnSelection;
  final bool autoEnglishDemo;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Bien AI')),
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.mic_off, size: 64),
              const SizedBox(height: 16),
              const Text('Biển AI đang được phát triển'),
              const SizedBox(height: 8),
              const Text('Voice AI cũ đã được vô hiệu hóa.'),
              const SizedBox(height: 24),
              FilledButton(
                onPressed: () { Navigator.of(context).pop(); },
                child: const Text('Go back'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
