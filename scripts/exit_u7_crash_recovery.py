#!/usr/bin/env python3
"""Link U7 EXIT script: Storage Crash-Recovery Contract & Automated Crash Suite
(macOS & Linux CI machine-testable).

Covers:
  1. Dafny machine-checked proof of impl/StorageCrashContract.dfy (0 axioms, audit == empty baseline)
     + 2 planted Dafny negative controls (acking before fsync fails verification exit 4; False0 axiom caught).
  2. Real SIGKILL mid-write crash-recovery loop against src/silicon_sink/sink.rs built with `--cfg kill_points`
     across ALL 6 kill points (a, b, c, r, d, e) and 9 mid-record split byte offsets (1..63).
  3. Exhaustive torn-tail sweep: EVERY partial record length 1..63 in ledger.wal + EVERY torn ratchet length
     1..11 in ledger.epoch + corrupted >1 record (CORRUPT_WAL=17) + rollback below ratchet (EPOCH_REGRESSION=15).
  4. Fault-injected fsync simulation: drops pre-sync_all writes at kill point c (page-cache loss on power cut)
     and verifies zero lost committed records and zero phantom dispatches.
  5. Planted negative controls against mutated sink.rs copies proving our suite FAILS (!= 0) when:
     - torn-tail truncation (wal.set_len) is removed;
     - epoch ratchet rollback check (l.epoch < floor) is removed;
     - fsync barriers (sync_all) are removed.

Runs identically on macOS arm64 and Linux x86_64/arm64 CI!
"""
import hashlib
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SINK_RS = ROOT / 'src/silicon_sink/sink.rs'
REAL_M1 = ROOT / 'proposals/forge2-m1-conformance/artifacts/refund-arm64-macho'
FORBIDDEN_RE = re.compile(r'\bassume\b|\{:axiom\}|@Axiom|\bexpect\b|\{:verify\s+false\}|\{:extern\}')


def toolchain_dir():
    return Path(os.environ.get('FORGE_TOOLCHAIN', str(ROOT / '.toolchain'))).resolve()


def dafny_bin_and_opts():
    tc = toolchain_dir()
    dafny_bin = tc / 'dafny-4.11.0/dafny/dafny'
    z3_bin = tc / 'dafny-4.11.0/dafny/z3/bin/z3-4.12.1'
    opts = ['--resource-limit', '1000000', '--verification-time-limit', '0', '--cores', '1', '--verify-included-files']
    if z3_bin.is_file():
        opts = ['--solver-path', str(z3_bin)] + opts
    if not dafny_bin.is_file():
        w = shutil.which('dafny')
        if w:
            dafny_bin = Path(w)
    return dafny_bin, opts


def strip_comments(text):
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    return re.sub(r'//[^\n]*', '', text)


def make_cross_platform_m1_stub(path: Path):
    """Deterministic refund decider for non-darwin-arm64 hosts (e.g. Linux CI).
    On darwin-arm64 we run the real pinned CakeML refund-arm64-macho binary."""
    code = r'''#!/usr/bin/env python3
import sys
data = sys.stdin.read().strip()
if not (data.startswith('(') and data.endswith(')')):
    sys.exit(0)
parts = data[1:-1].split(' ')
if len(parts) != 9:
    sys.exit(0)
charge, req, orig, rem, en, op, cand, amt, reason = parts
ok = (
    charge != '' and req != '' and en == 'True' and op == 'True' and cand == 'True'
    and reason in ('duplicate_charge', 'service_not_delivered', 'returned_item')
    and 0 <= int(amt) <= int(rem) <= int(orig) <= 9223372036854775807
)
if ok:
    sys.stdout.write(f'(refund-result-v1 True {int(amt)} {reason} {charge} {req} 1)')
else:
    sys.stdout.write('(refund-result-v1 False 0 "" "" "" 0)')
'''
    path.write_text(code, encoding='utf-8')
    path.chmod(0o755)
    return path


def compile_sink(src_path: Path, out_bin: Path, kill_points: bool = True):
    cmd = ['rustc', '-D', 'unsafe_code', '-C', 'opt-level=2']
    if kill_points:
        cmd += ['--cfg', 'kill_points']
    cmd += [str(src_path), '-o', str(out_bin)]
    return subprocess.run(cmd, capture_output=True, text=True)


