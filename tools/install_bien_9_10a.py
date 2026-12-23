"""Add one app-bar entry to existing Flutter Web page. Dry run default."""
import argparse
from pathlib import Path
import shutil

IMPORT = "import 'bien_preview_page.dart';"
ANCHOR = '        actions: [\n'
BUTTON = '''          IconButton(
            tooltip: 'Biển AI',
            icon: const Icon(Icons.auto_awesome),
            onPressed: () => Navigator.of(context).push<void>(
              MaterialPageRoute<void>(builder: (_) => const BienPreviewPage()),
            ),
          ),
'''
def patch(source):
    if IMPORT in source or 'BienPreviewPage()' in source:
        if IMPORT in source and BUTTON in source: return source
        raise ValueError('Partial or different existing integration')
    anchor = "import 'package:material_ui/material_ui.dart';"
    if source.count(anchor) != 1 or source.count(ANCHOR) != 1 or 'class GatewayControlPage' not in source or 'appBar: AppBar(' not in source:
        raise ValueError('Unexpected GatewayControlPage; no patch performed')
    if source.index(ANCHOR) < source.index('appBar: AppBar('):
        raise ValueError('Unexpected app bar')
    return source.replace(anchor, anchor+'\n'+IMPORT, 1).replace(ANCHOR, ANCHOR+BUTTON, 1)

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',type=Path,required=True); p.add_argument('--apply',action='store_true'); args=p.parse_args()
    root=args.root.resolve(); page=root/'smart_light_app/lib/screens/gateway_control_page.dart'
    try:
        for f in (page,page.with_name('bien_preview_page.dart'),root/'smart_light_app/lib/services/bien_preview_service.dart'):
            if not f.is_file() or f.resolve()!=f.absolute(): raise ValueError('Missing or linked file: '+str(f))
        source=page.read_text(encoding='utf-8-sig'); result=patch(source)
        if result==source: print('ALREADY_INSTALLED'); return
        print('MODIFY:',page,'(one import and one AppBar button)')
        if not args.apply: print('DRY_RUN_PASS'); return
        backup=page.with_suffix('.dart.pre910a.bak')
        if backup.exists(): raise ValueError('Backup already exists; inspect before continuing')
        shutil.copy2(page,backup)
        page.write_text(result,encoding='utf-8')
        print('APPLY_PASS | backup:',backup)
    except (ValueError,OSError) as e:
        print('STOP:',e); raise SystemExit(1)
if __name__=='__main__': main()
