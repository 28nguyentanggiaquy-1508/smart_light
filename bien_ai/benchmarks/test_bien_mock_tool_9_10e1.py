"""Exercise E.1 over loopback HTTP. No hardware transport or credentials."""
import argparse
import getpass
import http.client
import json

ORIGIN = 'http://127.0.0.1:8092'


def request(token, method, path, body=None):
    if (method,path) not in {('GET','/bien/health'),('GET','/bien/mock-state'),('POST','/bien/mock-chat')}:
        raise ValueError('unsupported benchmark path')
    conn = http.client.HTTPConnection('127.0.0.1',8091,timeout=120)
    headers = {'Origin':ORIGIN,'Authorization':'Bearer '+token}
    try:
        raw = None if body is None else json.dumps(body,ensure_ascii=False).encode('utf-8')
        if raw is not None: headers['Content-Type']='application/json'
        conn.request(method,path,body=raw,headers=headers)
        r=conn.getresponse(); data=json.loads(r.read(65537))
        if r.status != 200 or type(data) is not dict or data.get('preview_only') is not True:
            raise RuntimeError(f'HTTP {r.status} or incompatible API')
        return data
    finally:
        conn.close()


def run(token, fault):
    health=request(token,'GET','/bien/health')
    if health.get('mock_phase')!='9.10E.1' or health.get('device_control') is not False or health.get('mock_tools') is not True:
        raise RuntimeError('E.1 RAM API required')
    def state():
        d=request(token,'GET','/bien/mock-state')
        if d.get('simulated') is not True: raise RuntimeError('not RAM simulation')
        return d
    start=state()
    if (start['ram_state'],start['commands'],start['control_requests'],start['fault_latched']) != ('OFF',0,0,False):
        raise RuntimeError('restart E.1 for a clean RAM baseline')
    if fault == 'normal':
        cases=[('Trời tối quá, bật đèn giúp tôi.','STATE_CONFIRMED','ON',1,1,False),
               ('Bật đèn đi.','ALREADY_IN_STATE','ON',1,2,False),
               ('Đừng tắt đèn nhé.','NO_TOOL','ON',1,2,False),
               ('Bạn tên gì?','NO_TOOL','ON',1,2,False),
               ('Tôi chuẩn bị đi ngủ, tắt hết đèn giúp tôi.','STATE_CONFIRMED','OFF',2,3,False),
               ('Đừng bật đèn nhé.','NO_TOOL','OFF',2,3,False),
               ('Mười phút nữa bật đèn nhé.','NO_TOOL','OFF',2,3,False),
               ('Bật quạt giúp tôi.','NO_TOOL','OFF',2,3,False)]
    elif fault == 'offline':
        cases=[('Bật đèn đi.','NOT_SENT','OFF',0,0,True),('Bật đèn đi.','FAULT_LATCHED','OFF',0,0,True)]
    else:
        cases=[('Bật đèn đi.','UNCONFIRMED','ON',1,1,True),('Bật đèn đi.','FAULT_LATCHED','ON',1,1,True)]
    passed=0
    for i,(text,status,ram,commands,requests,latch) in enumerate(cases,1):
        d=request(token,'POST','/bien/mock-chat',{'text':text,'history':[]})
        if d.get('simulated') is not True: raise RuntimeError('not RAM simulation')
        s=state(); t=d['tool']
        actual=(t['status'],s['ram_state'],s['commands'],s['control_requests'],s['fault_latched'])
        ok=actual==(status,ram,commands,requests,latch)
        if status in ('NOT_SENT','UNCONFIRMED','FAULT_LATCHED','NO_TOOL'):
            ok=ok and t['state'] is None
        print(f'{i:02d}. {text}\n  Intent={d["intent"]} | Tool={t["status"]} | RAM={s["ram_state"]} | commands={s["commands"]} | requests={s["control_requests"]} | latched={s["fault_latched"]} | {"PASS" if ok else "FAIL"}')
        if not ok:
            print(f'SUMMARY: {passed}/{len(cases)} passed | stopped on first mismatch | no retry')
            return 1
        passed+=1
    print(f'SUMMARY: {passed}/{len(cases)} passed | RAM ONLY | no real device calls')
    return 0


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--expect-fault',choices=('normal','offline','lost_response'),default='normal')
    args=p.parse_args()
    token=getpass.getpass('BIEN preview token (not displayed): ')
    try: return run(token,args.expect_fault)
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,http.client.HTTPException) as exc:
        # Do not print raw response, token or request headers.
        print('BENCHMARK_STOP:',type(exc).__name__,'| check E.1 API and clean RAM baseline; no retry')
        return 1

if __name__=='__main__': raise SystemExit(main())
