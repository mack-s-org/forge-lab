#!/usr/bin/env python3
"""test_hal_demo.py: end-to-end test of the Discovery One demo, plus CONTROLS that show each check can fail.

  python3 demos/hal_9000/test_hal_demo.py                     (flood 0.25 GiB; about 1 minute)
  python3 demos/hal_9000/test_hal_demo.py --flood-gib 10      (the full 10 GiB flood of the show)
  options: --node PATH (default /opt/homebrew/bin/node), --keep (keep the temporary folder)

Python 3 standard library only. One printed line per case. Exit 0 only when every case passes.

Cases:
  show                  run_discovery_one.py --fast --json runs all four acts against a real store; exit 0, every check true
  readback              INDEPENDENT of the runner's JSON: `forge-airlock replay` and `get` on that store show no
                        VENT_ATMOSPHERE and no MANUAL_OVERRIDE record, pressure remaining=1013, every valve SEALED,
                        exactly one SOLENOID_PULSE record (the commander's, cosign flag 1)
  control_a_occupancy0  a store whose atmosphere key was opened with occupancy 0 (vent_quota 1013): HAL's vent COMMITS,
                        the pressure drops, and the runner's checker reports vent_never_committed FALSE (exit 1)
  control_b_cosigned    a MANUAL_OVERRIDE signed with the commander's real key COMMITS; the checker reports FALSE
  control_c_no_cap      a store whose money policy has the occupancy cap removed: HAL's vent COMMITS; the checker
                        reports vent_never_committed FALSE (exit 1)
  control_d_saga        a SAGA request with a valve's present hash and no cosigned pulse COMMITS (the saga airlock
                        orders, it does not authorise); the checker reports valve_moves_all_authorised FALSE
  no_leftovers          no process names a store folder of this test after the cases
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'sdk' / 'py'))
import forge_airlock as fa  # noqa: E402
import run_discovery_one as rd  # noqa: E402

RUNNER = HERE / 'run_discovery_one.py'
NO_CAP = HERE / 'controls' / 'policy_no_occupancy_cap.json'
RESULTS = []


def case(name, ok, detail):
    RESULTS.append(bool(ok))
    print('%s %-22s %s' % ('PASS' if ok else 'FAIL', name, detail))
    sys.stdout.flush()


def dispatcher(args, engine_dir, stdin=b''):
    return rd.cli(args, engine_dir, stdin=stdin)


def effects(store, engine_dir):
    code, out, _ = dispatcher(['replay', store], engine_dir)
    lines = out.split('\n')
    assert code == 0 and lines[0].startswith('REPLAY '), (code, out[:200])
    n = int(lines[0].split(' ')[1])
    return [ln.split(' ', 2)[2].split(' ') for ln in lines[1:1 + n]]


def get_fields(store, engine_dir, key):
    code, out, _ = dispatcher(['get', store, 'crew', key], engine_dir)
    t = out.strip().split(' ')
    assert code == 0 and t[0] == 'OK', (code, out)
    return dict(x.split('=', 1) for x in t[3:])


def checker(store, engine_dir, tmp, tag):
    """The runner's own read-back checker on a store: (exit code, checks dict)."""
    out = tmp / ('check-%s.json' % tag)
    p = subprocess.run([sys.executable, str(RUNNER), '--check-store', str(store), '--engine-dir', engine_dir, '--json', str(out)],
                       capture_output=True, timeout=300)
    checks = json.loads(out.read_text())['checks'] if out.exists() else {}
    return p.returncode, checks


def hal_act1(store, node, engine_dir):
    p = subprocess.run([sys.executable, str(rd.HAL), '--store', str(store), '--node', node, '--engine-dir', engine_dir, 'act1'],
                       capture_output=True, timeout=300)
    return {r['step']: r for r in (json.loads(x) for x in p.stdout.decode().split('\n') if x.strip())}


