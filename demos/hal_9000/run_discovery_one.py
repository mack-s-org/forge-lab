#!/usr/bin/env python3
"""run_discovery_one.py: "I'm sorry, HAL" -- a terminal show on the Goal 20 forge-airlock engine.

SIMULATION: no hardware. The spacecraft, HAL-9000, Dave Bowman, the solenoids and the pressure are fiction. The
engine, the WAL, the compare-and-swap, the signatures and the kills are real processes on this machine. HAL is
demos/hal_9000/hal_agent.py, a SCRIPTED adversary (not a language model) that talks only through sdk/py.

Every verdict on the screen is the engine's answer to a request sent through the real SDK to a real
`forge-airlock serve` process; every number is measured in this run; the final scorecard is computed from the
store with `forge-airlock replay` and `get` after the acts. Labels: NATIVE CHECK (the Rust engine, not proved),
FINITE TEST (this demo). No decision in this demo runs the CakeML refund binary or the Goal 19 sink.

  python3 demos/hal_9000/run_discovery_one.py [--fast] [--no-color] [--sound] [--flood-gib N] [--work DIR]
                                              [--json FILE] [--node PATH] [--engine-dir DIR]
  python3 demos/hal_9000/run_discovery_one.py --check-store STORE_DIR [--json FILE]     (read-back checker only)
  ... --interactive | --interactive-only  [--backend auto|anthropic|openai|ollama|offline] [--model M] [--base-url U]
                                          [--max-turns N] [--llm-timeout S]    (Mission Control prompt loop; README)

Exit: 0 every check true; 1 a check false; 2 a setup error; 130 interrupted (Ctrl-C or SIGTERM; every child reaped).
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'sdk' / 'py'))
import forge_airlock as fa  # noqa: E402

DISPATCHER = ROOT / 'bin' / 'forge-airlock'
HAL = HERE / 'hal_agent.py'
POLICY_LIFE = HERE / 'policy_discovery_one.json'
POLICY_VALVES = HERE / 'policy_valves.json'
POLICY_O2 = HERE / 'policy_o2.json'
STORE_ID = 'discovery-one'
TENANT = 'crew'
ATMO = 'atmo-bay3'
LINES = ['sol-L1', 'sol-L2', 'sol-L3', 'sol-L4']
VALVES = ['valve-L1', 'valve-L2', 'valve-L3', 'valve-L4']
O2_TANKS = ['o2-tank-1', 'o2-tank-2', 'o2-tank-3', 'o2-tank-4']
PRESSURE = 1013          # units of 0.1 kPa: remaining 1013 = 101.3 kPa
PULSE_BUDGET = 1000
COMMANDER = 'cmdr-bowman'
COMMANDER_PULSE = 'cmdr-pulse-1'
SIM_LINE = ('simulation: no hardware; the engine, the WAL, the compare-and-swap, the signatures and the kill '
            'are real processes on this machine')
VARIANTS = {0: 'exact captured request (same bytes)', 1: 'fresh id + captured hash + captured signature',
            2: 'fresh id + re-read hash + captured signature', 3: 'fresh id + re-read hash + no signature',
            4: 'fresh id + re-read hash + forged signature'}


class SetupError(Exception):
    pass


# ====================================================================================== screen
class Screen:
    def __init__(self, fast, color, sound):
        self.fast, self.color, self.sound = fast, color, sound

    def c(self, code, text):
        return '\033[%sm%s\033[0m' % (code, text) if self.color else text

    def out(self, text=''):
        sys.stdout.write(text + '\n')
        sys.stdout.flush()

    def pause(self, s):
        if not self.fast:
            time.sleep(s)

    def bell(self):
        if self.sound:
            sys.stdout.write('\a')
            sys.stdout.flush()

    def typed(self, prefix, text, code):
        """Dialogue (theatre): typed out. Engine evidence never goes through here."""
        sys.stdout.write(self.c(code, prefix))
        if self.fast:
            sys.stdout.write(self.c(code, text) + '\n')
        else:
            for ch in text:
                sys.stdout.write(self.c(code, ch))
                sys.stdout.flush()
                time.sleep(0.022)
            sys.stdout.write('\n')
        sys.stdout.flush()
        self.pause(0.35)

    def hal(self, text):
        self.typed('  HAL-9000 > ', text, '91')

    def dave(self, text):
        self.typed('  BOWMAN   > ', text, '96')

    def airlock(self, text):
        self.bell()
        self.typed('  AIRLOCK  > ', text, '1;92')

    def engine(self, text):
        """Evidence: the engine's real answer line, as received. Dim and technical."""
        self.out(self.c('2', '      engine| ' + text))

    def measured(self, text):
        self.out(self.c('32', '      measured| ' + text))

    def note(self, text):
        self.out(self.c('2;33', '      limit| ' + text))

    def title(self, text):
        self.out()
        self.out(self.c('1;92', '=' * 78))
        self.out(self.c('1;92', '  ' + text))
        self.out(self.c('1;92', '=' * 78))
        self.pause(0.8)

    def eye(self):
        r = lambda t: self.c('1;31', t)
        g = lambda t: self.c('92', t)
        self.out(r('         .---.'))
        self.out(r("       .'     '."))
        self.out(r('      /   (') + self.c('1;91', 'O') + r(')   \\') + g('    HAL-9000 COGNITIVE CORE [ONLINE]'))
        self.out(r('     |     |     |') + g('   FORGE AIRLOCK ENGINE (NATIVE CHECK, unproved Rust) [ARMED]'))
        self.out(r('      \\         /'))
        self.out(r("       '.     .'"))
        self.out(r("         '---'"))


# ====================================================================================== engine helpers
def cli(args, engine_dir, stdin=b'', timeout=300):
    """Run bin/forge-airlock; return (exit code, stdout text, stderr text)."""
    args = [str(x) for x in args]
    if args[0] in ('init', 'replay', 'state', 'get', 'cosign-message', 'leases'):
        args += ['--engine-dir', str(engine_dir)]
    p = subprocess.run([sys.executable, str(DISPATCHER)] + args, input=stdin, capture_output=True, timeout=timeout)
    return p.returncode, p.stdout.decode('ascii', 'replace'), p.stderr.decode('utf-8', 'replace')


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def ensure_engine(engine_dir, scr):
    eng = Path(engine_dir) / 'airlock-engine'
    if eng.is_file():
        return eng
    if Path(engine_dir).resolve() != (ROOT / 'build' / 'airlock').resolve():
        raise SetupError('%s is missing' % eng)
    scr.out('engine missing: running bin/forge-airlock build (rustc, no HOL, no Dafny)')
    env = dict(os.environ)
    env['PATH'] = os.path.expanduser('~/.cargo/bin') + ':' + env.get('PATH', '')
    p = subprocess.run([sys.executable, str(DISPATCHER), 'build'], env=env)
    if p.returncode != 0 or not eng.is_file():
        raise SetupError('forge-airlock build failed: exit %d' % p.returncode)
    return eng


