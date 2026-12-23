"""9.10G: non-actuating F.5 LAN smoke check. No external network probe.
Use only while other clients are idle. No tokens or audio saved or printed.
"""
import argparse
import base64
import getpass
import io
import ipaddress
import json
import math
import ssl
import sys
import time
import unittest
import wave
from urllib.error import HTTPError
from urllib.request import (Request, build_opener, ProxyHandler, HTTPSHandler,
                            HTTPRedirectHandler)

NETS = tuple(ipaddress.IPv4Network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
GETS = {'/bien/health','/bien/mock-state','/bien/device-state'}
POSTS = {'/bien/chat','/bien/tts','/bien/transcribe','/bien/wake'}
LIMIT = 5 * 1024 * 1024


def require(ok, name):
    if not ok:
        raise ValueError(name)


def origin(ip):
    address = ipaddress.IPv4Address(ip)
    require(any(address in n for n in NETS), 'Private LAN IPv4 required')
    return f'https://{address}:8443'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Client:
    def __init__(self, ip, ca, token):
        self.base = origin(ip)
        require(token.isascii() and 32 <= len(token) <= 256 and all(33 <= ord(c) <= 126 for c in token), 'Invalid token format')
        self.token = token
        self.opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context(cafile=ca)), NoRedirect())

    def request(self, path, body=None, auth=True):
        require(path in (GETS if body is None else POSTS), 'Route not allowed')
        # Fixed payloads are supplied only by the smoke sequence below.
        headers = {'Accept':'application/json','Origin':self.base,'Cache-Control':'no-cache'}
        if auth: headers['Authorization'] = 'Bearer ' + self.token
        if isinstance(body, dict):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        elif body is not None:
            headers['Content-Type'] = 'application/octet-stream'
        req = Request(self.base + path, data=body, headers=headers, method='GET' if body is None else 'POST')
        try:
            res = self.opener.open(req, timeout=90)
        except HTTPError as e:
            res = e
        with res:
            require((res.headers.get('Content-Type') or '').split(';')[0].strip().lower() == 'application/json', 'Expected JSON from ' + path)
            require('no-store' in (res.headers.get('Cache-Control') or '').lower(), 'Missing no-store: ' + path)
            raw = res.read(LIMIT+1)
            require(len(raw) <= LIMIT, 'Oversize response')
            data = json.loads(raw)
            require(type(data) is dict, 'Invalid JSON object')
            return res.status, data


def health(d):
    return (d.get('status') == 'ok' and d.get('phase') == '9.10F.5'
            and all(d.get(k) is True for k in ('preview_only','audio','tts','wake','context','mock_tools','device_read_only'))
            and d.get('device_control') is False)


def mock(d):
    require(d.get('preview_only') is True and d.get('simulated') is True and d.get('ram_state') in ('ON','OFF'), 'Invalid mock state')
    require(all(type(d.get(k)) is int and d[k] >= 0 for k in ('commands','control_requests')), 'Invalid mock counts')
    require(type(d.get('fault_latched')) is bool, 'Invalid mock fault')
    return tuple(d[k] for k in ('ram_state','commands','control_requests','fault_latched'))


def device(d):
    require(d.get('read_only') is True and d.get('device_control') is False and d.get('preview_only') is True, 'Not read-only')
    if d.get('status') == 'UNKNOWN':
        require(d.get('state') is None, 'Unknown contains state')
        return 'UNKNOWN'
    age = d.get('state_age_seconds')
    require(d.get('status') == 'READ_CONFIRMED' and d.get('state') in ('ON','OFF') and d.get('state_source') in ('live_publish','sync_response') and type(age) in (int,float) and math.isfinite(age) and 0 <= age <= 12, 'Unconfirmed device read')
    return d['state']


def wav_seconds(d):
    require(d.get('preview_only') is True, 'TTS not preview')
    raw = base64.b64decode(d['wav_base64'], validate=True)
    require(44 <= len(raw) <= 3*1024*1024, 'Invalid WAV size')
    with wave.open(io.BytesIO(raw),'rb') as f:
        require(f.getnchannels() == 1 and f.getsampwidth() == 2 and 8000 <= f.getframerate() <= 48000 and 0 < f.getnframes() <= 60*f.getframerate(), 'Invalid WAV format')
        require(len(f.readframes(f.getnframes())) == 2*f.getnframes(), 'Truncated WAV')
        return f.getnframes()/f.getframerate()


