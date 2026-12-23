"""Smart Light 8G.6: generate a versioned offline shell from the sanitized web build."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import quote

REGISTER = r'''(() => {
  if (!('serviceWorker' in navigator) || !window.isSecureContext) {
    console.warn('[SmartLight offline] Secure context / service worker unavailable');
    return;
  }
  const label = document.createElement('div');
  label.setAttribute('role', 'status');
  label.style.cssText = 'position:fixed;top:env(safe-area-inset-top,0px);left:0;right:0;z-index:2147483647;padding:8px;background:#172336;color:white;font:13px system-ui;text-align:center;pointer-events:none';
  label.textContent = 'Preparing offline resources…';
  document.body.appendChild(label);
  const status = (message, ready) => {
    window.smartLightOfflineStatus = {ready, message};
    console.info('[SmartLight offline]', message);
    label.textContent = message;
    if (ready) setTimeout(() => label.remove(), 5000);
    else setTimeout(() => label.remove(), 12000);
  };
  (async () => {
    let reg;
    try { reg = await navigator.serviceWorker.register('/smartlight-sw.js', {scope:'/', updateViaCache:'none'}); }
    catch (err) {
      reg = await navigator.serviceWorker.getRegistration('/');
      if (!reg || !reg.active || new URL(reg.active.scriptURL).pathname !== '/smartlight-sw.js') throw err;
    }
    const until = Date.now() + 180000;
    while (Date.now() < until) {
      if (reg.waiting && reg.active) {
        status('Update ready: close all Smart Light windows and reopen online.', false);
        return;
      }
      const controller = navigator.serviceWorker.controller;
      if (controller && new URL(controller.scriptURL).pathname === '/smartlight-sw.js') {
        const report = await new Promise(resolve => {
          const channel = new MessageChannel();
          const timer = setTimeout(() => {channel.port1.close(); resolve(null);}, 4000);
          channel.port1.onmessage = e => {clearTimeout(timer); channel.port1.close(); resolve(e.data);};
          controller.postMessage({type:'SMARTLIGHT_OFFLINE_STATUS'}, [channel.port2]);
        });
        if (report && report.ready) {
          status('Offline ready · ' + report.version + ' · ' + report.count + ' files', true);
          return;
        }
      }
      await new Promise(resolve => setTimeout(resolve, 800));
    }
    status('Offline cache not confirmed. Reopen online and retry.', false);
  })().catch(e => status('Offline setup failed: ' + e.message, false));
})();
'''
WORKER = r'''const VERSION = __VERSION__;
const FILES = __FILES__;
const PREFIX = 'smartlight-shell-';
const CACHE = PREFIX + VERSION;
const paths = new Map(FILES.map(x => [x.path, x.sha256]));
const hex = b => Array.from(new Uint8Array(b), x => x.toString(16).padStart(2,'0')).join('');
async function checkReady() {
  const cache = await caches.open(CACHE);
  const keys = new Set((await cache.keys()).map(r => new URL(r.url).pathname));
  return FILES.every(x => keys.has(x.path));
}
self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    try {
      for (const entry of FILES) {
        const url = new URL(entry.path, self.location.origin).href;
        const res = await fetch(url, {cache:'reload', credentials:'omit', redirect:'error'});
        if (!res.ok || res.status !== 200) throw new Error('Fetch failed: '+entry.path);
        const hash = hex(await crypto.subtle.digest('SHA-256', await res.clone().arrayBuffer()));
        if (hash !== entry.sha256) throw new Error('Integrity mismatch: '+entry.path);
        await cache.put(url, res);
      }
    } catch (err) { await caches.delete(CACHE); throw err; }
    // First install may take control; subsequent versions wait until old windows close.
    if (!self.registration.active) await self.skipWaiting();
  })());
});
self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith(PREFIX) && key !== CACHE) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});
self.addEventListener('message', event => {
  if (event.data?.type !== 'SMARTLIGHT_OFFLINE_STATUS' || !event.ports[0]) return;
  event.waitUntil((async () => {
    event.ports[0].postMessage({ready:await checkReady(), version:VERSION, count:FILES.length});
  })());
});
self.addEventListener('fetch', event => {
  const req = event.request;
  const url = new URL(req.url);
  // Never intercept API, cross-origin, credentials-bearing or mutation requests.
  if (req.method !== 'GET' || url.origin !== self.location.origin || req.headers.has('Authorization') || req.headers.has('Range')) return;
  const path = url.pathname === '/' ? '/index.html' : url.pathname;
  if (!paths.has(path)) return;
  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    const key = new URL(path, self.location.origin).href;
    const cached = await cache.match(key);
    if (cached) return cached;
    // Do not mix a newer build with the active cached version after eviction.
    const res = await fetch(key, {cache:'reload',credentials:'omit',redirect:'error'});
    if (!res.ok || res.status !== 200) throw new Error('Resource unavailable');
    const hash = hex(await crypto.subtle.digest('SHA-256', await res.clone().arrayBuffer()));
    if (hash !== paths.get(path)) throw new Error('Version mismatch; reopen online');
    await cache.put(key, res.clone());
    return res;
  })());
});
'''
ALLOWED = {'.html','.js','.mjs','.json','.css','.wasm','.bin','.frag','.vert','.png','.jpg','.jpeg','.svg','.ico','.webp','.avif','.gif','.otf','.ttf','.woff','.woff2','.txt','.webmanifest'}
BLOCKED = {'.onnx','.wav','.mp3','.m4a','.flac','.aac','.ogg','.opus','.pem','.key','.p12','.jks','.pt','.pth','.safetensors','.env','.cer','.crt'}
GENERATED = {'smartlight-sw.js','smartlight-offline.js','flutter_service_worker.js'}
MARKER = '<script src="smartlight-offline.js" defer></script>'

def prepare(root):
    root = root.resolve()
    for name in ('index.html','flutter_bootstrap.js','main.dart.js','manifest.json'):
        if not (root/name).is_file(): raise ValueError('Missing '+name)
    if not (root/'canvaskit').is_dir(): raise ValueError('Missing local CanvasKit directory')
    index = (root/'index.html').read_text(encoding='utf-8')
    if not re.search(r'<base\s+href=[\"\']/[\"\']', index, re.I): raise ValueError('Expected base href=/')
    if re.search(r'<script[^>]*>[^<]*navigator\.serviceWorker\.register', index, re.I): raise ValueError('Remove existing inline worker registration first')
    if MARKER not in index:
        if index.lower().count('</body>') != 1: raise ValueError('Unexpected index structure')
        index = re.sub(r'</body>', MARKER+'\n</body>', index, flags=re.I)
    entries = {}
    for p in sorted(root.rglob('*')):
        if p.is_symlink(): raise ValueError('Symlink not permitted: '+str(p))
        if not p.is_file(): continue
        rel=p.relative_to(root)
        # Flutter build bookkeeping, not a browser runtime asset.
        if rel.as_posix() == ".last_build_id":
            continue
        low=[x.lower() for x in rel.parts]
        if p.suffix.lower() in BLOCKED or any(x in ('voice','voice_test','api') or x.startswith('.') for x in low):
            raise ValueError('Private or forbidden build asset: '+rel.as_posix())
        if rel.as_posix() in GENERATED or p.suffix.lower()=='.map': continue
        # Engine debug symbol maps are not startup resources. Match the
        # compound suffix in the CanvasKit tree, including new engine variants.
        # Keep this after the private-path and symlink checks above.
        if low[0] == 'canvaskit' and low[-1].endswith('.js.symbols'):
            continue
        if p.suffix.lower() not in ALLOWED and p.name not in ('NOTICES','LICENSE'): raise ValueError('Unrecognized asset: '+rel.as_posix())
        entries[rel.as_posix()] = p.read_bytes() if p.name!='index.html' or len(rel.parts)!=1 else index.encode('utf-8')
    entries['smartlight-offline.js']=REGISTER.encode('utf-8')
    manifest=[{'path':'/'+quote(name,safe='/'),'sha256':hashlib.sha256(data).hexdigest()} for name,data in sorted(entries.items())]
    version=hashlib.sha256((WORKER+json.dumps(manifest,sort_keys=True)).encode()).hexdigest()[:20]
    worker=WORKER.replace('__VERSION__',json.dumps(version)).replace('__FILES__',json.dumps(manifest,separators=(',',':')))
    # Write only after validation. No source files or credential files changed.
    (root/'index.html').write_bytes(entries['index.html'])
    (root/'smartlight-offline.js').write_bytes(entries['smartlight-offline.js'])
    (root/'smartlight-sw.js').write_bytes(worker.encode())
    print(f'OFFLINE PREPARED: {version}, {len(manifest)} files, {sum(map(len,entries.values()))/1048576:.2f} MiB')

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--web-root',type=Path,required=True);args=ap.parse_args()
    try: prepare(args.web_root)
    except (ValueError,OSError) as e: ap.exit(1,f'ERROR: {e}\n')