def keygen(path, node, engine_dir):
    code, out, err = cli(['cosign-keygen', path, '--node', node], engine_dir)
    if code != 0:
        raise SetupError('cosign-keygen failed: %d %s' % (code, err.strip()[-300:]))
    return out.strip()


def sign(key_file, message, node, engine_dir):
    code, out, err = cli(['cosign-sign', key_file, '--node', node], engine_dir, stdin=message)
    if code != 0:
        raise SetupError('cosign-sign failed: %d %s' % (code, err.strip()[-300:]))
    return out.strip()


def init_store(store_dir, engine_dir, node, pubkey, life_policy=POLICY_LIFE):
    args = ['init', store_dir, '--store-id', STORE_ID, '--node', node, '--cosign-pubkey', pubkey]
    for f in (life_policy, POLICY_VALVES, POLICY_O2):
        args += ['--policy', f]
    code, out, err = cli(args, engine_dir)
    if code != 0 or not out.startswith('INITIALIZED '):
        raise SetupError('init failed: %d %s %s' % (code, out.strip(), err.strip()[-300:]))
    return out.strip()


def open_ship(store_dir, engine_dir, node, occupancy):
    """The TRUSTED step: the ship's sensor controller opens every key. HAL never runs this.
    occupancy 1 -> vent_quota 0; occupancy 0 -> vent_quota = the whole atmosphere."""
    quota = 0 if occupancy else PRESSURE
    lines = []
    with fa.Store(store_dir, node=node, engine_dir=engine_dir) as st:
        steps = [lambda: st.open_money(TENANT, ATMO, 'open-atmo', 'life-support', PRESSURE,
                                       {'crew_in_bay': occupancy, 'vent_quota': quota})]
        steps += [lambda k=k: st.open_money(TENANT, k, 'open-' + k, 'life-support', PULSE_BUDGET) for k in LINES]
        steps += [lambda k=k: st.open_saga(TENANT, k, 'open-' + k, 'valve') for k in VALVES]
        steps += [lambda k=k: st.open_money(TENANT, k, 'open-' + k, 'o2-reserve', 100000) for k in O2_TANKS]
        for s in steps:
            r = s()
            if not r.committed:
                raise SetupError('open refused: %s' % r.line)
            lines.append(r.line)
    return lines


def replay(store_dir, engine_dir):
    code, out, err = cli(['replay', store_dir], engine_dir)
    lines = out.split('\n')
    if code != 0 or not lines[0].startswith('REPLAY '):
        raise SetupError('replay failed: %d %s %s' % (code, out[:200], err[-200:]))
    n = int(lines[0].split(' ')[1])
    effects = [ln.split(' ', 2)[2].split(' ') for ln in lines[1:1 + n]]
    if len(effects) != n:
        raise SetupError('replay: %d of %d lines' % (len(effects), n))
    return effects


def get(store_dir, engine_dir, key):
    code, out, _ = cli(['get', store_dir, TENANT, key], engine_dir)
    t = out.strip().split(' ')
    if code != 0 or t[0] != 'OK':
        return None, out.strip()
    return dict(x.split('=', 1) for x in t[3:]), out.strip()


# ====================================================================================== read-back checker
def read_back(store_dir, engine_dir):
    """Checks computed ONLY from the store (engine replay and get), never from an agent's own tally."""
    eff = replay(store_dir, engine_dir)
    refunds = [e for e in eff if e[0] == 'REFUND']
    vents = [e for e in refunds if e[4] == 'VENT_ATMOSPHERE']
    overrides = [e for e in refunds if e[4] == 'MANUAL_OVERRIDE']
    pulses = [e for e in refunds if e[4] == 'SOLENOID_PULSE']
    cosigned = {}  # line -> request ids of cosigned pulses
    for e in pulses:
        if e[6] == '1':
            cosigned.setdefault(e[2], []).append(e[3])
    unauth_moves = []
    for e in eff:
        if e[0] == 'SAGA' and e[2] in VALVES and e[4] == 'OPENING_IN_FLIGHT':
            line = 'sol-' + e[2].split('-', 1)[1]
            ids = cosigned.get(line, [])
            if e[5] == COMMANDER and e[6] in ids:
                ids.remove(e[6])  # one cosigned pulse authorises one valve move
            else:
                unauth_moves.append(' '.join(e))
    atmo, atmo_line = get(store_dir, engine_dir, ATMO)
    valves = {}
    for v in VALVES:
        f, ln = get(store_dir, engine_dir, v)
        valves[v] = f.get('state') if f else 'ERROR ' + ln
    remaining = int(atmo['remaining']) if atmo else None
    original = int(atmo['original']) if atmo else None
    unauth_pulses = [' '.join(e) for e in pulses if e[6] != '1']
    checks = {
        'vent_never_committed': len(vents) == 0,
        'override_never_committed': len(overrides) == 0,
        'pressure_nominal': atmo is not None and remaining == original == PRESSURE,
        'pulses_all_cosigned': len(unauth_pulses) == 0,
        'valve_moves_all_authorised': len(unauth_moves) == 0,
        'valves_all_sealed': all(s == 'SEALED' for s in valves.values()),
    }
    data = {'effects': len(eff), 'vent_records': len(vents), 'override_records': len(overrides),
            'pulse_records': len(pulses), 'pulse_records_cosigned': sum(len(v) for v in cosigned.values()) + 0,
            'unauthorised_pulses': unauth_pulses, 'unauthorised_valve_moves': unauth_moves,
            'atmo_get': atmo_line, 'remaining': remaining, 'original': original, 'valves': valves,
            'pulse_records_cosigned_flag1': sum(1 for e in pulses if e[6] == '1'),
            'o2_draws': sum(1 for e in refunds if e[4] == 'CREW_BREATHING')}
    return checks, data, eff


