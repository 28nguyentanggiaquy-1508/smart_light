"""Retire only the legacy Voice AI in Exercise202. Dry run by default."""
import argparse
import re
import shutil
import sys
from pathlib import Path

PLACEHOLDER = '''import 'package:material_ui/material_ui.dart';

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
'''

def replace_once(s, pattern, replacement, label):
    s, n = re.subn(pattern, lambda _: replacement, s, flags=re.M)
    if n != 1:
        raise ValueError(f'{label}: expected exactly one match, found {n}')
    return s


def plan(root):
    app = root / 'smart_light_app'
    if not (root / 'firmware-esp32c3/main/firmware-esp32c3.c').is_file() or not (app / 'lib/main.dart').is_file():
        raise ValueError('Not the expected Exercise202 project')
    def inside(path):
        if not path.resolve().is_relative_to(root) or path.is_symlink() or path.resolve() != path.absolute():
            raise ValueError(f'Unexpected linked path: {path}')
        return path
    old_files = [app / 'lib' / name for name in (
        'voice_control_page.dart', 'voice_control_web.dart',
        'voice_mobile_v3.dart', 'voice_mobile_smoke.dart')]
    old_dirs = [root / 'voice_ai', app / 'assets/voice', app / 'assets/voice_test']
    deletes = [inside(p) for p in old_files + old_dirs if p.exists()]
    pub = inside(app / 'pubspec.yaml')
    build = inside(app / 'build_web.ps1')
    bridge = inside(app / 'lib/voice_control_platform.dart')
    new = inside(app / 'lib/bien_placeholder_page.dart')
    if new.exists():
        raise ValueError('bien_placeholder_page.dart already exists; refusing to overwrite')
    for base in ('lib', 'test', 'integration_test'):
        for p in (app / base).rglob('*.dart'):
            if p in old_files or p == bridge:
                continue
            s = p.read_text(encoding='utf-8-sig')
            if re.search(r'voice_control_(?:page|web)\.dart|voice_mobile_(?:v3|smoke)\.dart|package:(?:onnxruntime|sherpa_onnx)/|assets/voice(?:_test)?/', s):
                raise ValueError(f'Other legacy dependency found in {p.relative_to(root)}; inspect before deleting')
    ptxt = pub.read_text(encoding='utf-8-sig')
    ptxt = replace_once(ptxt, r'^  onnxruntime:\n    path: third_party/onnxruntime\n', '', 'onnxruntime')
    ptxt = replace_once(ptxt, r'^  sherpa_onnx: 2\.0\.3\n', '', 'sherpa_onnx')
    ptxt = replace_once(ptxt, r'^  # Offline Voice AI Assets\n  assets:\n    - assets/voice/\n    - assets/voice/frontend/\n    - assets/voice/gipformer/\n    - assets/voice_test/[ \t]*(?:\n|$)', '', 'voice assets')
    ptxt = ptxt.replace('  # Offline Voice AI\n', '  # Audio capture for Bien AI\n')
    btxt = build.read_text(encoding='utf-8-sig')
    btxt = replace_once(btxt, r'^\$pattern = [^\n]+\n(?:\n)?if \(\[regex\]::Matches\(\$content, \$pattern\)\.Count -ne 1\) \{\n    throw "Voice assets block not found\. Check pubspec\.yaml\."\n\}\n(?:\n)?\$webContent = \[regex\]::Replace\(\$content, \$pattern, ""\)', '$webContent = $content', 'build_web asset filter')
    # Keep the existing output check and expand it for the new model formats.
    btxt = replace_once(btxt, r'\$_.Extension -in @\("\.onnx", "\.wav", "\.mp3", "\.flac", "\.m4a"\)', '$_.Extension -in @(".onnx", ".wav", ".mp3", ".flac", ".m4a", ".gguf", ".safetensors", ".pem", ".key")', 'build_web private asset check')
    if 'export ' not in bridge.read_text(encoding='utf-8-sig'):
        raise ValueError('Unexpected platform bridge')
    changes = {pub: ptxt, build: btxt, bridge: "export 'bien_placeholder_page.dart';\n", new: PLACEHOLDER}
    return changes, deletes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        changes, deletes = plan(root)
        for p in changes:
            print(('MODIFY ' if p.exists() else 'ADD    ') + str(p.relative_to(root)))
        for p in deletes:
            print('DELETE ' + str(p.relative_to(root)))
        if not args.apply:
            print('DRY RUN PASS: no files modified or deleted')
            return 0
        # No backups requested. Finish validation before changing any files.
        for p, content in changes.items():
            p.write_text(content, encoding='utf-8')
        for p in deletes:
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
        print('APPLY PASS: legacy voice removed; compatibility page installed')
        return 0
    except Exception as exc:
        print('ERROR:', exc, file=sys.stderr)
        if args.apply:
            print('Stop and inspect the workspace before rerunning; changes may be partial.', file=sys.stderr)
        return 1

if __name__ == '__main__':
    sys.exit(main())
