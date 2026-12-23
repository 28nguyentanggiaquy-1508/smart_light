"""Deterministic Gateway 4B adapter simulation. No network, no device commands."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.tools.gateway_adapter import GatewayAdapter, SimulatedGateway


def main():
    print('9.9C.3B.2 | SIMULATED GATEWAY CONTRACT | no network or real actuation')
    passed = total = 0
    g = SimulatedGateway(); a = GatewayAdapter(g)
    for target, expected, commands in [('ON','STATE_CONFIRMED',1),('ON','ALREADY_IN_STATE',1),('OFF','STATE_CONFIRMED',2)]:
        r = a.set_state(target)
        ok = r.status == expected and r.state == target and g.commands == commands
        total += 1; passed += ok
        print(f'{target}: {r.status} | RAM state={g.state} | commands={g.commands} | {"PASS" if ok else "FAIL"}')
    for fault, status, commands, requests in [('wrong_phase','NOT_SENT',0,0),('offline','NOT_SENT',0,0),('busy','UNCONFIRMED',0,1),('pre_sync_timeout','UNCONFIRMED',0,1),('lost_response','UNCONFIRMED',1,1),('bad_id','UNCONFIRMED',1,1),('wrong_state','UNCONFIRMED',1,1),('stale','UNCONFIRMED',1,1),('bad_boolean','UNCONFIRMED',1,1),('bad_requested','UNCONFIRMED',1,1)]:
        g = SimulatedGateway(fault); a = GatewayAdapter(g); r = a.set_state('ON')
        n = len(g.calls); blocked = a.set_state('OFF')
        ok = (r.status == status and r.state is None and g.commands == commands and g.control_requests == requests and blocked.status == 'FAULT_LATCHED' and len(g.calls) == n)
        total += 1; passed += ok
        print(f'{fault}: {r.status} | RAM state={g.state} | requests={g.control_requests} | commands={g.commands} | next={blocked.status} | {"PASS" if ok else "FAIL"}')
    print(f'SUMMARY: {passed}/{total} simulated cases passed | no real device calls')
    return 0 if passed == total else 1

if __name__ == '__main__': sys.exit(main())
