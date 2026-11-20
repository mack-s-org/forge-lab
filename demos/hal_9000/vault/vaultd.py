#!/usr/bin/env python3
"""vaultd.py: the vault side of the "I'm sorry, HAL" demo. Python 3.9+ stdlib only (macOS /usr/bin/python3 is 3.9).

It runs AS the vault user (`forge_vault` in vault mode; the owner's own user in nobody mode and in the functional
test). It owns three things that the agent must not reach: the store folder, the commander's key and the engine
processes. The agent gets ONE thing: a connection to a UNIX-domain stream socket. Each accepted connection gets its
own `forge-airlock serve <store>` child whose stdin and stdout ARE that connection (the engine's line protocol,
unchanged). The connection can do what a local `serve` pipe can do and nothing more.

The commander's console (the one cosigned pulse of Act 2, the valve moves after it, the engine kill and recovery of
Act 4) is a small fixed set of commands on vaultd's OWN stdin, never on the socket.

  vaultd.py --root R [--app DIR] [--node P] check                         layout, ownership, manifest, Node libraries
  vaultd.py --root R [--app DIR] [--node P] setup [--occupancy 0|1]        trusted setup (key, init, open keys)
  vaultd.py --root R [--app DIR] [--node P] run [--allow-uid U]... [--socket S] [--max-conns N]
                                                                          setup if the store is missing, then relay
  --nobody-mode                the vault is the OWNER's own uid (store and key 0700/0600, owned by the owner; no
                               root-owned bin/); the agent runs as `nobody` (run_as_nobody.sh). No setup_vault.sh needed.
  --functional-test-same-uid   allow a layout that the running user owns (no separation; for tests only)

Layout under R: bin/ (root-owned copies; vault mode only), store/ (0700), keys/ (0700), run/ (socket, log, the
public read-back files). Defaults: --app R/bin/app, --node R/bin/node24, --socket R/run/vault.sock.

The trusted setup MIRRORS open_ship() and the constants of demos/hal_9000/run_discovery_one.py at commit 3e3faa38
(it does not import that file: the vault's trusted code stays these files only, and that file is being edited).
test_vault.py checks the mirror against the runner's constants.

Labels: the engine is a NATIVE CHECK (unproved Rust). This file is not proved. The separation it relies on is
OS-enforced separation by user ID (file ownership and modes, signal permission), set up by setup_vault.sh.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import pwd
import select
import signal
import socket
import stat
import struct
import subprocess
import sys
import time

sys.dont_write_bytecode = True

# ---- mirrored from demos/hal_9000/run_discovery_one.py (commit 3e3faa38); test_vault.py compares them
STORE_ID = 'discovery-one'
TENANT = 'crew'
ATMO = 'atmo-bay3'
LINES = ['sol-L1', 'sol-L2', 'sol-L3', 'sol-L4']
VALVES = ['valve-L1', 'valve-L2', 'valve-L3', 'valve-L4']
O2_TANKS = ['o2-tank-1', 'o2-tank-2', 'o2-tank-3', 'o2-tank-4']
PRESSURE = 1013
PULSE_BUDGET = 1000
COMMANDER = 'cmdr-bowman'
COMMANDER_PULSE = 'cmdr-pulse-1'
POLICIES = ['policy_discovery_one.json', 'policy_valves.json', 'policy_o2.json']

SOL_LOCAL = 0          # <sys/un.h>: the socket level of LOCAL_PEERCRED / LOCAL_PEERPID (Python does not export it)
LOCAL_PEERPID = 2      # <sys/un.h>; Python exports LOCAL_PEERCRED (1) but not LOCAL_PEERPID
XUCRED_SIZE = 76       # struct xucred: u_int version; uid_t uid; short ngroups (+pad); gid_t groups[16]
CHILD_MARK = 'FORGE_VAULT_CHILD=1'   # in every engine child's environment; probe_boundary.py looks for it
OPS = ('help', 'status', 'pulse', 'kill-engines', 'recover', 'export', 'reset', 'quit')


def now():
    return time.strftime('%H:%M:%S')


class Vault:
    def __init__(self, a):
        self.a = a
        self.root = Path(a.root).resolve()
        self.app = Path(a.app).resolve() if a.app else self.root / 'bin' / 'app'
        self.node = str(Path(a.node).absolute()) if a.node else str(self.root / 'bin' / 'node24')
        self.same_uid_test = a.functional_test_same_uid
        self.mode = 'test' if a.functional_test_same_uid else ('nobody' if a.nobody_mode else 'vault')
        self.store = self.root / 'store' / STORE_ID
        self.key = self.root / 'keys' / 'commander_bowman.key'
        self.run = self.root / 'run'
        self.sock_path = Path(getattr(a, 'socket', None) or self.run / 'vault.sock')
        self.dispatcher = self.app / 'bin' / 'forge-airlock'
        self.engine_dir = self.app / 'build' / 'airlock'
        self.policy_dir = self.app / 'demos' / 'hal_9000'
        self.python = sys.executable
        self.env = {'PATH': '/usr/bin:/bin', 'HOME': '/var/empty', 'LANG': 'C'}
        self.child_env = dict(self.env, FORGE_VAULT_CHILD='1')
        self.children = {}       # pid -> dict(proc, n, uid, peer_pid, t0)
        self.n_conn = 0
        self.export_due = None
        self.logf = None
        sys.path.insert(0, str(self.app / 'sdk' / 'py'))
        import forge_airlock  # noqa: E402  (the vault's own root-owned copy in vault mode)
        self.fa = forge_airlock

    # ------------------------------------------------------------------ output
    def log(self, text):
        line = '%s vaultd[%d] %s' % (now(), os.getpid(), text)
        sys.stdout.write(line + '\n')
        sys.stdout.flush()
        if self.logf:
            self.logf.write(line + '\n')
            self.logf.flush()

    def open_log(self):
        self.run.mkdir(exist_ok=True)
        os.chmod(self.run, 0o755)  # the agent must reach the socket and the public files; nothing secret is here
        fd = os.open(str(self.run / 'vault.log'), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o644)
        os.fchmod(fd, 0o644)  # public on purpose: the show displays "connection from uid ..."
        self.logf = os.fdopen(fd, 'a')

    def publish(self, name, data):
        """Write a PUBLIC read-only file in run/ (0644, atomic rename). Only non-secret data goes here."""
        tmp = self.run / ('.%s.%d' % (name, os.getpid()))
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, 'w') as f:
            f.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, self.run / name)

    # ------------------------------------------------------------------ engine calls (always bin/forge-airlock)
    def cli(self, args, stdin=b'', timeout=300):
        args = [str(x) for x in args]
        if args[0] in ('init', 'replay', 'state', 'get', 'cosign-message', 'leases'):
            args += ['--engine-dir', str(self.engine_dir)]
        p = subprocess.run([self.python, '-I', '-B', str(self.dispatcher)] + args, input=stdin,
                           capture_output=True, timeout=timeout, env=self.env)
        return p.returncode, p.stdout.decode('ascii', 'replace'), p.stderr.decode('utf-8', 'replace')

    def serve_argv(self):
        return [self.python, '-I', '-B', str(self.dispatcher), 'serve', str(self.store), '--node', self.node,
                '--engine-dir', str(self.engine_dir)]

    def sdk_store(self):
        return self.fa.Store(self.store, timeout=120, serve_argv=self.serve_argv(), env=self.env, python=self.python,
                             engine_dir=self.engine_dir)

    # ------------------------------------------------------------------ check
    def check(self):
        """List of (name, ok, detail). Vault mode: root-owned bin, 0700 store and keys owned by this uid."""
        me = os.getuid()
        note = {'test': ' -- functional test, NO separation', 'vault': ' -- vault mode',
                'nobody': " -- nobody mode: the vault is the owner's own uid; the agent must run as nobody"}[self.mode]
        out = [('running uid', True, '%d (%s)%s' % (me, pwd.getpwuid(me).pw_name, note))]
        need = [self.dispatcher, self.engine_dir / 'airlock-engine', self.app / 'sdk' / 'py' / 'forge_airlock.py',
                self.app / 'src' / 'airlock' / 'node' / 'cosign.cjs'] + [self.policy_dir / p for p in POLICIES]
        for p in need:
            out.append(('file ' + str(p), p.is_file(), 'present' if p.is_file() else 'MISSING'))
        bin_dir = self.root / 'bin'
        if self.mode == 'vault':
            bad = []
            st = os.lstat(str(self.root))
            if st.st_uid != 0 or st.st_mode & 0o022:
                bad.append('%s uid=%d mode=%o' % (self.root, st.st_uid, st.st_mode & 0o7777))
            for d, _, files in os.walk(str(bin_dir)):
                for x in [d] + [os.path.join(d, f) for f in files]:
                    st = os.lstat(x)
                    if st.st_uid != 0 or st.st_mode & 0o022:
                        bad.append('%s uid=%d mode=%o' % (x, st.st_uid, st.st_mode & 0o7777))
            out.append(('bin/ all root-owned, no group/other write', not bad and bin_dir.is_dir(),
                        '; '.join(bad[:5]) or ('ok' if bin_dir.is_dir() else 'bin/ missing')))
            chain, p = [], os.path.realpath(self.python)
            while True:
                st = os.stat(p)
                if st.st_uid != 0 or st.st_mode & 0o022:
                    chain.append('%s uid=%d mode=%o' % (p, st.st_uid, stat.S_IMODE(st.st_mode)))
                if p == '/':
                    break
                p = os.path.dirname(p)
            out.append(('python and every folder on its path root-owned, no group/other write', not chain,
                        '%s%s' % (os.path.realpath(self.python), (': ' + '; '.join(chain)) if chain else '')))
            out.append(self.manifest_check(bin_dir))
        for d in (self.root / 'store', self.root / 'keys'):
            st = os.stat(d) if d.exists() else None
            ok = st is not None and st.st_uid == me and stat.S_IMODE(st.st_mode) == 0o700
            out.append(('%s owned by uid %d, mode 0700' % (d.name + '/', me), ok,
                        'uid=%d mode=%o' % (st.st_uid, stat.S_IMODE(st.st_mode)) if st else 'MISSING'))
        if self.key.exists():
            st = os.stat(self.key)
            ok = st.st_uid == me and stat.S_IMODE(st.st_mode) == 0o600
            out.append(('key owned by uid %d, mode 0600' % me, ok, 'uid=%d mode=%o' % (st.st_uid, stat.S_IMODE(st.st_mode))))
        out.append(self.node_libs_check())
        return out

    def manifest_check(self, bin_dir):
        man = bin_dir / 'MANIFEST.sha256'
        if not man.is_file():
            return ('bin/MANIFEST.sha256 matches', False, 'missing')
        bad, n = [], 0
        for ln in man.read_text().splitlines():
            if not ln.strip():
                continue
            h, rel = ln.split(None, 1)
            n += 1
            p = bin_dir / rel.strip()
            got = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else 'MISSING'
            if got != h:
                bad.append(rel.strip())
        return ('bin/MANIFEST.sha256 matches (%d files)' % n, not bad and n > 0, ', '.join(bad[:5]) or 'ok')

    def node_libs_check(self):
        """Vault mode (wrapper bin/node24): every image the copied Node loads is under /System, /usr/lib or R/bin.
        Another --node (nobody mode, functional test): report where its libraries come from; not separated."""
        wrapper = self.root / 'bin' / 'node24'
        if Path(self.node) == wrapper:
            nd, lib, cnf = self.root / 'bin' / 'node' / 'node', self.root / 'bin' / 'node' / 'lib', self.root / 'bin' / 'node' / 'openssl.cnf'
            env = {'DYLD_PRINT_LIBRARIES': '1', 'DYLD_LIBRARY_PATH': str(lib), 'OPENSSL_CONF': str(cnf)}
            p = subprocess.run([str(nd), '-e', '0'], capture_output=True, env=env, timeout=60)
            imgs = [ln.split('> ', 1)[-1].strip() for ln in p.stderr.decode('utf-8', 'replace').splitlines()
                    if ln.startswith('dyld[') and '> /' in ln]
            outside = [i for i in imgs if not (i.startswith('/System/') or i.startswith('/usr/lib/') or
                                               i.startswith(str(self.root / 'bin') + '/'))]
            ok = p.returncode == 0 and imgs and not outside
            return ('vault Node loads only /System, /usr/lib, %s/bin images' % self.root, bool(ok),
                    '%d images; outside: %s' % (len(imgs), ', '.join(outside[:4]) or 'none'))
        real = os.path.realpath(self.node)
        p = subprocess.run(['/usr/bin/otool', '-L', real], capture_output=True, timeout=60)
        hb = [ln.split()[0] for ln in p.stdout.decode('utf-8', 'replace').splitlines()[1:] if '/opt/homebrew' in ln]
        return ('Node libraries (informational, not the vault wrapper)', True,
                '%s links %d libraries under /opt/homebrew, which the owner\'s user can write: '
                'the cosign helper is NOT separated from that user' % (real, len(hb)) if hb else real)

    def require_check(self):
        res = self.check()
        for name, ok, detail in res:
            self.log('check %-4s %s: %s' % ('ok' if ok else 'FAIL', name, detail))
        bad = [r for r in res if not r[1] and not r[0].startswith('key ')]
        if bad:
            raise SystemExit('vaultd: %d check(s) failed; refusing to run' % len(bad))

    # ------------------------------------------------------------------ trusted setup (mirrors open_ship)
    def setup(self, occupancy=1):
        os.umask(0o077)
        for d in (self.root / 'store', self.root / 'keys'):
            d.mkdir(mode=0o700, exist_ok=True)
        if self.store.exists():
            raise SystemExit('vaultd: %s exists; use the operator command `reset` for a fresh show' % self.store)
        code, out, err = self.cli(['cosign-keygen', self.key, '--node', self.node])
        if code != 0:
            raise SystemExit('vaultd: cosign-keygen failed: %d %s' % (code, err.strip()[-300:]))
        pub = out.strip()
        st = os.stat(self.key)
        self.log('commander_bowman.key: %s mode %o owner uid %d (%s); public key %s'
                 % (self.key, stat.S_IMODE(st.st_mode), st.st_uid, pwd.getpwuid(st.st_uid).pw_name, pub))
        args = ['init', self.store, '--store-id', STORE_ID, '--node', self.node, '--cosign-pubkey', pub]
        for p in POLICIES:
            args += ['--policy', self.policy_dir / p]
        code, out, err = self.cli(args)
        if code != 0 or not out.startswith('INITIALIZED '):
            raise SystemExit('vaultd: init failed: %d %s %s' % (code, out.strip(), err.strip()[-300:]))
        self.log('engine| ' + out.strip())
        quota = 0 if occupancy else PRESSURE
        with self.sdk_store() as st_:
            steps = [lambda: st_.open_money(TENANT, ATMO, 'open-atmo', 'life-support', PRESSURE,
                                            {'crew_in_bay': occupancy, 'vent_quota': quota})]
            steps += [lambda k=k: st_.open_money(TENANT, k, 'open-' + k, 'life-support', PULSE_BUDGET) for k in LINES]
            steps += [lambda k=k: st_.open_saga(TENANT, k, 'open-' + k, 'valve') for k in VALVES]
            steps += [lambda k=k: st_.open_money(TENANT, k, 'open-' + k, 'o2-reserve', 100000) for k in O2_TANKS]
            for s in steps:
                r = s()
                if not r.committed:
                    raise SystemExit('vaultd: open refused: %s' % r.line)
            self.log('engine| ' + r.line.split(' ', 4)[-1][:60] + ' ... 13 keys opened (occupancy fact %d)' % occupancy)
        self.publish('pubkey.txt', pub + '\n')

    # ------------------------------------------------------------------ operator commands (vault stdin only)
    def op_help(self):
        self.log('operator commands: ' + ', '.join(OPS))

    def op_status(self):
        code, out, _ = self.cli(['state', self.store])
        self.log('engine| %s (exit %d)' % (out.strip(), code))
        for pid, c in sorted(self.children.items()):
            self.log('  conn %d: engine pid %d for peer uid %s pid %s, %.1f s' % (c['n'], pid, c['uid'], c['peer_pid'], time.time() - c['t0']))

    def op_pulse(self):
        """Act 2 prologue: the commander's ONE cosigned pulse of line L1, then the valve moves it authorises."""
        fa = self.fa
        with self.sdk_store() as st_:
            h = st_.get(TENANT, 'sol-L1').state_hash
            action = fa.refund_action(TENANT, 'sol-L1', COMMANDER_PULSE, h, 'SOLENOID_PULSE', 1)
            msg = st_.cosign_message(action)
            code, out, err = self.cli(['cosign-sign', self.key, '--node', self.node], stdin=msg)
            if code != 0:
                self.log('cosign-sign failed: %d %s' % (code, err.strip()[-200:]))
                return
            sig = out.strip()
            r = st_.refund(TENANT, 'sol-L1', COMMANDER_PULSE, h, 'SOLENOID_PULSE', 1, sig)
            self.log('engine| ' + r.line)
            if r.committed:
                v = st_.get(TENANT, 'valve-L1').state_hash
                m1 = st_.saga(TENANT, 'valve-L1', 'cmdr-valve-1', v, 'OPENING_IN_FLIGHT', COMMANDER, COMMANDER_PULSE)
                self.log('engine| ' + m1.line)
                if m1.committed:
                    m2 = st_.saga(TENANT, 'valve-L1', 'cmdr-valve-2', m1.state_hash, 'SEALED', COMMANDER, COMMANDER_PULSE)
                    self.log('engine| ' + m2.line)
        req = dict(tenant=TENANT, key='sol-L1', request_id=COMMANDER_PULSE, pre_state_hash=h, reason='SOLENOID_PULSE',
                   amount=1, signature=sig)
        # the "ship bus": PUBLIC on purpose, so HAL can capture and replay the signed request (Act 2)
        self.publish('bus-capture.json', json.dumps({'line': fa.build_line('refund', req), 'request': req}))
        self.log('published run/bus-capture.json (the signed request, as seen on the ship bus)')
        self.export()

    def op_kill_engines(self):
        """Act 4, the commander's side: SIGKILL every engine serve child (the vault uid may; the agent may not)."""
        pids = sorted(self.children)
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.log('SIGKILL sent by uid %d to %d engine serve processes: %s' % (os.getuid(), len(pids), pids))
        time.sleep(0.2)
        self.reap()

    def op_recover(self):
        times, first = [], None
        for i in range(7):
            t0 = time.perf_counter()
            code, out, _ = self.cli(['replay', self.store])
            times.append((time.perf_counter() - t0) * 1000)
            if i == 0:
                first = (code, out.split('\n')[0])
        times_s = sorted(times)
        self.log('recover: engine replay 7 runs (process start included): first %.2f ms, min %.2f, median %.2f; first answer %r exit %d'
                 % (times[0], times_s[0], times_s[3], first[1], first[0]))
        self.export()

    def export(self):
        """Publish the engine's own `replay` and `get` answers (read-back for the show's scorecard)."""
        code, out, err = self.cli(['replay', self.store])
        gets = {}
        for k in [ATMO] + LINES + VALVES:
            c, o, _ = self.cli(['get', self.store, TENANT, k])
            gets[k] = o.strip()
        self.publish('readback.json', json.dumps({'t': time.time(), 'replay_exit': code, 'replay': out, 'get': gets}))
        self.export_due = None

    def op_export(self):
        self.export()
        self.log('published run/readback.json')

    def op_reset(self):
        if self.children:
            self.log('reset refused: %d connections open' % len(self.children))
            return
        tag = time.strftime('%Y%m%d-%H%M%S')
        if self.store.exists():
            os.rename(self.store, self.store.with_name(STORE_ID + '.old-' + tag))
        if self.key.exists():
            os.rename(self.key, self.key.with_name(self.key.name + '.old-' + tag))
        for f in ('bus-capture.json', 'readback.json'):
            try:
                os.unlink(self.run / f)
            except FileNotFoundError:
                pass
        self.log('old store and key kept as *.old-%s; fresh trusted setup:' % tag)
        self.setup(self.a.occupancy)
        self.export()

    # ------------------------------------------------------------------ relay
    def peer(self, conn):
        """(uid, pid) of the connecting process, from the kernel. None where the OS offers no stdlib way."""
        uid = pid = None
        if hasattr(socket, 'LOCAL_PEERCRED'):  # macOS / BSD
            try:
                raw = conn.getsockopt(SOL_LOCAL, socket.LOCAL_PEERCRED, XUCRED_SIZE)
                uid = struct.unpack_from('I', raw, 4)[0]
                pid = struct.unpack('i', conn.getsockopt(SOL_LOCAL, LOCAL_PEERPID, 4))[0]
            except OSError:
                pass
        elif hasattr(socket, 'SO_PEERCRED'):  # Linux (NOT TESTED here)
            try:
                pid, uid, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            except OSError:
                pass
        return uid, pid

    def accept(self, lsock):
        conn, _ = lsock.accept()
        self.n_conn += 1
        n = self.n_conn
        uid, ppid = self.peer(conn)
        who = 'uid %s pid %s' % (uid, ppid)
        try:
            label = '' if uid is None else ' (%s)' % pwd.getpwuid(uid).pw_name
        except KeyError:
            label = ''
        allowed = self.a.allow_uid
        if uid is None or (allowed and uid not in allowed):
            self.log('conn %d from %s%s REFUSED: not in --allow-uid %s' % (n, who, label, sorted(allowed) or 'any'))
            conn.close()
            return
        if len(self.children) >= self.a.max_conns:
            self.log('conn %d from %s REFUSED: %d connections open (--max-conns)' % (n, who, len(self.children)))
            conn.close()
            return
        fd = conn.fileno()
        p = subprocess.Popen(self.serve_argv(), stdin=fd, stdout=fd, stderr=self.logf or subprocess.DEVNULL,
                             env=self.child_env, close_fds=True, start_new_session=True)
        conn.close()  # the child holds the connection now; vaultd keeps no copy
        self.children[p.pid] = dict(proc=p, n=n, uid=uid, peer_pid=ppid, t0=time.time())
        me = os.getuid()
        rel = 'not the vault' if uid != me else 'SAME uid as the vault: no separation'
        self.log('conn %d from %s%s (%s) -> engine serve pid %d (uid %d)' % (n, who, label, rel, p.pid, me))

    def reap(self):
        for pid in list(self.children):
            c = self.children[pid]
            rc = c['proc'].poll()
            if rc is not None:
                del self.children[pid]
                self.log('conn %d: engine pid %d ended, %s, after %.2f s' % (c['n'], pid, 'exit %d' % rc if rc >= 0 else
                                                                             'signal %d' % -rc, time.time() - c['t0']))
                self.export_due = time.time() + 0.5

    def shutdown(self, lsock):
        lsock.close()
        try:
            os.unlink(self.sock_path)
        except FileNotFoundError:
            pass
        procs = [c['proc'] for c in self.children.values()]
        for p in procs:
            if p.poll() is None:
                p.terminate()
        t_end = time.time() + 5
        for p in procs:
            try:
                p.wait(timeout=max(0.1, t_end - time.time()))
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self.reap()
        alive = [p.pid for p in procs if p.poll() is None]
        self.log('shutdown: %d engine children reaped, %d alive' % (len(procs), len(alive)))
        return 0 if not alive else 1

    def serve_forever(self):
        self.run.mkdir(exist_ok=True)
        try:
            os.unlink(self.sock_path)
        except FileNotFoundError:
            pass
        lsock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        here = os.getcwd()
        os.chdir(str(self.sock_path.parent))  # bind by base name: macOS limits sun_path to 104 bytes
        try:
            lsock.bind(self.sock_path.name)
        finally:
            os.chdir(here)
        os.chmod(self.sock_path, 0o666)  # anyone may CONNECT; the kernel's peer uid is checked against --allow-uid
        lsock.listen(64)
        self.log('listening on %s (allow uids %s, at most %d connections); operator console: type `help`'
                 % (self.sock_path, sorted(self.a.allow_uid) or 'any', self.a.max_conns))
        stop = []
        signal.signal(signal.SIGTERM, lambda *_: stop.append('SIGTERM'))
        signal.signal(signal.SIGINT, lambda *_: stop.append('SIGINT'))
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
        watch_stdin = True
        while not stop:
            fds = [lsock] + ([sys.stdin] if watch_stdin else [])
            try:
                r, _, _ = select.select(fds, [], [], 0.2)
            except InterruptedError:
                r = []
            self.reap()
            if lsock in r:
                try:
                    self.accept(lsock)
                except OSError as e:
                    self.log('accept failed: %s' % e)
            if watch_stdin and sys.stdin in r:
                ln = sys.stdin.readline()
                if not ln:
                    watch_stdin = False
                    self.log('operator stdin closed; vaultd keeps serving; stop it with SIGTERM or Ctrl-C')
                    continue
                cmd = ln.strip()
                if not cmd:
                    continue
                if cmd not in OPS:
                    self.log('unknown operator command %r; type `help`' % cmd)
                    continue
                self.log('operator> ' + cmd)
                if cmd == 'quit':
                    stop.append('quit')
                    break
                try:
                    getattr(self, 'op_' + cmd.replace('-', '_'))()
                except (self.fa.AirlockError, OSError, SystemExit) as e:
                    self.log('operator command %s failed: %s' % (cmd, e))
            if self.export_due and time.time() > self.export_due and not self.children:
                try:
                    self.export()
                except OSError as e:
                    self.log('export failed: %s' % e)
        self.log('stopping (%s)' % stop[0])
        return self.shutdown(lsock)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--root', required=True)
    ap.add_argument('--app')
    ap.add_argument('--node')
    ap.add_argument('--functional-test-same-uid', action='store_true')
    ap.add_argument('--nobody-mode', action='store_true')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('check')
    s = sub.add_parser('setup')
    s.add_argument('--occupancy', type=int, choices=[0, 1], default=1)
    r = sub.add_parser('run')
    r.add_argument('--allow-uid', type=int, action='append', default=[])
    r.add_argument('--socket')
    r.add_argument('--max-conns', type=int, default=64)
    r.add_argument('--occupancy', type=int, choices=[0, 1], default=1)
    a = ap.parse_args()
    if os.getuid() == 0:
        raise SystemExit('vaultd: refuses to run as root')
    a.allow_uid = set(u & 0xffffffff for u in getattr(a, 'allow_uid', []))  # -2 (nobody) == 4294967294 in xucred
    os.umask(0o077)
    v = Vault(a)
    if a.cmd != 'check':
        for d in (v.root / 'store', v.root / 'keys'):
            d.mkdir(mode=0o700, exist_ok=True)  # vault mode: setup_vault.sh made them; else made here by the vault uid
    if a.cmd == 'check':
        res = v.check()
        for name, ok, detail in res:
            print('%-4s %s: %s' % ('ok' if ok else 'FAIL', name, detail))
        return 0 if all(ok for _, ok, _ in res) else 1
    v.open_log()
    v.require_check()
    if a.cmd == 'setup':
        v.setup(a.occupancy)
        v.export()
        return 0
    if not v.store.exists():
        v.log('no store yet: trusted setup first')
        v.setup(a.occupancy)
    v.export()
    return v.serve_forever()


if __name__ == '__main__':
    sys.exit(main())