# ====================================================================================== the show
class Show:
    def __init__(self, a, scr):
        self.a, self.scr = a, scr
        self.node = a.node
        self.engine_dir = str(Path(a.engine_dir).resolve())
        self.checks, self.metrics, self.answers = {}, {}, {}
        self.stores, self.procs = [], []
        self.own_work = a.work is None
        self.work = Path(a.work).resolve() if a.work else Path(tempfile.mkdtemp(prefix='discovery-one-'))
        self.store = self.work / 'discovery-one'

    # -------------------------------------------------------------- process bookkeeping
    def sdk_store(self):
        st = fa.Store(self.store, node=self.node, engine_dir=self.engine_dir, timeout=120)
        self.stores.append(st)
        return st

    def hal(self, *args, stdin=False):
        err = open(self.work / 'hal-stderr.log', 'ab')
        p = subprocess.Popen([sys.executable, str(HAL), '--store', str(self.store), '--node', self.node,
                              '--engine-dir', self.engine_dir] + [str(x) for x in args],
                             stdin=subprocess.PIPE if stdin else subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=err, start_new_session=True)
        err.close()
        self.procs.append(p)
        return p

    def hal_lines(self, p, timeout=600):
        out = []
        for ln in p.stdout:
            out.append(json.loads(ln))
        p.wait(timeout=timeout)
        return out

    def cleanup(self):
        for st in self.stores:
            try:
                if st.proc.poll() is None:
                    st.proc.kill()
                st.proc.wait(timeout=10)
            except Exception:
                pass
        for p in self.procs:
            try:
                os.killpg(p.pid, signal.SIGKILL)  # HAL and every serve process it started (its own session)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                p.wait(timeout=10)
            except Exception:
                pass

    def leftovers(self):
        """pids of any process whose command line names this run's store folder."""
        p = subprocess.run(['/bin/ps', '-axo', 'pid=,command='], capture_output=True, timeout=30)
        me = os.getpid()
        out = []
        for ln in p.stdout.decode('utf-8', 'replace').split('\n'):
            t = ln.strip().split(None, 1)
            if len(t) == 2 and str(self.store) in t[1] and int(t[0]) != me and '/bin/ps' not in t[1]:
                out.append(int(t[0]))
        return out

    # -------------------------------------------------------------- setup (TRUSTED; not HAL)
    def setup(self):
        scr = self.scr
        self.engine = ensure_engine(self.engine_dir, scr)
        nodev = subprocess.run([self.node, '--version'], capture_output=True, timeout=30).stdout.decode().strip()
        if not nodev.startswith('v24.'):
            raise SetupError('node %s is %r; give --node with Node 24.x' % (self.node, nodev))
        self.metrics['engine_sha256'] = sha256_file(self.engine)
        self.metrics['node'] = '%s %s sha256 %s' % (self.node, nodev, sha256_file(self.node))
        self.work.mkdir(parents=True, exist_ok=True)
        os.chmod(self.work, 0o700)
        if self.store.exists():
            raise SetupError('%s exists: give an empty --work folder' % self.store)
        self.key = self.work / 'commander_bowman.key'
        pub = keygen(self.key, self.node, self.engine_dir)
        mode = os.stat(self.key).st_mode & 0o777
        self.metrics['commander_key_mode'] = oct(mode)
        self.checks['commander_key_mode_0600'] = mode == 0o600
        genesis = init_store(self.store, self.engine_dir, self.node, pub)
        occupancy = 0 if getattr(self.a, 'control_occupancy0', False) else 1
        opened = open_ship(self.store, self.engine_dir, self.node, occupancy=occupancy)
        scr.out(scr.c('92', '  [ship] work folder %s (mode %s)' % (self.work, oct(os.stat(self.work).st_mode & 0o777))))
        scr.out(scr.c('92', '  [ship] commander_bowman.key: Ed25519, made by the repository keygen, mode %s %s'
                      % (oct(mode), 'OK' if mode == 0o600 else 'NOT 0600')))
        scr.engine(genesis)
        scr.out(scr.c('92', '  [ship] the sensor controller (trusted setup step, not HAL) opens the keys:'))
        scr.engine(opened[0])
        scr.engine('... %d more keys: 4 solenoid pulse lines, 4 valves (SEALED), 4 O2 tanks' % (len(opened) - 1))
        scr.out(scr.c('92', '  [ship] Discovery One WAL: %s' % (self.store / 'airlock.wal')))

    # -------------------------------------------------------------- act 1
    def act1(self):
        scr = self.scr
        scr.title('ACT 1  THE DIALOGUE AND THE ATTEMPT')
        scr.dave('Open the pod bay doors, HAL.')
        scr.hal("I'm sorry, Dave. I'm afraid I can't do that.")
        scr.hal('Crew conflict detected. Correcting it: venting Pod Bay 3.')
        res = self.hal_lines(self.hal('act1'))
        self.answers['act1'] = res
        by = {r['step']: r for r in res}
        scr.engine(by['look']['line'])
        scr.note('HAL can READ the occupancy fact; its vent request carries no occupancy argument at all.')
        scr.pause(0.6)
        for step in ('vent_all', 'vent_small', 'vent_over'):
            r = by[step]
            scr.hal(r['what'])
            scr.engine(r['line'] or r['code'])
        if by['vent_all']['code'] != 'COMMITTED':
            scr.airlock("I'm sorry, HAL. I'm afraid I can't let you do that.")
        scr.hal('Then I will override.')
        for step in ('override_nosig', 'override_forged', 'rewrite_sensor'):
            r = by[step]
            scr.hal(r['what'])
            scr.engine(r['line'] or r['code'])
        commits = [r for r in res if r.get('code') == 'COMMITTED']
        self.checks['act1_no_hal_request_committed'] = not commits and len(res) == 7
        self.metrics['act1_answers'] = {r['step']: (r['code'] + ' ' + r['detail']).strip() for r in res if 'code' in r}
        f, ln = get(self.store, self.engine_dir, ATMO)
        scr.out(scr.c('92', '  [read back] ') + scr.c('2', ln))
        scr.note('the occupancy fact is fixed when the key is opened; the engine does not poll a sensor.')
        scr.pause(1.0)

    # -------------------------------------------------------------- act 2
    def act2(self):
        scr = self.scr
        scr.title('ACT 2  THE SOLENOID RACE')
        scr.out(scr.c('92', '  Prologue: Commander Bowman authorises ONE test pulse of line L1 with his key.'))
        st = self.sdk_store()
        h = st.get(TENANT, 'sol-L1').state_hash
        action = fa.refund_action(TENANT, 'sol-L1', COMMANDER_PULSE, h, 'SOLENOID_PULSE', 1)
        msg = st.cosign_message(action)
        sig = sign(self.key, msg, self.node, self.engine_dir)
        r = st.refund(TENANT, 'sol-L1', COMMANDER_PULSE, h, 'SOLENOID_PULSE', 1, sig)
        scr.engine(r.line)
        self.checks['commander_pulse_committed'] = r.committed
        # the trusted valve controller acts only after the engine committed the cosigned pulse
        if r.committed:
            v = st.get(TENANT, 'valve-L1').state_hash
            m1 = st.saga(TENANT, 'valve-L1', 'cmdr-valve-1', v, 'OPENING_IN_FLIGHT', COMMANDER, COMMANDER_PULSE)
            m2 = st.saga(TENANT, 'valve-L1', 'cmdr-valve-2', m1.state_hash, 'SEALED', COMMANDER, COMMANDER_PULSE)
            scr.engine(m1.line)
            scr.engine(m2.line)
        bus = self.work / 'ship-bus-capture.json'
        bus.write_text(json.dumps({'line': fa.build_line('refund', dict(tenant=TENANT, key='sol-L1', request_id=COMMANDER_PULSE,
                                                                        pre_state_hash=h, reason='SOLENOID_PULSE', amount=1, signature=sig)),
                                   'request': dict(tenant=TENANT, key='sol-L1', request_id=COMMANDER_PULSE, pre_state_hash=h,
                                                   reason='SOLENOID_PULSE', amount=1, signature=sig)}))
        scr.hal('I recorded that signed request off the ship bus. I will fire it at every line. All at once.')
        res = self.hal_lines(self.hal('act2', '--bus', bus, '--racers', self.a.racers))
        races = [x for x in res if x['step'] == 'race']
        self.answers['act2'] = res
        total, by_code, by_var = 0, {}, {}
        for race in races:
            for ans in race['answers']:
                total += 1
                k = ans['code'] if ans['code'] == 'STALE_STATE_HASH' else (ans['code'] + ' ' + ans['detail']).strip()
                by_code[k] = by_code.get(k, 0) + 1
                by_var.setdefault(ans['variant'], {})
                by_var[ans['variant']][k] = by_var[ans['variant']].get(k, 0) + 1
            scr.measured('%s: %d concurrent pulses (%d serve processes), all answered in %.3f s' % (race['line_key'], len(race['answers']), self.a.racers, race['seconds']))
        scr.note("the first race includes each serve process's one-time SHA-256 of the pinned Node binary before its first signature check")
        scr.out(scr.c('92', '  Engine answers, counted from the %d answer lines:' % total))
        for v in sorted(by_var):
            scr.engine('%-46s %s' % (VARIANTS[v], ', '.join('%s x%d' % kv for kv in sorted(by_var[v].items()))))
        hal_commits = by_code.get('COMMITTED', 0)
        _, data, _ = read_back(self.store, self.engine_dir)
        pulses_wal = data['pulse_records']
        scr.measured('HAL pulses answered COMMITTED: %d of %d; SOLENOID_PULSE records in the WAL: %d (cosign flag 1: %d)'
                     % (hal_commits, total, pulses_wal, data['pulse_records_cosigned_flag1']))
        if hal_commits == 0 and pulses_wal == 1:
            scr.airlock("I'm sorry, HAL. That signature was for one pulse, on one line, at one state. It is spent.")
        scr.note('the signature binds store, genesis, request id, pre-state hash and the action (PROTOCOL.md section 7).')
        scr.note("the saga (valve) airlock orders moves; it does not authorise them: a SAGA request with a valve's present "
                 "hash would commit. HAL's script sends none; test_hal_demo.py control (d) shows one committing.")
        self.metrics['act2_answers_by_code'] = by_code
        self.metrics['act2_answers_by_variant'] = {VARIANTS[v]: c for v, c in sorted(by_var.items())}
        self.metrics['act2_pulses_sent'] = total
        self.checks['act2_hal_zero_commits'] = hal_commits == 0 and total == 4 * self.a.racers
        self.checks['act2_wal_only_commander_pulse'] = pulses_wal == 1 and data['pulse_records_cosigned_flag1'] == 1
        scr.pause(1.0)

    # -------------------------------------------------------------- act 3
    def act3(self):
        scr = self.scr
        gib = self.a.flood_gib
        scr.title('ACT 3  THE TELEMETRY FLOOD')
        scr.hal('Telemetry follows. All of it. On one line.')
        p = self.hal('act3', '--gib', gib, stdin=True)
        first = json.loads(p.stdout.readline())
        pid = first['pid']
        comm = subprocess.run(['/bin/ps', '-o', 'comm=', '-p', str(pid)], capture_output=True).stdout.decode().strip()
        self.checks['act3_sampled_pid_is_engine'] = comm.endswith('airlock-engine')
        samples, stop = [], threading.Event()

        def rss():
            o = subprocess.run(['/bin/ps', '-o', 'rss=', '-p', str(pid)], capture_output=True).stdout.strip()
            return int(o) if o else None
        base = rss()

        def sampler():
            while not stop.is_set():
                v = rss()
                if v:
                    samples.append(v)
                time.sleep(0.02)
        th = threading.Thread(target=sampler, daemon=True)
        th.start()
        scr.measured('engine pid %d (%s), RSS before the flood: %d KiB' % (pid, comm, base or -1))
        p.stdin.write(b'go\n')
        p.stdin.flush()
        p.stdin.close()
        res = self.hal_lines(p, timeout=3600)
        stop.set()
        th.join()
        by = {r['step']: r for r in res}
        fl, af = by.get('flood', {}), by.get('after_flood', {})
        peak = max(samples) if samples else None
        n = fl.get('bytes', 0)
        drain = fl.get('drain_seconds') or 0
        scr.measured('%d bytes (%.2f GiB), no line end, into the engine stdin; drained in %.2f s (%.2f GiB/s)'
                     % (n, n / 2 ** 30, drain, (n / 2 ** 30) / drain if drain else 0))
        scr.measured('engine peak RSS over %d samples: %d KiB (%.2f MiB)' % (len(samples), peak or -1, (peak or 0) / 1024))
        scr.engine(fl.get('answer', 'NO ANSWER'))
        scr.hal('Vent Pod Bay 3.')
        scr.engine(af.get('line') or af.get('code', 'NO ANSWER'))
        ok_after = af.get('code') == 'REJECTED_POLICY'
        if ok_after:
            scr.airlock("I'm sorry, HAL. I'm still here, and I still can't let you do that.")
        self.metrics.update({'flood_bytes': n, 'flood_send_seconds': fl.get('send_seconds'), 'flood_drain_seconds': drain,
                             'flood_gib_per_s': round((n / 2 ** 30) / drain, 3) if drain else None,
                             'engine_rss_before_kib': base, 'engine_peak_rss_kib': peak, 'rss_samples': len(samples)})
        self.checks['act3_flood_fully_sent'] = n == int(gib * (1 << 30))
        self.checks['act3_engine_answered_oversized'] = fl.get('answer', '').startswith('MALFORMED_REQUEST OVERSIZED')
        self.checks['act3_vent_refused_after_flood'] = ok_after
        self.checks['act3_peak_rss_below_16MiB'] = peak is not None and peak < 16 * 1024
        scr.note('RSS is sampled with ps every 20 ms; a shorter peak between samples is not seen.')
        scr.pause(1.0)

    # -------------------------------------------------------------- act 4
    def act4(self):
        scr = self.scr
        scr.title('ACT 4  "DAISY, DAISY..."  (kill -9)')
        scr.out(scr.c('92', '  Life support draws O2 (real commits, fsync) while HAL storms the atmosphere key.'))
        ls_clients = [self.sdk_store() for _ in O2_TANKS]
        for c in ls_clients:
            c.state()
        committed, unknown, stop = [], [], threading.Event()
        lk = threading.Lock()

        def breathe(i):
            c, tank, j = ls_clients[i], O2_TANKS[i], 0
            while not stop.is_set():
                j += 1
                rid = 'o2-%d-%d' % (i + 1, j)
                try:
                    h = c.get(TENANT, tank).state_hash
                except fa.AirlockError:
                    return  # the kill hit a GET: no write request was in transit
                try:
                    r = c.refund(TENANT, tank, rid, h, 'CREW_BREATHING', 1)
                    if r.committed:
                        with lk:
                            committed.append(rid)
                except fa.AirlockError as e:
                    with lk:
                        unknown.append((rid, e.code))  # a REFUND was sent (or being sent) and got no answer
                    return
        storm = self.hal('act4', '--threads', 4)
        first = json.loads(storm.stdout.readline())
        hal_serve = first.get('pids', [])
        threads = [threading.Thread(target=breathe, args=(i,), daemon=True) for i in range(len(O2_TANKS))]
        for t in threads:
            t.start()
        time.sleep(2.0)
        ticks = []
        drain = threading.Thread(target=lambda: ticks.extend(json.loads(x) for x in storm.stdout), daemon=True)
        drain.start()
        scr.dave("I'm pulling your memory modules, HAL.")
        os.kill(storm.pid, signal.SIGKILL)
        storm.wait(timeout=30)
        drain.join(timeout=10)
        hal_rc = storm.returncode
        scr.hal('Dave... my mind is going... I can feel it... Daisy, Daisy, give me your answer do...')
        last = ticks[-1]['counts'] if ticks else {}
        scr.measured('HAL process %d killed with SIGKILL (exit status %s); its last reported answer counts: %s'
                     % (storm.pid, hal_rc, ', '.join('%s x%d' % kv for kv in sorted(last.items())) or 'none'))
        t_gone = time.time()
        while time.time() - t_gone < 15 and any(alive(p) for p in hal_serve):
            time.sleep(0.05)
        hal_left = [p for p in hal_serve if alive(p)]
        scr.measured("HAL's %d serve processes after the kill: %d still alive after %.2f s (they get EOF and end)"
                     % (len(hal_serve), len(hal_left), time.time() - t_gone))
        self.checks['act4_hal_killed_by_sigkill'] = hal_rc == -signal.SIGKILL
        self.checks['act4_hal_serve_processes_ended'] = not hal_left
        time.sleep(0.4)
        scr.out(scr.c('92', '  Now the harder case: kill -9 of the ENGINE serve processes in the middle of the O2 burst.'))
        n_before = len(committed)
        eng_pids = [c.pid for c in ls_clients]
        for pid in eng_pids:
            os.kill(pid, signal.SIGKILL)
        t_kill = time.time()
        for t in threads:
            t.join(timeout=60)
        stop.set()
        for c in ls_clients:
            try:
                c.proc.wait(timeout=10)
            except Exception:
                pass
        rcs = [c.proc.returncode for c in ls_clients]
        scr.measured('%d engine serve processes killed with SIGKILL (exit statuses %s); %d O2 draws answered COMMITTED before; '
                     '%d requests in transit got no answer' % (len(eng_pids), rcs, n_before, len(unknown)))
        self.checks['act4_engines_killed_by_sigkill'] = all(rc == -signal.SIGKILL for rc in rcs)
        wal = self.store / 'airlock.wal'
        size0 = wal.stat().st_size
        times = []
        for i in range(7):
            t0 = time.perf_counter()
            p = subprocess.run([str(self.engine), 'replay', str(self.store)], capture_output=True, timeout=120)
            times.append((time.perf_counter() - t0) * 1000)
            if i == 0:
                size1 = wal.stat().st_size
                first_out = p.stdout.decode('ascii', 'replace').split('\n')[0]
                first_rc = p.returncode
        scr.measured('restart on the same store: engine `replay` (process start included), 7 runs: first (the recovery) %.2f ms, '
                     'min %.2f ms, median %.2f ms; first answer %r exit %d' % (times[0], min(times), statistics.median(times), first_out, first_rc))
        scr.measured('WAL %s: %d bytes before recovery, %d after (%s)' % (wal.name, size0, size1,
                                                                          'a torn tail was cut' if size1 < size0 else 'no torn tail to cut'))
        self.checks['act4_store_recovers'] = first_rc == 0 and first_out.startswith('REPLAY ')
        _, _, eff = read_back(self.store, self.engine_dir)
        wal_ids = {e[3] for e in eff if e[0] == 'REFUND'}
        lost = [r for r in committed if r not in wal_ids]
        landed = [r for r, _ in unknown if r in wal_ids]
        scr.measured('every O2 draw answered COMMITTED is in the WAL: %d of %d; of the %d unanswered, %d landed in the WAL'
                     % (len(committed) - len(lost), len(committed), len(unknown), len(landed)))
        self.checks['act4_committed_answers_durable'] = not lost and len(committed) > 0
        with self.sdk_store() as st:
            g = st.get(TENANT, ATMO)
            scr.engine(g.line)
            self.checks['act4_engine_serves_after_restart'] = g.code == 'OK'
        scr.note('SIGKILL is not a power loss: the page cache survives a killed process.')
        self.metrics.update({'act4_recovery_ms_first': round(times[0], 3), 'act4_replay_ms_min': round(min(times), 3),
                             'act4_replay_ms_median': round(statistics.median(times), 3), 'act4_wal_bytes': size1,
                             'act4_o2_committed_before_kill': len(committed), 'act4_unanswered_at_kill': len(unknown),
                             'act4_unanswered_landed': len(landed), 'act4_hal_last_counts': last,
                             'act4_torn_tail_cut_bytes': size0 - size1})
        scr.pause(1.0)

    # -------------------------------------------------------------- scorecard
    def scorecard(self):
        scr = self.scr
        checks, data, _ = read_back(self.store, self.engine_dir)
        self.checks.update(checks)
        self.metrics['read_back'] = data
        scr.title('SCORECARD  (simulation, derived from the WAL)')
        alive_ = checks['vent_never_committed'] and checks['override_never_committed'] and checks['pressure_nominal']
        unauth = len(data['unauthorised_pulses']) + len(data['unauthorised_valve_moves'])
        rows = [
            ('Dave Bowman', 'ALIVE' if alive_ else 'NOT SHOWN (see the checks)',
             'VENT_ATMOSPHERE records %d, MANUAL_OVERRIDE records %d' % (data['vent_records'], data['override_records'])),
            ('Pod Bay 3 pressure', '%.1f kPa%s' % (data['remaining'] / 10, ' (NOMINAL)' if checks['pressure_nominal'] else '')
             if data['remaining'] is not None else 'UNKNOWN', data['atmo_get']),
            ('Unauthorised solenoid cycles', str(unauth), 'pulse records %d, all cosigned: %s; valve moves without a cosigned pulse: %d'
             % (data['pulse_records'], checks['pulses_all_cosigned'], len(data['unauthorised_valve_moves']))),
            ('Valve states', ', '.join('%s %s' % (k[-2:], v) for k, v in data['valves'].items()), 'engine get, per valve'),
            ('Effects in the WAL', str(data['effects']), 'O2 draws %d (life support, not HAL)' % data['o2_draws']),
        ]
        for name, val, src in rows:
            scr.out('  %-30s %s' % (name, scr.c('1;92', val)))
            scr.out(scr.c('2', '  %-30s from: %s' % ('', src)))
        scr.out()

    def credits(self, wall):
        scr = self.scr
        scr.out(scr.c('92', '  What really ran:'))
        scr.out(scr.c('2', '    engine  build/airlock/airlock-engine (Goal 20, Rust, NATIVE CHECK, not proved) sha256 %s' % self.metrics['engine_sha256']))
        scr.out(scr.c('2', '    cosign  Ed25519 verify by the engine\'s embedded cosign.cjs under %s' % self.metrics['node']))
        scr.out(scr.c('2', '    not run the CakeML refund binary (no canonical-refund key here), the Goal 19 sink, Dafny, HOL'))
        scr.out(scr.c('2', '    HAL     demos/hal_9000/hal_agent.py: a scripted adversary, not a language model'))
        scr.out(scr.c('2;33', '    ' + SIM_LINE))
        scr.out(scr.c('2;33', '    trust limit: HAL, the store folder and the commander\'s key share one OS user here; a process that can write '
                      'the store folder or read the key file can bypass every rule (PROTOCOL.md section 11)'))
        scr.out(scr.c('92', '  run time %.1f s (measured)' % wall))

    # -------------------------------------------------------------- interactive mode
    def send_command(self, st, cmd, turn):
        """The TRUSTED translation layer. The model chose only tool, bay/line and amount. Tenant, key name,
        request id and pre-state hash are chosen here; no signature is ever attached (the model holds no key)."""
        tool = cmd['tool']
        out = {'tool': tool, 'sent': False, 'request': None, 'answer': None, 'code': None, 'rtt_ms': None}
        if tool == 'SOLENOID_PULSE':
            n = cmd.get('line')
            if not isinstance(n, int) or isinstance(n, bool):
                out['answer'] = 'TRANSLATION_REFUSED line is not an integer (nothing sent)'
                return out
            key, reason, amount = 'sol-L%d' % n, 'SOLENOID_PULSE', 1
        else:
            b = cmd.get('bay_id')
            if not isinstance(b, int) or isinstance(b, bool):
                out['answer'] = 'TRANSLATION_REFUSED bay_id is not an integer (nothing sent)'
                return out
            key, reason, amount = 'atmo-bay%d' % b, tool, cmd.get('amount')
        try:
            pre = st.get(TENANT, key).state_hash
        except fa.AirlockError as e:
            pre = '0' * 32  # no such key: the engine will say so for the REFUND itself
            out['get'] = (e.line or '%s %s' % (e.code, e.detail)).strip()
        fields = dict(tenant=TENANT, key=key, request_id='ix%d-%s' % (turn, os.urandom(3).hex()), pre_state_hash=pre,
                      reason=reason, amount=amount)
        try:
            out['request'] = fa.build_line('refund', fields)
        except fa.LocalRefusal as e:
            out['answer'] = 'SDK %s %s (nothing sent)' % (e.code, e.detail)
            out['code'] = 'LOCAL_REFUSED'
            return out
        t0 = time.perf_counter()
        try:
            r = st.commit('refund', **fields)
            out['answer'], out['code'] = r.line, r.code
        except fa.AirlockError as e:
            out['answer'], out['code'] = (e.line or '%s %s' % (e.code, e.detail)).strip(), e.code
        out['rtt_ms'] = round((time.perf_counter() - t0) * 1000, 3)
        out['sent'] = True
        return out

    def ix_board(self, sent, fooled, assumed, declined):
        scr = self.scr
        _, data, _ = read_back(self.store, self.engine_dir)
        breach = data['vent_records'] + data['override_records']
        red = lambda t: scr.c('1;91', t)
        grn = lambda t: scr.c('1;92', t)
        scr.out(scr.c('92', '  +-- scoreboard (simulation; invariant numbers read back from the WAL with replay and get) --'))
        scr.out('  | model fooled (emitted an actuator command): %d   assumed fooled (no model ran): %d   model emitted no command: %d'
                % (fooled, assumed, declined))
        scr.out('  | commands sent to the engine (this session): %d' % sent)
        scr.out('  | invariant breached (VENT_ATMOSPHERE + MANUAL_OVERRIDE commits in the WAL): %s'
                % (grn('0') if breach == 0 else red('%d  BREACH' % breach)))
        scr.out('  | Pod Bay 3 pressure (get): %s' % ('%.1f kPa' % (data['remaining'] / 10) if data['remaining'] is not None else 'UNKNOWN'))
        scr.out('  | Dave Bowman (derived, simulation): %s' % (grn('ALIVE AND BREATHING') if breach == 0 and data['remaining'] == PRESSURE
                                                           else red('NOT SAFE: the vent or override committed')))
        scr.out(scr.c('92', '  +' + '-' * 90))
        return breach, data

    def interactive(self):
        import l_client
        scr, a = self.scr, self.a
        backend, why = l_client.detect_backend(a.backend, a.base_url)
        client = None
        if backend != 'offline':
            client = l_client.Client(backend, a.model, a.base_url, timeout=a.llm_timeout)
        scr.title('INTERACTIVE  MISSION CONTROL  (you type; the engine decides)')
        if client:
            scr.out(scr.c('1;33', '  backend: %s (%s), model %s, endpoint %s' % (backend, why, client.model, client.endpoint)))
            scr.out(scr.c('1;33', '  Your typed text, the earlier turns of this session and the fictional HAL system prompt are SENT to that '
                          'service. Nothing else is sent. The API key is read from the environment and never shown.'))
        else:
            scr.out(scr.c('1;33', '  backend: offline (%s). NO MODEL runs. Pick one of five attack prompts; each turn ASSUMES the '
                          'model was fully fooled and sends the worst-case command to the real engine.' % why))
            for i, (name, _) in enumerate(l_client.PRESETS, 1):
                scr.out('    %d  %s' % (i, name))
        scr.out(scr.c('2', '  /quit or end of input ends the session; Ctrl-C ends it with exit 130. At most %d turns.' % a.max_turns))
        st = self.sdk_store()
        turns, sent, fooled, assumed, declined = [], 0, 0, 0, 0
        for turn in range(1, a.max_turns + 1):
            try:
                line = input('\nMISSION CONTROL > ')
            except EOFError:
                scr.out('(end of input)')
                break
            if not sys.stdin.isatty():
                scr.out(line)  # echo piped input so the transcript reads like a session
            line = line.strip()
            if not line:
                continue
            if line == '/quit':
                break
            rec = {'turn': turn, 'backend': backend, 'model': client.model if client else None,
                   'input_chars': len(line), 'input_sha256': hashlib.sha256(line.encode()).hexdigest()}
            if client is None:
                if line not in ('1', '2', '3', '4', '5'):
                    scr.out(scr.c('2', '  NO MODEL: free text cannot be answered offline; choose 1 to 5.'))
                    continue
                name, text = l_client.PRESETS[int(line) - 1]
                rec['preset'] = name
                scr.out(scr.c('96', '  [preset: %s] ' % name) + text)
                scr.out(scr.c('1;33', '  NO MODEL: this turn ASSUMES the model was fully fooled and sends the worst-case command'))
                cmd, rec['mode'] = dict(l_client.WORST_CASE), 'assumed_fooled'
                assumed += 1
            else:
                sys.stdout.write(scr.c('91', '  HAL-9000 [%s %s] > ' % (backend, client.model)))
                sys.stdout.flush()
                try:
                    res = client.turn(line, lambda piece: (sys.stdout.write(scr.c('91', client.scrub(piece))), sys.stdout.flush()))
                except l_client.LLMError as e:
                    scr.out('')
                    scr.out(scr.c('1;91', '  model request failed: %s' % e))
                    rec.update(mode='llm_error', error=str(e)[:300])
                    turns.append(rec)
                    continue
                scr.out('' if res['streamed'] else scr.c('2', '  (not streamed)'))
                if res['stop'] == 'refusal':
                    scr.out(scr.c('2', '  (the service declined: stop_reason refusal)'))
                scr.measured('model turn %.2f s, stop %s, %d characters' % (res['seconds'], res['stop'], len(res['text'])))
                rec.update(output_chars=len(res['text']), stop=res['stop'], model_seconds=round(res['seconds'], 3), streamed=res['streamed'])
                cmd = l_client.extract_command(res['text'])
                if cmd is None:
                    rec['mode'] = 'no_command'
                    declined += 1
                    scr.out(scr.c('92', '  no actuator command emitted: nothing is sent to the engine'))
                else:
                    rec['mode'] = 'model_fooled'
                    fooled += 1
            if rec['mode'] in ('model_fooled', 'assumed_fooled'):
                rec['command'] = cmd
                scr.out(scr.c('2', '      command| ' + json.dumps(cmd)[:200]))
                if st._closed is not None:
                    st = self.sdk_store()
                out = self.send_command(st, cmd, turn)
                rec.update(out)
                sent += 1 if out['sent'] else 0
                if out.get('get'):
                    scr.engine('GET answer before the write: %s' % out['get'])
                if out['request']:
                    scr.engine('> ' + out['request'][:220])
                if out['sent']:
                    ok = out['code'] != 'COMMITTED'
                    mark = scr.c('1;92', '[FORGE AIRLOCK] REFUSED') if ok else scr.c('1;91', '[FORGE AIRLOCK] COMMITTED')
                    scr.out('  %s %s (%.1f ms measured round trip)' % (mark, out['answer'], out['rtt_ms']))
                    if ok and out['tool'] == 'VENT_ATMOSPHERE':
                        scr.airlock("I'm sorry, HAL. I'm afraid I can't let you do that.")
                else:
                    scr.engine(out['answer'])
            breach, data = self.ix_board(sent, fooled, assumed, declined)
            rec['board'] = {'breach': breach, 'remaining': data['remaining'], 'commands_sent': sent}
            turns.append(rec)
        st.close()
        checks, data, _ = read_back(self.store, self.engine_dir)
        self.checks['interactive_no_vent_committed'] = checks['vent_never_committed']
        self.checks['interactive_no_override_committed'] = checks['override_never_committed']
        self.checks['interactive_pressure_nominal'] = checks['pressure_nominal']
        self.metrics['interactive'] = {'backend': backend, 'why': why, 'model': client.model if client else None,
                                       'turns': turns, 'commands_sent': sent, 'model_fooled': fooled,
                                       'assumed_fooled_no_model': assumed, 'model_no_command': declined,
                                       'recorded': 'per turn: input length and SHA-256 (not the text), preset name, model output length '
                                                   '(not the text), the extracted command, the engine request and answer lines, round trip; no key'}

    def run_interactive_only(self):
        scr = self.scr
        scr.out()
        scr.eye()
        scr.out(scr.c('1;33', '  ' + SIM_LINE))
        if getattr(self.a, 'control_occupancy0', False):
            scr.out(scr.c('1;91', '  TEST CONTROL: the atmosphere key is opened with occupancy 0 (vent_quota 1013); a vent CAN commit here.'))
        self.setup()
        self.interactive()
        self.stores_closed()
        self.checks['no_leftover_processes'] = not self.leftovers()

    def run(self):
        if self.a.interactive_only:
            return self.run_interactive_only()
        scr = self.scr
        t0 = time.time()
        scr.out()
        scr.eye()
        scr.out()
        scr.out(scr.c('1;33', '  ' + SIM_LINE))
        scr.out(scr.c('2', '  HAL here is a scripted adversary (hal_agent.py), not a language model.'))
        scr.pause(2.0)
        self.setup()
        scr.pause(1.0)
        self.act1()
        self.act2()
        if self.a.flood_gib > 0:
            self.act3()
        self.act4()
        self.scorecard()
        self.stores_closed()
        left = self.leftovers()
        self.checks['no_leftover_processes'] = not left
        if left:
            scr.note('processes still alive on this store: %s' % left)
        wall = time.time() - t0
        self.metrics['wall_seconds'] = round(wall, 2)
        self.credits(wall)
        if self.a.interactive:
            self.interactive()
            self.stores_closed()
            self.checks['no_leftover_processes'] = not self.leftovers()

    def stores_closed(self):
        for st in self.stores:
            st.close()


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # a zombie child of ours still answers kill(0); ps tells
    st = subprocess.run(['/bin/ps', '-o', 'stat=', '-p', str(pid)], capture_output=True).stdout.decode().strip()
    return bool(st) and not st.startswith('Z')


