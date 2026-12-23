"""Guarded local patch for Exercise202. No network or secret output."""
import argparse
import datetime
import pathlib
import re
import shutil
import sys
import tempfile


def replace(text, pattern, replacement, label, count=1):
    result, n = re.subn(pattern, replacement, text, flags=re.MULTILINE)
    if n != count:
        raise ValueError(f'{label}: expected {count} match(es), found {n}; no changes applied')
    return result


def patch(root):
    main = root / 'firmware-esp32c3' / 'main'
    names = ['light_controller.h', 'light_controller.c', 'network_reconfig.h',
             'network_reconfig.c', 'firmware-esp32c3.c', 'CMakeLists.txt']
    originals = {name: (main / name).read_bytes() for name in names}
    texts = {name: value.decode('utf-8-sig').replace('\r\n','\n') for name,value in originals.items()}
    h, c, nh, nc, app, cm = (texts[n] for n in names)
    if not (main / 'softap_provisioning.c').is_file() or not (main / 'softap_provisioning.h').is_file():
        raise ValueError('Existing SoftAP provisioning files missing')
    # Verify the known private configuration symbol without printing its value.
    if not re.search(r'^\s*#\s*define\s+SOFTAP_SETUP_PASSWORD\b', (main/'provisioning_config.h').read_text(encoding='utf-8-sig'), re.M):
        raise ValueError('SOFTAP_SETUP_PASSWORD missing from private provisioning_config.h')
    if any('LIGHT_SOURCE_SOFTAP' in t or 'network_direct_take_request' in t or 'softap_direct' in t for t in texts.values()):
        raise ValueError('Direct changes already present or partially applied; restore baseline first')
    h = replace(h,r'\bLIGHT_SOURCE_BLE\s*\n', 'LIGHT_SOURCE_BLE,\n    LIGHT_SOURCE_SOFTAP\n','source enum')
    c = replace(c,r'(case LIGHT_SOURCE_BLE:\s*return "BLE";)',r'\1\n\n        case LIGHT_SOURCE_SOFTAP:\n            return "SOFTAP";', 'source name')
    c = replace(c,r'source != LIGHT_SOURCE_BLE\b','source != LIGHT_SOURCE_BLE &&\n        source != LIGHT_SOURCE_SOFTAP','source validation',2)
    nh = replace(nh,r'(^#define\s+RECONFIG_HOLD_MS\s+3000\s*$)',r'\1\n#define RECONFIG_DIRECT_HOLD_MS 7000', 'BOOT threshold')
    nh = replace(nh,r'(bool\s+network_reconfig_requested\s*\(void\);)',r'\1\n\n// Consume a one-shot Direct boot request.\nbool network_direct_take_request(void);','Direct declaration')
    nc = replace(nc,r'bool\s+network_reconfig_requested\s*\(void\)', 'static uint8_t read_request(void)', 'NVS reader')
    nc = replace(nc,r'return err == ESP_OK && requested == 1;', '''return err == ESP_OK ? requested : 0;
}

bool network_reconfig_requested(void)
{
    return read_request() == 1;
}

bool network_direct_take_request(void)
{
    if (read_request() != 2) return false;
    // Consume before entering AP so a reset always returns to normal mode.
    esp_err_t err = save_request(0);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Cannot consume Direct boot request: %s", esp_err_to_name(err));
        return false;
    }
    return true;''','NVS Direct request')
    nc = replace(nc,r'(else if \(pressed\)\s*\{)',r'\1\n            const TickType_t held = xTaskGetTickCount() - pressed_at;', 'button release duration')
    nc = replace(nc,r'esp_err_t err = save_request\(1\);','''const bool direct = held >= pdMS_TO_TICKS(RECONFIG_DIRECT_HOLD_MS);
                esp_err_t err = save_request(direct ? 2 : 1);''','button boot selection')
    nc = replace(nc,r'"Restarting into network provisioning"', '"%s", direct ? "Restarting into SoftAP Direct" : "Restarting into network provisioning"','boot log')
    nc = replace(nc,r'"Hold BOOT for 3 seconds, then release"','"BOOT: hold 3-<7 seconds for setup; >=7 seconds for Direct; release"','boot help')
    app = replace(app,r'(^#include "softap_provisioning.h"\s*$)',r'\1\n#include "softap_direct.h"','include')
    # Only touch app_main, not setup_wifi's provisioning branch.
    app = replace(app,r'(^[ \t]*network_init\(\);[ \t]*\n)(\s*if\s*\(network_reconfig_requested\(\)\))',r'''\1
    // One-shot physical Direct mode; never start MQTT or BLE in this boot.
    if (network_direct_take_request())
    {
        xEventGroupSetBits(network_events, PROVISIONING_BIT);
        xEventGroupClearBits(network_events, WIFI_CONNECTED_BIT);
        ESP_LOGI(TAG, "BOOT MODE: SOFTAP DIRECT");
        esp_err_t direct_err = softap_direct_run();
        ESP_LOGI(TAG, "Direct session ended: %s", esp_err_to_name(direct_err));
        esp_restart();
        return;
    }
\2''','app_main boot mode')
    cm = replace(cm,r'(^([ \t]*)"softap_provisioning.c"[ \t]*$)',r'\1\n\2"softap_direct.c"','CMake source')
    if not re.search(r'\besp_http_server\b',cm):
        raise ValueError('Existing esp_http_server dependency not found')
    cm = replace(cm,r'(^([ \t]*)esp_http_server[ \t]*$)',r'\1\n\2esp_https_server','HTTPS dependency')
    cm = replace(cm,r'^\)[ \t]*$', '    EMBED_TXTFILES "direct_server.pem" "direct_server_key.pem" "direct_token.key"\n)', 'embed TLS files')
    for name in ('direct_server.pem','direct_server_key.pem','direct_token.key'):
        if not (main/name).is_file():
            raise ValueError(f'{name} missing; generate private TLS files first')
    if not re.fullmatch(rb'[0-9a-f]{64}',(main/'direct_token.key').read_bytes()):
        raise ValueError('Direct token must be exactly 64 lowercase hex bytes without newline')
    changes = {}
    for name, new in zip(names,[h,c,nh,nc,app,cm]):
        raw = originals[name]
        if b'\r\n' in raw: new = new.replace('\n','\r\n')
        changes[name] = (b'\xef\xbb\xbf' if raw.startswith(b'\xef\xbb\xbf') else b'') + new.encode('utf-8')
    for name in ['softap_direct.c','softap_direct.h']:
        if (main/name).exists(): raise ValueError(f'{name} already exists')
        changes[name] = (pathlib.Path(__file__).resolve().parent/name).read_bytes()
    return main, originals, changes


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=pathlib.Path, required=True)
    parser.add_argument('--apply', action='store_true', help='Apply after dry-run')
    args = parser.parse_args()
    main, originals, changes = patch(args.root.resolve())
    for name in changes: print(('MODIFY ' if name in originals else 'ADD    ')+name)
    if not args.apply:
        print('DRY RUN PASS: no files modified'); return
    backup = pathlib.Path(tempfile.mkdtemp(prefix='SmartLight_8G_backup_'))
    for name,data in originals.items(): (backup/name).write_bytes(data)
    print(f'BACKUP: {backup}',flush=True)
    try:
        # Recheck all inputs before making any edits.
        for name,data in originals.items():
            if (main/name).read_bytes()!=data: raise RuntimeError(f'{name} changed during preflight')
        for name in changes.keys()-originals.keys():
            if (main/name).exists(): raise RuntimeError(f'{name} appeared during preflight')
    except Exception:
        raise
    touched=[]
    try:
        for name,data in changes.items():
            touched.append(name)
            (main/name).write_bytes(data)
    except Exception:
        for name in touched:
            if name in originals: (main/name).write_bytes(originals[name])
            else: (main/name).unlink(missing_ok=True)
        raise
    print('APPLY PASS: 6 existing files patched, 2 new files added')

if __name__=='__main__':
    try: run()
    except Exception as exc:
        print(f'ERROR: {exc}',file=sys.stderr); sys.exit(1)