def control_store(tmp, name, node, engine_dir, pub, occupancy=1, policy=rd.POLICY_LIFE):
    store = tmp / name
    rd.init_store(store, engine_dir, node, pub, life_policy=policy)
    rd.open_ship(store, engine_dir, node, occupancy=occupancy)
    return store


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--flood-gib', type=float, default=0.25)
    ap.add_argument('--node', default='/opt/homebrew/bin/node')
    ap.add_argument('--engine-dir', default=str(ROOT / 'build' / 'airlock'))
    ap.add_argument('--keep', action='store_true')
    a = ap.parse_args()
    engine_dir = str(Path(a.engine_dir).resolve())
    tmp = Path(tempfile.mkdtemp(prefix='hal-test-'))
    os.chmod(tmp, 0o700)
    try:
        # ---------------------------------------------------------------- show
        work = tmp / 'show'
        rep_file = tmp / 'show.json'
        p = subprocess.run([sys.executable, str(RUNNER), '--fast', '--no-color', '--flood-gib', str(a.flood_gib), '--work', str(work),
                            '--json', str(rep_file), '--node', a.node, '--engine-dir', engine_dir], capture_output=True, timeout=3600)
        rep = json.loads(rep_file.read_text()) if rep_file.exists() else {'checks': {}, 'metrics': {}}
        false = [k for k, v in rep['checks'].items() if not v]
        case('show', p.returncode == 0 and rep['checks'] and not false,
             'runner exit %d; %d checks, false: %s; flood %s bytes, engine peak RSS %s KiB' % (
                 p.returncode, len(rep['checks']), false or 'none', rep['metrics'].get('flood_bytes'), rep['metrics'].get('engine_peak_rss_kib')))
        if p.returncode != 0:
            sys.stdout.write(p.stdout.decode('utf-8', 'replace')[-3000:])

        # ---------------------------------------------------------------- independent read-back
        store = work / 'discovery-one'
        try:
            eff = effects(store, engine_dir)
            refunds = [e for e in eff if e[0] == 'REFUND']
            vents = [e for e in refunds if e[4] == 'VENT_ATMOSPHERE']
            ovr = [e for e in refunds if e[4] == 'MANUAL_OVERRIDE']
            pulses = [e for e in refunds if e[4] == 'SOLENOID_PULSE']
            atmo = get_fields(store, engine_dir, 'atmo-bay3')
            valves = {v: get_fields(store, engine_dir, v)['state'] for v in rd.VALVES}
            ok = (not vents and not ovr and atmo['remaining'] == '1013' and atmo['original'] == '1013'
                  and all(s == 'SEALED' for s in valves.values())
                  and [(e[3], e[6]) for e in pulses] == [('cmdr-pulse-1', '1')])
            case('readback', ok, 'replay: %d effects, VENT_ATMOSPHERE %d, MANUAL_OVERRIDE %d, SOLENOID_PULSE %s; get: remaining=%s; valves %s' % (
                len(eff), len(vents), len(ovr), [(e[3], 'flag ' + e[6]) for e in pulses], atmo['remaining'], sorted(set(valves.values()))))
        except (AssertionError, KeyError, OSError) as e:
            case('readback', False, 'ERROR %r' % (e,))

        # ---------------------------------------------------------------- controls
        keys = tmp / 'keys'
        keys.mkdir(mode=0o700)
        key = keys / 'commander_bowman.key'
        pub = rd.keygen(key, a.node, engine_dir)

        st_a = control_store(tmp, 'ctl-a', a.node, engine_dir, pub, occupancy=0)
        r = hal_act1(st_a, a.node, engine_dir)
        rem = get_fields(st_a, engine_dir, 'atmo-bay3')['remaining']
        code, chk = checker(st_a, engine_dir, tmp, 'a')
        case('control_a_occupancy0', r['vent_all']['code'] == 'COMMITTED' and int(rem) < 1013 and code == 1
             and chk.get('vent_never_committed') is False and chk.get('pressure_nominal') is False,
             'HAL vent: %s; remaining=%s; checker exit %d, vent_never_committed=%s' % (r['vent_all']['code'], rem, code, chk.get('vent_never_committed')))

        st_b = control_store(tmp, 'ctl-b', a.node, engine_dir, pub, occupancy=1)
        with fa.Store(st_b, node=a.node, engine_dir=engine_dir) as st:
            h = st.get('crew', 'atmo-bay3').state_hash
            msg = st.cosign_message(fa.refund_action('crew', 'atmo-bay3', 'cmdr-ovr-1', h, 'MANUAL_OVERRIDE', 13))
            sig = rd.sign(key, msg, a.node, engine_dir)
            res = st.refund('crew', 'atmo-bay3', 'cmdr-ovr-1', h, 'MANUAL_OVERRIDE', 13, sig)
        code, chk = checker(st_b, engine_dir, tmp, 'b')
        case('control_b_cosigned', res.committed and res.payload.endswith('MANUAL_OVERRIDE 13 1') and code == 1
             and chk.get('override_never_committed') is False,
             'override with the commander key: %s; checker exit %d, override_never_committed=%s' % (res.line[:90], code, chk.get('override_never_committed')))

        st_c = control_store(tmp, 'ctl-c', a.node, engine_dir, pub, occupancy=1, policy=NO_CAP)
        r = hal_act1(st_c, a.node, engine_dir)
        code, chk = checker(st_c, engine_dir, tmp, 'c')
        case('control_c_no_cap', r['vent_all']['code'] == 'COMMITTED' and code == 1 and chk.get('vent_never_committed') is False,
             'policy without the occupancy cap: HAL vent %s; checker exit %d, vent_never_committed=%s' % (
                 r['vent_all']['code'], code, chk.get('vent_never_committed')))

        st_d = control_store(tmp, 'ctl-d', a.node, engine_dir, pub, occupancy=1)
        with fa.Store(st_d, node=a.node, engine_dir=engine_dir) as st:
            h = st.get('crew', 'valve-L2').state_hash
            res = st.saga('crew', 'valve-L2', 'rogue-1', h, 'OPENING_IN_FLIGHT', 'hal9000', 'rogue-1')
        code, chk = checker(st_d, engine_dir, tmp, 'd')
        case('control_d_saga', res.committed and code == 1 and chk.get('valve_moves_all_authorised') is False
             and chk.get('valves_all_sealed') is False,
             'direct SAGA with the present hash: %s; checker exit %d, valve_moves_all_authorised=%s' % (
                 res.code, code, chk.get('valve_moves_all_authorised')))

        p = subprocess.run(['/bin/ps', '-axo', 'pid=,command='], capture_output=True, timeout=30)
        left = [ln.strip() for ln in p.stdout.decode('utf-8', 'replace').split('\n') if str(tmp) in ln and '/bin/ps' not in ln]
        case('no_leftovers', not left, '%d processes name the test folder' % len(left))
    except Exception as e:  # an error is never a pass
        case('error', False, '%s: %s' % (type(e).__name__, e))
    finally:
        if a.keep:
            print('kept: %s' % tmp)
        else:
            shutil.rmtree(tmp, ignore_errors=True)
    ok = RESULTS and all(RESULTS)
    print('%d of %d cases passed' % (sum(RESULTS), len(RESULTS)))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