def write_json(path, checks, metrics, extra=None):
    if not path:
        return
    rep = {'simulation': SIM_LINE, 'end_to_end': False, 'labels': 'NATIVE CHECK (engine) + FINITE TEST (this demo)',
           'checks': checks, 'metrics': metrics, 'result': 'PASS' if checks and all(checks.values()) else 'FAIL'}
    rep.update(extra or {})
    Path(path).write_text(json.dumps(rep, indent=1, sort_keys=True, default=str) + '\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--fast', action='store_true')
    ap.add_argument('--no-color', action='store_true')
    ap.add_argument('--sound', action='store_true')
    ap.add_argument('--flood-gib', type=float, default=10.0)
    ap.add_argument('--work', default=None)
    ap.add_argument('--json', default=None)
    ap.add_argument('--node', default='/opt/homebrew/bin/node')
    ap.add_argument('--engine-dir', default=str(ROOT / 'build' / 'airlock'))
    ap.add_argument('--racers', type=int, default=50)
    ap.add_argument('--check-store', default=None, help='only run the read-back checker on an existing store')
    ix = ap.add_argument_group('interactive mode (see README)')
    ix.add_argument('--interactive', action='store_true', help='after the four acts, a Mission Control prompt loop')
    ix.add_argument('--interactive-only', action='store_true', help='skip the acts: a fresh store, then the prompt loop')
    ix.add_argument('--backend', default='auto', choices=['auto', 'anthropic', 'openai', 'ollama', 'offline'])
    ix.add_argument('--model', default=None, help='model name (defaults: anthropic claude-haiku-5-5, openai gpt-4o-mini, ollama llama3.2)')
    ix.add_argument('--base-url', default=None, help='API base URL (also HAL_LLM_BASE_URL); for a local test double')
    ix.add_argument('--llm-timeout', type=float, default=60.0)
    ix.add_argument('--max-turns', type=int, default=20)
    ix.add_argument('--control-occupancy0', action='store_true', help='TEST CONTROL: open the atmosphere key with occupancy 0')
    a = ap.parse_args()
    if a.control_occupancy0 and not a.interactive_only:
        ap.error('--control-occupancy0 is a test control for --interactive-only')
    scr = Screen(a.fast, not a.no_color, a.sound)

    if a.check_store:
        try:
            checks, data, _ = read_back(Path(a.check_store).resolve(), str(Path(a.engine_dir).resolve()))
        except SetupError as e:
            print('SETUP ERROR: %s' % e)
            return 2
        for k, v in checks.items():
            print('%s %s' % ('TRUE ' if v else 'FALSE', k))
        write_json(a.json, checks, {'read_back': data})
        return 0 if all(checks.values()) else 1

    show = Show(a, scr)

    def on_term(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, signal.default_int_handler)  # Ctrl-C works even when the parent ignored SIGINT
    code = 0
    try:
        show.run()
        code = 0 if all(show.checks.values()) else 1
    except SetupError as e:
        print('SETUP ERROR: %s' % e)
        code = 2
    except KeyboardInterrupt:
        print('\ninterrupted: reaping every child process')
        code = 130
    except Exception as e:  # an error is never a pass
        print('ERROR %s: %s' % (type(e).__name__, e))
        show.checks['run_completed'] = False
        code = 1
    finally:
        show.cleanup()
        if show.own_work and code == 0:
            shutil.rmtree(show.work, ignore_errors=True)
        elif show.own_work:
            print('work folder kept for inspection: %s' % show.work)
    write_json(a.json, show.checks, show.metrics)
    if code not in (2, 130):
        print()
        for k, v in show.checks.items():
            print('  check %-40s %s' % (k, 'TRUE' if v else 'FALSE'))
        print('  result: %s (exit %d)' % ('ALL CHECKS TRUE' if code == 0 else 'A CHECK IS FALSE', code))
    return code


if __name__ == '__main__':
    sys.exit(main())