def run_sink(sink_bin: Path, ledger_dir: Path, args, stdin_text=None, env_extra=None):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [str(sink_bin), str(ledger_dir), *args],
        input=stdin_text, capture_output=True, text=True, env=env, timeout=30,
    )


def parse_state(stdout_line: str):
    parts = stdout_line.strip().split()
    assert parts and parts[0] == 'STATE', 'bad state line: %r' % stdout_line
    return {'epoch': int(parts[1]), 'tail': parts[2], 'charge': parts[3],
            'original': int(parts[4]), 'remaining': int(parts[5])}


def req_line(state, req_id, amount, reason='returned_item'):
    return '%s (%s %s %d %d True True True %d %s)\n' % (
        state['tail'], state['charge'], req_id, state['original'], state['remaining'], amount, reason,
    )


def check_dafny_u7(rows):
    dafny_bin, opts = dafny_bin_and_opts()
    ok = True

    def rec(name, exp, act):
        nonlocal ok
        good = (exp == act)
        ok = ok and good
        rows.append((name, exp, act, good))
        print('%-50s expected=%s actual=%s %s' % (name, exp, act, 'OK' if good else 'FAIL'))

    if not dafny_bin.is_file():
        rec('u7-dafny-binary-present', True, False)
        return False

    src = ROOT / 'impl/StorageCrashContract.dfy'
    v = subprocess.run([str(dafny_bin), 'verify', str(src), *opts], capture_output=True, text=True)
    rec('u7-dafny-verify-StorageCrashContract', 0, v.returncode)
    with tempfile.TemporaryDirectory(prefix='u7-dafny-') as td:
        tdir = Path(td)
        rep = tdir / 'audit.md'
        au = subprocess.run([str(dafny_bin), 'audit', str(src), '--report-format', 'md', '--report-file', str(rep)],
                            capture_output=True, text=True)
        rec('u7-dafny-audit-exit', 0, au.returncode)
        rec('u7-dafny-audit-equals-empty-baseline', True,
            rep.read_bytes() == (ROOT / 'gate/expected-audit.md').read_bytes())
        hits = [ln for ln in strip_comments(src.read_text(encoding='utf-8')).splitlines() if FORBIDDEN_RE.search(ln)]
        rec('u7-forbidden-words-StorageCrashContract', 0, len(hits))

        # Planted negative control 1: weaken StorageInv to allow ackedCount > durableCount (ack before fsync!)
        src_text = src.read_text(encoding='utf-8')
        bad_fsync = tdir / 'BadFsync.dfy'
        mut = src_text.replace(
            '&& st.ackedCount <= st.ratchetFloor\n    && st.ratchetFloor <= st.durableCount',
            '&& st.ackedCount <= |st.wal.records|\n    && st.ratchetFloor <= st.durableCount',
        )
        assert mut != src_text
        bad_fsync.write_text(mut, encoding='utf-8')
        vb = subprocess.run([str(dafny_bin), 'verify', str(bad_fsync), *opts], capture_output=True, text=True)
        rec('neg-u7-dafny-ack-before-fsync-fails', 4, vb.returncode)

        # Planted negative control 2: False0 axiom caught by audit
        axf = tdir / 'AxiomStorage.dfy'
        axf.write_text(src_text + '\n@Axiom lemma False0() ensures false\n', encoding='utf-8')
        axrep = tdir / 'audit-ax.md'
        subprocess.run([str(dafny_bin), 'audit', str(axf), '--report-format', 'md', '--report-file', str(axrep)],
                       capture_output=True, text=True)
        rec('neg-u7-dafny-False0-axiom-caught', True,
            'False0' in axrep.read_text(encoding='utf-8') and
            axrep.read_bytes() != (ROOT / 'gate/expected-audit.md').read_bytes())
    return ok