def run(c, output=print):
    def get(path, body=None, expected=200, auth=True):
        s,d = c.request(path,body,auth)
        require(s == expected, f'{path}: HTTP {s}, expected {expected}')
        return d
    get('/bien/health',expected=401,auth=False)
    require(health(get('/bien/health')), 'F.5 health mismatch')
    output('PASS | F.5 health and token gate')
    before = mock(get('/bien/mock-state'))
    require(not before[3], 'Mock fault latched; inspect before testing')
    start=time.monotonic()
    d=get('/bien/chat',{'text':'Bạn tên gì?'})
    require(d.get('preview_only') is True and d.get('route') == 'local_fact' and 'biển' in d.get('reply','').casefold(), 'Identity mismatch')
    output(f'PASS | local_fact | {time.monotonic()-start:.2f}s')
    start=time.monotonic()
    d=get('/bien/chat',{'text':'MQTT là gì?'})
    require(d.get('preview_only') is True and d.get('route') == 'llm' and isinstance(d.get('reply'),str) and bool(d['reply'].strip()), 'LLM response mismatch')
    output(f'PASS | llm route (not factual accuracy) | {time.monotonic()-start:.2f}s')
    duration=wav_seconds(get('/bien/tts',{'text':'Tôi tên là Biển.'}))
    output(f'PASS | valid Piper WAV | duration={duration:.2f}s')
    d=get('/bien/transcribe',bytes(192000),expected=422)
    require(d.get('error') == 'no_speech','Silence not rejected')
    d=get('/bien/wake',bytes(192000))
    require(d.get('wake_detected') is False,'Silence woke session')
    output('PASS | synthetic silence rejected; no wake')
    state=device(get('/bien/device-state'))
    output('READ_ONLY | controller state=' + state)
    after=mock(get('/bien/mock-state'))
    require(before == after, 'Mock state/count changed; other client activity or unexpected behavior')
    output('PASS | mock state and counters unchanged')
    if state == 'UNKNOWN':
        output('PARTIAL | LAN API passed; device freshness not confirmed')
        return 2
    output('LAN_SMOKE_PASS | no real or mock control requests | Internet isolation NOT verified by script')
    return 0


class Fixture:
    def __init__(self): self.changed=False; self.unknown=False; self.bad_health=False; self.bad_wake=False
    def request(self,path,body=None,auth=True):
        if not auth: return 401, {'error':'unauthorized'}
        if path == '/bien/health': return 200, dict(status='ok',phase='9.10F.5', preview_only=True,audio=True,tts=True,wake=True,context=True,mock_tools=True,device_read_only=True,device_control=self.bad_health)
        if path == '/bien/mock-state': return 200, dict(preview_only=True,simulated=True,ram_state='OFF',commands=int(self.changed),control_requests=0,fault_latched=False)
        if path == '/bien/chat': return 200, dict(preview_only=True,route='local_fact' if body['text']=='Bạn tên gì?' else 'llm',reply='Tôi tên là Biển.')
        if path == '/bien/transcribe': return 422, {'error':'no_speech'}
        if path == '/bien/wake': return 200, {'wake_detected':self.bad_wake}
        if path == '/bien/device-state': return 200, dict(preview_only=True,read_only=True,device_control=False,status='UNKNOWN' if self.unknown else 'READ_CONFIRMED',state=None if self.unknown else 'OFF',state_source='live_publish',state_age_seconds=.5)
        b=io.BytesIO()
        with wave.open(b,'wb') as f:
            f.setparams((1,2,22050,0,'NONE','not compressed')); f.writeframes(bytes(44100))
        return 200, dict(preview_only=True,wav_base64=base64.b64encode(b.getvalue()).decode())

class Checks(unittest.TestCase):
    def test_good(self): self.assertEqual(run(Fixture(),lambda _:None),0)
    def test_unknown(self):
        f=Fixture();f.unknown=True;self.assertEqual(run(f,lambda _:None),2)
    def test_control_enabled(self):
        f=Fixture();f.bad_health=True
        with self.assertRaisesRegex(ValueError,'health'): run(f,lambda _:None)
    def test_wake_false_positive(self):
        f=Fixture();f.bad_wake=True
        with self.assertRaisesRegex(ValueError,'woke'): run(f,lambda _:None)
    def test_changed_mock(self):
        f=Fixture()
        def emit(s):
            if s.startswith('READ_ONLY'): f.changed=True
        with self.assertRaisesRegex(ValueError,'changed'): run(f,emit)
    def test_public_ip(self):
        with self.assertRaises(ValueError): origin('8.8.8.8')
    def test_bad_wav(self):
        with self.assertRaises(ValueError): wav_seconds({'preview_only':True,'wav_base64':'AAAA'})
    def test_stale(self):
        with self.assertRaises(ValueError): device(dict(preview_only=True,read_only=True,device_control=False,status='READ_CONFIRMED',state='ON',state_source='live_publish',state_age_seconds=13))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--lan-ip');p.add_argument('--ca');p.add_argument('--self-test',action='store_true')
    a=p.parse_args()
    if a.self_test: return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Checks)).wasSuccessful() else 1
    if not a.lan_ip or not a.ca: p.error('--lan-ip and --ca required')
    try:
        origin(a.lan_ip)
        token=getpass.getpass('BIEN LAN token (not displayed): ')
        return run(Client(a.lan_ip,a.ca,token))
    except (ValueError,OSError,KeyError,TypeError,AttributeError,EOFError,wave.Error) as e:
        print('STOP:',str(e),file=sys.stderr);return 1
    except KeyboardInterrupt:
        print('CANCELLED');return 1
if __name__=='__main__': sys.exit(main())
