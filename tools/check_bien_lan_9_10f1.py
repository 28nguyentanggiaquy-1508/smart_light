"""9.10F.1: validate the existing sanitized PWA and optionally compare HTTPS assets.
No control calls, no credentials, no file writes, no disabling TLS verification.
"""
import argparse
import hashlib
import ipaddress
import json
import re
import ssl
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener

REQUIRED = ('index.html', 'flutter_bootstrap.js', 'main.dart.js', 'manifest.json',
            'bien_audio_910b.js', 'bien_pcm_worklet_910b.js', 'bien_playback_910c.js',
            'smartlight-offline.js')
FORBIDDEN = {'.onnx', '.gguf', '.wav', '.mp3', '.m4a', '.flac', '.aac', '.ogg', '.opus',
             '.pem', '.key', '.p12', '.jks', '.pt', '.pth', '.safetensors', '.env', '.cer', '.crt', '.db', '.sqlite', '.sqlite3'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def audit(root):
    root = root.resolve()
    for p in root.rglob('*'):
        if p.is_symlink():
            raise ValueError('Symbolic link: ' + str(p.relative_to(root)))
        if p.is_file() and (p.suffix.lower() in FORBIDDEN or any(x.lower() in ('voice', 'voice_test', 'api', 'bien') for x in p.relative_to(root).parts) or p.name.lower().endswith('.bak')):
            raise ValueError('Unexpected private/API asset: ' + str(p.relative_to(root)))
    worker = (root / 'smartlight-sw.js').read_text(encoding='utf-8')
    match = re.search(r'^const FILES = (\[.*\]);$', worker, re.M)
    if not match:
        raise ValueError('8G.6 worker manifest missing')
    entries = json.loads(match.group(1))
    if not isinstance(entries, list) or not entries:
        raise ValueError('Invalid manifest')
    actual = {}
    for p in root.rglob('*'):
        if p.is_file():
            actual['/' + quote(p.relative_to(root).as_posix(), safe='/')] = p
    listed = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {'path', 'sha256'}:
            raise ValueError('Invalid worker entry')
        path, sha = entry['path'], entry['sha256']
        if not isinstance(path, str) or path in listed or path not in actual or path.startswith(('/api/', '/bien/')):
            raise ValueError('Unexpected worker path')
        if not isinstance(sha, str) or digest(actual[path].read_bytes()) != sha:
            raise ValueError('Asset hash mismatch: ' + path)
        listed[path] = sha
    for name in REQUIRED:
        if '/' + name not in listed:
            raise ValueError('Missing cached asset: ' + name)
    index = (root / 'index.html').read_text(encoding='utf-8')
    for name in ('bien_audio_910b.js', 'bien_playback_910c.js', 'smartlight-offline.js'):
        if not re.search(r'<script\b[^>]*\bsrc\s*=\s*[\"\'](?:\./|/)?' + re.escape(name) + r'[\"\']', index, re.I):
            raise ValueError('Missing index script: ' + name)
    if not any(path.startswith('/canvaskit/') for path in listed):
        raise ValueError('Missing cached local CanvasKit')
    return listed


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def verify_https(root, ip, ca):
    address = ipaddress.IPv4Address(ip)
    if not any(address in ipaddress.IPv4Network(net) for net in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')):
        raise ValueError('Use private Wi-Fi IPv4 only')
    ctx = ssl.create_default_context(cafile=str(ca))
    from urllib.request import ProxyHandler
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ctx), NoRedirect())
    base = f'https://{address}:8443'
    for name in (*REQUIRED, 'smartlight-sw.js'):
        expected = (root / name).read_bytes()
        req = Request(base + '/' + name, headers={'Accept-Encoding': 'identity', 'Cache-Control': 'no-cache'})
        with opener.open(req, timeout=15) as response:
            if response.status != 200 or response.read(len(expected) + 1) != expected:
                raise ValueError('HTTPS asset mismatch: ' + name)
    print('HTTPS_ASSETS_PASS | trusted TLS | 9 files | no device requests')


class Checks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.names = [*REQUIRED, 'canvaskit/canvaskit.js']
        for name in self.names:
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('fixture', encoding='utf-8')
        (self.root / 'index.html').write_text(''.join(f'<script src="{name}"></script>' for name in ('bien_audio_910b.js','bien_playback_910c.js','smartlight-offline.js')), encoding='utf-8')
        self.manifest()
    def manifest(self):
        entries = [{'path':'/'+n,'sha256':digest((self.root/n).read_bytes())} for n in self.names]
        (self.root/'smartlight-sw.js').write_text('const FILES = '+json.dumps(entries)+';\n',encoding='utf-8')
    def test_good(self):
        self.assertEqual(len(audit(self.root)), len(self.names))
    def test_hash(self):
        (self.root/'bien_audio_910b.js').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'): audit(self.root)
    def test_private(self):
        (self.root/'model.gguf').touch()
        with self.assertRaisesRegex(ValueError, 'private'): audit(self.root)
    def test_missing_cache(self):
        self.names.remove('bien_pcm_worklet_910b.js'); self.manifest()
        with self.assertRaisesRegex(ValueError, 'Missing cached'): audit(self.root)
    def test_index(self):
        (self.root/'index.html').write_text('no scripts'); self.manifest()
        with self.assertRaisesRegex(ValueError, 'Missing index'): audit(self.root)
    def test_public_ip(self):
        with self.assertRaisesRegex(ValueError, 'private Wi-Fi'): verify_https(self.root, '8.8.8.8', 'unused')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--web-root', type=Path)
    p.add_argument('--lan-ip')
    p.add_argument('--ca', type=Path)
    p.add_argument('--self-test', action='store_true')
    a = p.parse_args()
    if a.self_test:
        return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks)).wasSuccessful() else 1
    if not a.web_root or bool(a.lan_ip) != bool(a.ca):
        p.error('provide --web-root; use both --lan-ip and --ca for HTTPS check')
    try:
        manifest = audit(a.web_root)
        print(f'PWA_ASSETS_PASS | {len(manifest)} verified cached files')
        if a.lan_ip:
            verify_https(a.web_root, a.lan_ip, a.ca)
        else:
            print('HTTPS_NOT_TESTED | local build only')
    except (ValueError, OSError, TypeError, KeyError) as e:
        print('STOP:', e, file=sys.stderr)
        return 1
    return 0

if __name__ == '__main__':
    sys.exit(main())