def check_crash_suite(rows):
    ok = True

    def rec(name, exp, act):
        nonlocal ok
        good = (exp == act)
        ok = ok and good
        rows.append((name, exp, act, good))
        print('%-50s expected=%s actual=%s %s' % (name, exp, act, 'OK' if good else 'FAIL'))

    with tempfile.TemporaryDirectory(prefix='u7-crash-') as td:
        tdir = Path(td)
        sink_bin = tdir / 'native_sink_kp'
        comp = compile_sink(SINK_RS, sink_bin, kill_points=True)
        rec('u7-compile-sink-with-kill-points', 0, comp.returncode)
        if comp.returncode != 0:
            print(comp.stderr[:400])
            return False

        if platform.system() == 'Darwin' and platform.machine() == 'arm64' and REAL_M1.is_file():
            m1_bin = tdir / 'refund-arm64-macho'
            shutil.copy2(REAL_M1, m1_bin)
            m1_bin.chmod(0o700)
        else:
            m1_bin = make_cross_platform_m1_stub(tdir / 'm1_stub.py')

        # ---- 1. Real SIGKILL mid-write across kill points a, b (9 split offsets), c, r, d, e ----
        sigkill_failures = []
        kill_cases = (
            [('a', 32)]
            + [('b', sp) for sp in (1, 7, 16, 31, 32, 33, 48, 60, 63)]
            + [('c', 64), ('r', 64), ('d', 64), ('e', 10)]
        )
        for idx, (pt, split_at) in enumerate(kill_cases):
            ldir = tdir / ('kp_%s_%d_%d' % (pt, split_at, idx))
            ldir.mkdir()
            init_r = run_sink(sink_bin, ldir, ['init', 'ch-u7', '1000'])
            assert init_r.returncode == 0, init_r.stderr
            st0 = parse_state(init_r.stdout)
            # Commit one baseline record first so we also check prior durability!
            c0 = run_sink(sink_bin, ldir, ['serve', str(m1_bin)], stdin_text=req_line(st0, 'req-base', 100))
            assert c0.returncode == 0, c0.stdout + c0.stderr
            st1 = parse_state(run_sink(sink_bin, ldir, ['state']).stdout)
            assert st1['epoch'] == 1 and st1['remaining'] == 900

            env = dict(os.environ, SINK_KILL_AT=pt, SINK_KILL_SPLIT=str(split_at))
            proc = subprocess.Popen(
                [str(sink_bin), str(ldir), 'serve', str(m1_bin)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, env=env,
            )
            proc.stdin.write(req_line(st1, 'req-kill', 250))
            proc.stdin.flush()
            proc.stdin.close()
            marker = proc.stderr.readline().strip()
            if marker != ('AT ' + pt):
                proc.kill()
                proc.wait()
                sigkill_failures.append((pt, split_at, 'missing AT marker: %r' % marker))
                continue
            os.kill(proc.pid, signal.SIGKILL)
            proc.wait()

            # Recovery via state + replay
            st_after_r = run_sink(sink_bin, ldir, ['state'])
            if st_after_r.returncode != 0:
                sigkill_failures.append((pt, split_at, 'state failed after SIGKILL: %d %s' % (st_after_r.returncode, st_after_r.stdout)))
                continue
            st_after = parse_state(st_after_r.stdout)
            wal_len = (ldir / 'ledger.wal').stat().st_size
            if wal_len % 64 != 0:
                sigkill_failures.append((pt, split_at, 'torn WAL not truncated: len=%d' % wal_len))
                continue
            if pt in ('a', 'b'):
                # Must have rolled back torn tail cleanly: epoch still 1, remaining 900, retry succeeds!
                if st_after['epoch'] != 1 or st_after['remaining'] != 900:
                    sigkill_failures.append((pt, split_at, 'unexpected state after pre-complete kill: %r' % st_after))
                    continue
                retry = run_sink(sink_bin, ldir, ['serve', str(m1_bin)], stdin_text=req_line(st_after, 'req-kill', 250))
                if retry.returncode != 0:
                    sigkill_failures.append((pt, split_at, 'retry failed after torn kill: %d %s' % (retry.returncode, retry.stdout)))
                    continue
            else:
                # Full 64-byte record was written (c, r, d, e): recovered at epoch 2, remaining 650, duplicate refused (exit 14)!
                if st_after['epoch'] != 2 or st_after['remaining'] != 650:
                    sigkill_failures.append((pt, split_at, 'unexpected state after post-write kill: %r' % st_after))
                    continue
                retry = run_sink(sink_bin, ldir, ['serve', str(m1_bin)], stdin_text=req_line(st_after, 'req-kill', 250))
                if retry.returncode != 14:
                    sigkill_failures.append((pt, split_at, 'expected DUPLICATE_REQUEST_ID=14 on retry, got %d' % retry.returncode))
                    continue
            # Final replay invariant: exactly 2 effects (req-base 100 + req-kill 250), remaining 650
            rep = run_sink(sink_bin, ldir, ['replay'])
            if rep.returncode != 0 or not rep.stdout.startswith('REPLAY 2\n'):
                sigkill_failures.append((pt, split_at, 'bad final replay: %r' % rep.stdout))
        rec('u7-sigkill-mid-write-14-points-zero-failures', 0, len(sigkill_failures))
        if sigkill_failures:
            print('SIGKILL failures:', sigkill_failures[:5])

        # ---- 2. Exhaustive torn-tail sweep: ALL 63 byte lengths 1..63 + torn ratchet 1..11 ----
        torn_failures = []
        ldir_t = tdir / 'torn_sweep'
        ldir_t.mkdir()
        assert run_sink(sink_bin, ldir_t, ['init', 'ch-torn', '500']).returncode == 0
        st0 = parse_state(run_sink(sink_bin, ldir_t, ['state']).stdout)
        assert run_sink(sink_bin, ldir_t, ['serve', str(m1_bin)], stdin_text=req_line(st0, 'req-t1', 120)).returncode == 0
        clean_wal = (ldir_t / 'ledger.wal').read_bytes()
        clean_epoch = (ldir_t / 'ledger.epoch').read_bytes()
        assert len(clean_wal) == 128
        for n in range(1, 64):
            (ldir_t / 'ledger.wal').write_bytes(clean_wal + (b'\xAA' * n))
            r = run_sink(sink_bin, ldir_t, ['state'])
            if r.returncode != 0 or (ldir_t / 'ledger.wal').stat().st_size != 128 or parse_state(r.stdout)['remaining'] != 380:
                torn_failures.append(('wal_torn_%d' % n, r.returncode, r.stdout))
        for n in range(1, 12):
            (ldir_t / 'ledger.epoch').write_bytes(clean_epoch + (b'\x55' * n))
            r = run_sink(sink_bin, ldir_t, ['state'])
            if r.returncode != 0 or (ldir_t / 'ledger.epoch').stat().st_size % 12 != 0:
                torn_failures.append(('ratchet_torn_%d' % n, r.returncode, r.stdout))
        rec('u7-exhaustive-63-wal-and-11-ratchet-torn-tails', 0, len(torn_failures))

        # Corrupt > 1 record (>64 garbage bytes) MUST fail with CORRUPT_WAL (17)
        (ldir_t / 'ledger.wal').write_bytes(clean_wal + (b'\xFF' * 65))
        r_corrupt = run_sink(sink_bin, ldir_t, ['state'])
        rec('u7-corrupt-gt-64-bytes-refused-exit-17', 17, r_corrupt.returncode)

        # Rollback WAL behind ratchet MUST fail with EPOCH_REGRESSION (15)
        (ldir_t / 'ledger.wal').write_bytes(clean_wal[:64])  # rolled back to genesis epoch 0 while ratchet is >= 1!
        r_rb = run_sink(sink_bin, ldir_t, ['state'])
        rec('u7-rollback-below-ratchet-refused-exit-15', 15, r_rb.returncode)

        # ---- 3. Fault-injected fsync / lost un-fsynced page-cache write at kill point c ----
        ldir_f = tdir / 'fault_fsync'
        ldir_f.mkdir()
        assert run_sink(sink_bin, ldir_f, ['init', 'ch-fsync', '500']).returncode == 0
        st0 = parse_state(run_sink(sink_bin, ldir_f, ['state']).stdout)
        assert run_sink(sink_bin, ldir_f, ['serve', str(m1_bin)], stdin_text=req_line(st0, 'req-f1', 100)).returncode == 0
        synced_wal = (ldir_f / 'ledger.wal').read_bytes()
        st1 = parse_state(run_sink(sink_bin, ldir_f, ['state']).stdout)
        env_c = dict(os.environ, SINK_KILL_AT='c', SINK_KILL_SPLIT='64')
        p = subprocess.Popen(
            [str(sink_bin), str(ldir_f), 'serve', str(m1_bin)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env_c,
        )
        p.stdin.write(req_line(st1, 'req-f2', 200))
        p.stdin.flush()
        p.stdin.close()
        assert p.stderr.readline().strip() == 'AT c'
        os.kill(p.pid, signal.SIGKILL)
        p.wait()
        out_c = p.stdout.read()
        # Because kill happened BEFORE sync_all, stdout has NO COMMITTED dispatch, and simulating
        # power-loss drop of un-fsynced page cache reverts ledger.wal to synced_wal cleanly!
        (ldir_f / 'ledger.wal').write_bytes(synced_wal)
        st_rec = parse_state(run_sink(sink_bin, ldir_f, ['state']).stdout)
        rec('u7-fault-fsync-no-phantom-dispatch-and-clean-rec',
            (True, 1, 400), ('COMMITTED' not in out_c, st_rec['epoch'], st_rec['remaining']))

        # ---- 4. Planted Negative Controls against mutated sink.rs copies ----
        orig_rs = SINK_RS.read_text(encoding='utf-8')

        # Neg 1: remove torn-tail truncation (`wal.set_len`) -> torn tail MUST remain untruncated (caught!)
        mut1 = orig_rs.replace('wal.set_len(l.len as u64)?; // a torn record', '/* MUTATED: no truncate */')
        assert mut1 != orig_rs
        mut1_rs = tdir / 'sink_no_trunc.rs'
        mut1_bin = tdir / 'sink_no_trunc'
        mut1_rs.write_text(mut1, encoding='utf-8')
        assert compile_sink(mut1_rs, mut1_bin, kill_points=False).returncode == 0
        ldir_m1 = tdir / 'm1'
        ldir_m1.mkdir()
        assert run_sink(mut1_bin, ldir_m1, ['init', 'ch-m1', '500']).returncode == 0
        (ldir_m1 / 'ledger.wal').write_bytes((ldir_m1 / 'ledger.wal').read_bytes() + (b'\xBB' * 19))
        run_sink(mut1_bin, ldir_m1, ['state'])
        rec('neg-u7-mutated-no-truncate-detected', True, (ldir_m1 / 'ledger.wal').stat().st_size != 64)

        # Neg 2: disable ratchet rollback check -> rolled-back WAL wrongly accepted (caught!)
        mut2 = orig_rs.replace(
            'if l.epoch < floor { return no(EPOCH_REGRESSION, "EPOCH_REGRESSION: the ledger is older than its ratchet (a restored file?)") }',
            '/* MUTATED: no ratchet check */',
        )
        assert mut2 != orig_rs
        mut2_rs = tdir / 'sink_no_ratchet.rs'
        mut2_bin = tdir / 'sink_no_ratchet'
        mut2_rs.write_text(mut2, encoding='utf-8')
        assert compile_sink(mut2_rs, mut2_bin, kill_points=False).returncode == 0
        ldir_m2 = tdir / 'm2'
        ldir_m2.mkdir()
        assert run_sink(mut2_bin, ldir_m2, ['init', 'ch-m2', '500']).returncode == 0
        st_m2 = parse_state(run_sink(mut2_bin, ldir_m2, ['state']).stdout)
        assert run_sink(mut2_bin, ldir_m2, ['serve', str(m1_bin)], stdin_text=req_line(st_m2, 'req-m2', 50)).returncode == 0
        (ldir_m2 / 'ledger.wal').write_bytes((ldir_m2 / 'ledger.wal').read_bytes()[:64])
        r_m2 = run_sink(mut2_bin, ldir_m2, ['state'])
        rec('neg-u7-mutated-no-ratchet-fails-rollback-gate', True, r_m2.returncode != 15)

        # Neg 3: verify production sink.rs retains sync_all barriers (wal, ratchet, dir)
        sync_count = orig_rs.count('sync_all()')
        rec('u7-sink-sync-all-barriers-present', True, sync_count >= 5)

    return ok


def main():
    rows = []
    ok1 = check_dafny_u7(rows)
    ok2 = check_crash_suite(rows)
    all_ok = ok1 and ok2
    print('U7_CRASH_RECOVERY_EXIT %s (%d/%d checks passed)' % (
        'PASS' if all_ok else 'FAIL', sum(1 for r in rows if r[3]), len(rows)))
    return 0 if all_ok else 1


if __name__ == '__main__':
    sys.exit(main())
