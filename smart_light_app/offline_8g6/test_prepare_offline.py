import hashlib, json, re, tempfile, unittest
from pathlib import Path
from prepare_offline import prepare

class OfflineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for path, data in {'index.html':'<html><head><base href="/"></head><body></body></html>', 'main.dart.js':'console.log(1);','flutter_bootstrap.js':'console.log(2);','manifest.json':'{}','canvaskit/canvaskit.wasm':'wasm','assets/NOTICES':'license','assets/AssetManifest.bin':'assets','flutter_service_worker.js':'legacy','main.dart.js.map':'map'}.items():
            p=self.root/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(data)
    def manifest(self):
        s=(self.root/'smartlight-sw.js').read_text(); return json.loads(re.search(r'const FILES = (.*);',s).group(1))
    def test_hashes(self):
        prepare(self.root)
        for entry in self.manifest():
            self.assertEqual(entry['sha256'], hashlib.sha256((self.root/entry['path'][1:]).read_bytes()).hexdigest())
    def test_exclude_legacy_and_maps(self):
        prepare(self.root); paths={e['path'] for e in self.manifest()};self.assertNotIn('/flutter_service_worker.js',paths);self.assertNotIn('/main.dart.js.map',paths)
    def test_idempotent(self):
        prepare(self.root); before=(self.root/'smartlight-sw.js').read_bytes();prepare(self.root);self.assertEqual(before,(self.root/'smartlight-sw.js').read_bytes());self.assertEqual((self.root/'index.html').read_text().count('smartlight-offline.js'),1)
    def test_new_version(self):
        prepare(self.root); before=(self.root/'smartlight-sw.js').read_bytes();(self.root/'main.dart.js').write_text('new');prepare(self.root);self.assertNotEqual(before,(self.root/'smartlight-sw.js').read_bytes())
    def test_reject_sensitive(self):
        (self.root/'secret.key').write_text('dummy');self.assertRaises(ValueError,prepare,self.root);self.assertFalse((self.root/'smartlight-sw.js').exists())
    def test_reject_api(self):
        (self.root/'api').mkdir();(self.root/'api/state.json').write_text('{}');self.assertRaises(ValueError,prepare,self.root)
    def test_skip_flutter_build_id(self):
        meta = self.root / '.last_build_id'
        meta.write_text('example-build-id')
        prepare(self.root)
        self.assertNotIn('/.last_build_id', {e['path'] for e in self.manifest()})
        self.assertEqual(meta.read_text(), 'example-build-id')
    def test_reject_other_hidden_files(self):
        (self.root / '.env').write_text('dummy')
        self.assertRaisesRegex(ValueError, 'Private or forbidden', prepare, self.root)
    def test_reject_nested_build_id(self):
        (self.root / 'assets' / '.last_build_id').write_text('dummy')
        self.assertRaisesRegex(ValueError, 'Private or forbidden', prepare, self.root)
    def test_skip_canvaskit_symbols(self):
        files = ['canvaskit/canvaskit.js.symbols', 'canvaskit/chromium/canvaskit.js.symbols', 'canvaskit/skwasm.js.symbols', 'canvaskit/skwasm_heavy.js.symbols', 'canvaskit/skwasm_st.js.symbols']
        for name in files:
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('debug symbols')
        prepare(self.root)
        paths = {e['path'] for e in self.manifest()}
        for name in files:
            self.assertNotIn('/' + name, paths)
            self.assertTrue((self.root / name).is_file())
        self.assertIn('/canvaskit/canvaskit.wasm', paths)
    def test_skip_wimp_and_future_engine_symbols(self):
        files = ['canvaskit/wimp.js.symbols', 'canvaskit/wimp_st.js.symbols', 'canvaskit/chromium/future_engine.js.symbols']
        for name in files:
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('debug symbols')
        for name in ['canvaskit/wimp.js', 'canvaskit/wimp.wasm']:
            (self.root / name).write_text('runtime asset')
        prepare(self.root)
        paths = {e['path'] for e in self.manifest()}
        for name in files:
            self.assertNotIn('/' + name, paths)
            self.assertEqual((self.root / name).read_text(), 'debug symbols')
        self.assertIn('/canvaskit/wimp.js', paths)
        self.assertIn('/canvaskit/wimp.wasm', paths)
    def test_reject_js_symbols_outside_canvaskit(self):
        (self.root / 'assets' / 'unknown.js.symbols').write_text('dummy')
        self.assertRaisesRegex(ValueError, 'Unrecognized asset', prepare, self.root)
    def test_reject_other_symbols_in_canvaskit(self):
        (self.root / 'canvaskit' / 'unknown.symbols').write_text('dummy')
        self.assertRaisesRegex(ValueError, 'Unrecognized asset', prepare, self.root)
    def test_reject_private_paths_with_new_symbol_name(self):
        for folder in ['voice', '.private', 'api']:
            with self.subTest(folder=folder):
                p = self.root / 'canvaskit' / folder / 'wimp.js.symbols'
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('dummy')
                self.assertRaisesRegex(ValueError, 'Private or forbidden', prepare, self.root)
                p.unlink()
    def test_reject_unrecognized_symbols(self):
        (self.root / 'assets' / 'unknown.symbols').write_text('dummy')
        self.assertRaisesRegex(ValueError, 'Unrecognized asset', prepare, self.root)
    def test_reject_symbols_in_private_directory(self):
        p = self.root / 'canvaskit' / 'voice' / 'canvaskit.js.symbols'
        p.parent.mkdir(parents=True)
        p.write_text('dummy')
        self.assertRaisesRegex(ValueError, 'Private or forbidden', prepare, self.root)
    def test_reject_missing(self):
        (self.root/'main.dart.js').unlink();self.assertRaises(ValueError,prepare,self.root)
if __name__=='__main__':unittest.main()
