"""Guarded CORS patch for Smart Light 8G.1. No secrets read or modified."""
import argparse
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

CORS = r'''/* Exact browser origins. No wildcard, cookies, or credentialed CORS. */
static const char *allowed_origin(httpd_req_t *r)
{
    if (header_is(r,"Origin","https://192.168.4.1")) return "https://192.168.4.1";
    for (size_t i=0;i<sizeof(direct_browser_origins)/sizeof(direct_browser_origins[0]);++i) {
        if (header_is(r,"Origin",direct_browser_origins[i])) return direct_browser_origins[i];
    }
    return NULL;
}
static bool origin_ok(httpd_req_t *r)
{
    return !httpd_req_get_hdr_value_len(r,"Origin") || allowed_origin(r)!=NULL;
}
'''
OPTIONS = r'''static bool preflight_headers_ok(httpd_req_t *r)
{
    size_t len=httpd_req_get_hdr_value_len(r,"Access-Control-Request-Headers");
    if (!len) return true;
    char buf[256];
    if (len>=sizeof(buf) || httpd_req_get_hdr_value_str(r,"Access-Control-Request-Headers",buf,sizeof(buf))!=ESP_OK) return false;
    char *p=buf;
    while (*p) {
        while (*p==' ' || *p=='\t') ++p;
        char *start=p;
        while (*p && *p!=',') ++p;
        char *end=p;
        while (end>start && (end[-1]==' ' || end[-1]=='\t')) --end;
        size_t n=(size_t)(end-start);
        const char *names[]={"authorization","content-type","x-smartlight-direct","accept"};
        bool ok=false;
        for(size_t i=0;i<sizeof(names)/sizeof(names[0]);++i)
            if(strlen(names[i])==n && !strncasecmp(start,names[i],n)) ok=true;
        if(!ok) return false;
        if(*p==',') ++p;
    }
    return true;
}
static esp_err_t options_handler(httpd_req_t *r)
{
    if (!local_request(r) || !allowed_origin(r)) return reject(r);
    if (closing()) return unavailable(r);
    bool read_route=!strcmp(r->uri,"/api/direct/health") || !strcmp(r->uri,"/api/direct/state");
    const char *method=read_route ? "GET" : "POST";
    if(!header_is(r,"Access-Control-Request-Method",method) || !preflight_headers_ok(r)) return reject(r);
    if (httpd_resp_set_hdr(r,"Access-Control-Allow-Methods",method)!=ESP_OK ||
        httpd_resp_set_hdr(r,"Access-Control-Allow-Headers","Authorization, Content-Type, X-SmartLight-Direct, Accept")!=ESP_OK ||
        httpd_resp_set_hdr(r,"Access-Control-Max-Age","0")!=ESP_OK) return ESP_FAIL;
    return response(r,"204 No Content","text/plain", "");
}
'''

def once(s, old, new):
    if s.count(old)!=1:
        raise ValueError('Baseline mismatch at '+repr(old[:100]))
    return s.replace(old,new,1)

def patch(s):
    s=once(s,'#include <string.h>','#include <string.h>\n#include <strings.h>\n#include "direct_cors_config.h"')
    s=once(s,'static bool closing(void)', CORS+'static bool closing(void)')
    s=once(s,'    httpd_resp_set_status(r, status);','''    const char *origin=local_request(r) ? allowed_origin(r) : NULL;
    if (httpd_resp_set_hdr(r,"Vary","Origin")!=ESP_OK) return ESP_FAIL;
    if (origin && httpd_resp_set_hdr(r,"Access-Control-Allow-Origin",origin)!=ESP_OK) return ESP_FAIL;
    httpd_resp_set_status(r, status);''')
    s=once(s,'// API only. Browser cross-origin access is intentionally disabled in 8G.1.','// Direct API: exact origin allowlist, bearer token required for state and writes.')
    s=once(s,'(!httpd_req_get_hdr_value_len(r,"Origin") || header_is(r,"Origin","https://192.168.4.1"));','origin_ok(r);')
    s=once(s,'    if (!local_request(r)) return reject(r);','    if (!local_request(r) || !origin_ok(r)) return reject(r);')
    s=once(s,'''    // Same-origin requests may omit Origin; cross-origin custom headers require CORS,
    // which this server never enables. Reject any explicit foreign Origin.
    if (httpd_req_get_hdr_value_len(r,"Origin") && !header_is(r,"Origin","https://192.168.4.1")) return false;
''','')
    s=once(s,'static void on_wifi(',OPTIONS+'static void on_wifi(')
    s=once(s,'        {.uri="/api/direct/exit",.method=HTTP_POST,.handler=exit_handler},','''        {.uri="/api/direct/exit",.method=HTTP_POST,.handler=exit_handler},
        {.uri="/api/direct/health",.method=HTTP_OPTIONS,.handler=options_handler},
        {.uri="/api/direct/state",.method=HTTP_OPTIONS,.handler=options_handler},
        {.uri="/api/direct/control",.method=HTTP_OPTIONS,.handler=options_handler},
        {.uri="/api/direct/exit",.method=HTTP_OPTIONS,.handler=options_handler},''')
    s=once(s,'    ssl.httpd.max_uri_handlers=4;','    ssl.httpd.max_uri_handlers=8;\n    ssl.httpd.max_resp_headers=12;')
    return s

def origin_value(value):
    # Exact ASCII origin only, HTTPS or the explicit loopback dev endpoint.
    if value=='http://127.0.0.1:8090': return value
    if len(value)>78 or not re.fullmatch(r'https://[a-z0-9.-]+(?::[0-9]{1,5})?',value):
        raise ValueError('Expected exact HTTPS origin (no path, trailing slash, wildcard or credentials): '+value)
    u=urlsplit(value)
    if not u.hostname or u.port==0 or u.port==443 or u.hostname.startswith('.') or u.hostname.endswith('.'):
        raise ValueError('Invalid/noncanonical origin: '+value)
    return value

def main():
    p=argparse.ArgumentParser(); p.add_argument('--root',type=Path,required=True); p.add_argument('--origin',action='append',required=True); p.add_argument('--apply',action='store_true'); a=p.parse_args()
    try:
        origins=list(dict.fromkeys(origin_value(x) for x in a.origin))
        if len(origins)>5: raise ValueError('Maximum five origins')
        d=a.root/'firmware-esp32c3'/'main'; src=d/'softap_direct.c'; hdr=d/'direct_cors_config.h'
        if hdr.exists(): raise ValueError('Existing Direct CORS config; refusing overwrite')
        original=src.read_text(encoding='utf-8'); modified=patch(original)
        config='#pragma once\nstatic const char *const direct_browser_origins[] = {\n'+''.join('    "'+o+'",\n' for o in origins)+'};\n'
        print('MODIFY softap_direct.c\nADD direct_cors_config.h')
        for o in origins: print('ALLOW '+o)
        if not a.apply: print('DRY RUN PASS: no files modified'); return
        backup=Path(tempfile.mkdtemp(prefix='SmartLight_8G3_backup_')); shutil.copy2(src,backup/src.name); print('BACKUP:',backup)
        try:
            hdr.write_text(config,encoding='ascii'); src.write_text(modified,encoding='utf-8')
        except BaseException:
            shutil.copy2(backup/src.name,src); hdr.unlink(missing_ok=True); raise
        print('APPLY PASS')
    except (OSError,ValueError) as e:
        p.exit(1,'STOP: '+str(e)+'\n')
if __name__=='__main__': main()
