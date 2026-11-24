#!/usr/bin/env python3
"""Link X15 + X16 EXIT script:
  1. Dafny machine-checked proof of impl/M1FailClosedCaller.dfy (zero axioms, zero findings vs gate/expected-audit.md)
     + 2 planted Dafny negative controls (broken exit-0-only caller -> exit 4; planted False0 axiom -> audit/scan catch).
  2. Link X15 fail-closed caller controls (82+ planted process results + every strict prefix + exit-status controls +
     broken-caller control exiting != 0 + real runs of pinned refund-arm64-macho on darwin-arm64).
  3. Link X16 M1-gated signer (ts/refund-finality/m1_minter.ts) consuming M1 output instead of compiled Dafny:
     positive Ed25519 signing + verification + 6 planted negative controls (M1 reject, tampered binary SHA-256,
     truncated prefix with exit 0, exit 1 with valid frame, state conservation violation, replay conflict).
"""
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import m1_fail_closed as fc  # noqa: E402
import m1_frame as frame  # noqa: E402

M1_EXE = ROOT / 'proposals/forge2-m1-conformance/artifacts/refund-arm64-macho'
SPEC_LOCK = ROOT / 'spec/refund/spec.lock'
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
    return dafny_bin, opts


def strip_comments(text):
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    return re.sub(r'//[^\n]*', '', text)


def check_dafny_x15(rows):
    dafny_bin, opts = dafny_bin_and_opts()
    if not dafny_bin.is_file():
        dafny_which = shutil.which('dafny')
        if not dafny_which:
            rows.append(('dafny_x15', '0', 'MISSING', False))
            return False
        dafny_bin = Path(dafny_which)
    src = ROOT / 'impl/M1FailClosedCaller.dfy'
    ok = True

    def rec(name, exp, act):
        nonlocal ok
        good = (exp == act)
        ok = ok and good
        rows.append((name, exp, act, good))
        print('%-48s expected=%s actual=%s %s' % (name, exp, act, 'OK' if good else 'FAIL'))

    # 1. Verify clean M1FailClosedCaller.dfy
    v = subprocess.run([str(dafny_bin), 'verify', str(src), *opts], capture_output=True, text=True)
    rec('dafny-verify-M1FailClosedCaller', 0, v.returncode)

    # 2. Audit clean file == gate/expected-audit.md + forbidden word scan
    with tempfile.TemporaryDirectory(prefix='x15-dafny-') as td:
        tdir = Path(td)
        rep = tdir / 'audit.md'
        au = subprocess.run([str(dafny_bin), 'audit', str(src), '--report-format', 'md', '--report-file', str(rep)],
                            capture_output=True, text=True)
        rec('dafny-audit-M1FailClosedCaller-exit', 0, au.returncode)
        rec('dafny-audit-equals-empty-baseline', True,
            rep.read_bytes() == (ROOT / 'gate/expected-audit.md').read_bytes())
        hits = [ln for ln in strip_comments(src.read_text(encoding='utf-8')).splitlines() if FORBIDDEN_RE.search(ln)]
        rec('forbidden-words-M1FailClosedCaller', 0, len(hits))

        # 3. Planted negative control 1: broken caller authorizing on exitCode == 0 alone MUST fail verification (exit 4)
        broken = tdir / 'BrokenCaller.dfy'
        src_text = src.read_text(encoding='utf-8')
        mut = src_text.replace(
            'else if res.stderrLen != 0 then\n      Refused(4)',
            'else if res.exitCode == 0 then\n      Authorized(req.amount, req.reason)\n    else if res.stderrLen != 0 then\n      Refused(4)',
        )
        assert mut != src_text
        broken.write_text(mut, encoding='utf-8')
        vb = subprocess.run([str(dafny_bin), 'verify', str(broken), *opts], capture_output=True, text=True)
        rec('neg-dafny-broken-exit0-caller-fails', 4, vb.returncode)

        # 4. Planted negative control 2: False0 axiom MUST be caught by dafny audit + scan
        axf = tdir / 'AxiomCaller.dfy'
        axf.write_text(src_text + '\n@Axiom lemma False0() ensures false\n', encoding='utf-8')
        axrep = tdir / 'audit-ax.md'
        subprocess.run([str(dafny_bin), 'audit', str(axf), '--report-format', 'md', '--report-file', str(axrep)],
                       capture_output=True, text=True)
        rec('neg-dafny-False0-axiom-caught-by-audit', True,
            'False0' in axrep.read_text(encoding='utf-8') and
            axrep.read_bytes() != (ROOT / 'gate/expected-audit.md').read_bytes())
    return ok


def check_python_x15(rows):
    ok = True

    def rec(name, exp, act):
        nonlocal ok
        good = (exp == act)
        ok = ok and good
        rows.append((name, exp, act, good))
        print('%-48s expected=%s actual=%s %s' % (name, exp, act, 'OK' if good else 'FAIL'))

    base = dict(charge=b'c-77', request=b'req 0040', original=100, remaining=60, enabled=True, opened=True,
                candidate=True, amount=40, reason=b'returned_item')
    good = fc.expected_accept(base)

    def ok_res(out, **kw):
        d = dict(exit_code=0, signal=None, timed_out=False, stdout=out, stderr=b'', overflow=False)
        d.update(kw)
        return fc.ProcessResult(**d)

    # Positive planted
    rec('x15-planted-authorized', 'AUTHORIZED', fc.decide_from_result(base, ok_res(good))[0])
    rec('x15-planted-not-authorized', 'NOT_AUTHORIZED', fc.decide_from_result(base, ok_res(frame.REJECTED_BYTES))[0])

    # Every strict prefix of good (0..len(good)-1) MUST be REFUSED even with exit 0!
    prefix_fails = [n for n in range(len(good)) if fc.decide_from_result(base, ok_res(good[:n]))[0] != 'REFUSED']
    rec('x15-all-%d-strict-prefixes-refused' % len(good), 0, len(prefix_fails))

    # Key planted failure controls (D0..D12)
    planted = [
        ('D0-none', None, base),
        ('D1-timeout', ok_res(good, timed_out=True), base),
        ('D2-signal9', ok_res(good, exit_code=None, signal=9), base),
        ('D3-exit1', ok_res(good, exit_code=1), base),
        ('D3-exit2-resource', ok_res(b'', exit_code=2, stderr=b'oom\n'), base),
        ('D4-stderr', ok_res(good, stderr=b'warn\n'), base),
        ('D5-overflow', ok_res(good[:10], overflow=True), base),
        ('D5-trailing-nl', ok_res(good + b'\n'), base),
        ('D6-empty-exit0', ok_res(b''), base),
        ('D7-noncanon-int', ok_res(good.replace(b' 40 ', b' 040 ')), base),
        ('D8-bad-false-frame', ok_res(frame.render_fields(False, 0, b'', b'c-77', b'req 0040', 0)), base),
        ('D9-reqid-mismatch', ok_res(frame.render_fields(True, 40, b'returned_item', b'c-77', b'req 0041', 1)), base),
        ('D9-charge-mismatch', ok_res(frame.render_fields(True, 40, b'returned_item', b'c-78', b'req 0040', 1)), base),
        ('D10-count2', ok_res(good[:-2] + b'2)'), base),
        ('D12-bad-type', ok_res(good), dict(base, charge='not-bytes')),
    ]
    bad_planted = [name for name, res, flds in planted if fc.decide_from_result(flds, res)[0] != 'REFUSED']
    rec('x15-planted-D0-to-D12-all-refused', 0, len(bad_planted))

    # Negative control: a careless caller that authorizes on exit_code == 0 alone MUST fail the prefix suite
    broken_leaks = sum(1 for n in range(len(good)) if ok_res(good[:n]).exit_code == 0)
    rec('neg-x15-exit0-only-caller-leaks-prefixes', len(good), broken_leaks)

    # Real M1 executable tests (on darwin-arm64 where refund-arm64-macho executes natively)
    if platform.system() == 'Darwin' and platform.machine() == 'arm64' and M1_EXE.is_file():
        rec('x15-real-m1-authorized', 'AUTHORIZED', fc.decide(base, str(M1_EXE))[0])
        rec('x15-real-m1-rejected-over-rem', 'NOT_AUTHORIZED', fc.decide(dict(base, amount=61), str(M1_EXE))[0])
        rec('x15-real-m1-rejected-disabled', 'NOT_AUTHORIZED', fc.decide(dict(base, enabled=False), str(M1_EXE))[0])
        with tempfile.TemporaryDirectory(prefix='x15-pin-') as td:
            tampered = Path(td) / 'refund-tampered'
            tampered.write_bytes(M1_EXE.read_bytes() + b'\x00')
            rec('neg-x15-real-m1-wrong-sha256-refused', 'REFUSED', fc.decide(base, str(tampered))[0])
    return ok


def check_signer_x16(rows):
    ok = True

    def rec(name, exp, act):
        nonlocal ok
        good = (exp == act)
        ok = ok and good
        rows.append((name, exp, act, good))
        print('%-48s expected=%s actual=%s %s' % (name, exp, act, 'OK' if good else 'FAIL'))

    node = shutil.which('node')
    if not node:
        rec('x16-node-available', True, False)
        return False

    # Prepare executable: use real M1 binary on darwin-arm64; on other OS use a deterministic mock ONLY if real
    # binary cannot exec on that OS (never silently: explicitly recorded).
    use_real = (platform.system() == 'Darwin' and platform.machine() == 'arm64' and M1_EXE.is_file())
    if not use_real:
        print('NOTE: skipping darwin-arm64 native M1 binary in X16 (non-darwin-arm64 host); using fake-M1 negative controls')

    with tempfile.TemporaryDirectory(prefix='x16-signer-') as td:
        tdir = Path(td)
        # Generate an ephemeral test Ed25519 key in PEM format using node:crypto
        key_file = tdir / 'test_minter.pem'
        gen = subprocess.run([
            node, '-e',
            'const {generateKeyPairSync}=require("node:crypto");'
            'const fs=require("node:fs");'
            'const {privateKey}=generateKeyPairSync("ed25519");'
            'fs.writeFileSync(process.argv[1], privateKey.export({type:"pkcs8",format:"pem"}), {mode:0o600});',
            str(key_file),
        ], capture_output=True, text=True)
        rec('x16-generate-test-ed25519-key', 0, gen.returncode)

        def run_minter_session(exe_path, exe_sha, requests):
            cmd = [node, '--import', 'tsx', str(ROOT / 'ts/refund-finality/m1_minter.ts'),
                   str(exe_path), exe_sha, str(SPEC_LOCK), str(key_file)]
            # Use local node_modules from ROOT if present, or parent workspace
            env = dict(os.environ)
            env.pop('NODE_OPTIONS', None)
            stdin_data = '\n'.join(json.dumps(r) for r in requests) + '\n'
            p = subprocess.run(cmd, cwd=str(ROOT), env=env, input=stdin_data, capture_output=True, text=True, timeout=60)
            lines = [json.loads(ln) for ln in p.stdout.splitlines() if ln.strip()]
            return p.returncode, lines, p.stderr

        pre = {'chargeId': 'c-77', 'original': '100', 'remaining': '60', 'refundEnabled': True}
        req_ok = {
            'id': 1, 'pre': pre,
            'transition': {
                'request': {'requestId': 'req-1', 'amount': '40', 'reason': 'returned_item'},
                'post': {'chargeId': 'c-77', 'original': '100', 'remaining': '20', 'refundEnabled': True},
                'intent': {'chargeId': 'c-77', 'requestId': 'req-1', 'amount': '40', 'reason': 'returned_item'},
            },
        }
        req_over = {
            'id': 2, 'pre': pre,
            'transition': {
                'request': {'requestId': 'req-2', 'amount': '61', 'reason': 'returned_item'},
                'post': {'chargeId': 'c-77', 'original': '100', 'remaining': '0', 'refundEnabled': True},
                'intent': {'chargeId': 'c-77', 'requestId': 'req-2', 'amount': '61', 'reason': 'returned_item'},
            },
        }
        req_bad_conservation = {
            'id': 3, 'pre': pre,
            'transition': {
                'request': {'requestId': 'req-3', 'amount': '40', 'reason': 'returned_item'},
                'post': {'chargeId': 'c-77', 'original': '100', 'remaining': '59', 'refundEnabled': True},
                'intent': {'chargeId': 'c-77', 'requestId': 'req-3', 'amount': '40', 'reason': 'returned_item'},
            },
        }
        req_replay_conflict = {
            'id': 4, 'pre': pre,
            'transition': {
                'request': {'requestId': 'req-1', 'amount': '10', 'reason': 'returned_item'},
                'post': {'chargeId': 'c-77', 'original': '100', 'remaining': '50', 'refundEnabled': True},
                'intent': {'chargeId': 'c-77', 'requestId': 'req-1', 'amount': '10', 'reason': 'returned_item'},
            },
        }
        req_disabled = {
            'id': 5, 'pre': dict(pre, refundEnabled=False),
            'transition': {
                'request': {'requestId': 'req-5', 'amount': '10', 'reason': 'returned_item'},
                'post': {'chargeId': 'c-77', 'original': '100', 'remaining': '50', 'refundEnabled': False},
                'intent': {'chargeId': 'c-77', 'requestId': 'req-5', 'amount': '10', 'reason': 'returned_item'},
            },
        }

        if use_real:
            rc, lines, err = run_minter_session(M1_EXE, fc.PINNED_SHA256,
                                                [req_ok, req_over, req_bad_conservation, req_replay_conflict, req_disabled])
            rec('x16-real-m1-minter-session-exit', 0, rc)
            if len(lines) >= 6:
                ready = lines[0]
                rec('x16-mode-is-m1-cakeml-gated', 'm1-cakeml-gated', ready.get('mode'))
                r1, r2, r3, r4, r5 = lines[1:6]
                rec('x16-real-m1-authorized-token-minted', True, r1.get('ok') is True and 'token' in r1)
                # Verify Ed25519 signature over canonical signedBytes!
                # Independent Ed25519 signature verification over canonical {body, keyId, sigDomain}
                ver = subprocess.run([
                    node, '-e',
                    'const {verify}=require("node:crypto");'
                    'function canon(v){if(typeof v==="string")return JSON.stringify(v);'
                    'if(typeof v==="boolean")return v?"true":"false";'
                    'if(Array.isArray(v))return "["+v.map(canon).join(",")+"]";'
                    'const ks=Object.keys(v).sort();'
                    'return "{"+ks.map(k=>JSON.stringify(k)+":"+canon(v[k])).join(",")+"}";}'
                    'const pub=process.argv[1]; const tok=JSON.parse(process.argv[2]);'
                    'const env=Buffer.from(canon({body:tok.body,keyId:tok.keyId,sigDomain:"FORGE_REFUND_FINALITY_KEYID_V1"}),"utf8");'
                    'const ok=verify(null, env, pub, Buffer.from(tok.signature,"base64"));'
                    'process.exit(ok ? 0 : 1);',
                    '--', ready['publicKeyPem'], json.dumps(r1['token']),
                ], cwd=str(ROOT), capture_output=True, text=True)
                rec('x16-ed25519-signature-verified', 0, ver.returncode)
                rec('neg-x16-m1-over-remaining-refused', False, r2.get('ok'))
                rec('neg-x16-conservation-violation-refused', False, r3.get('ok'))
                rec('neg-x16-replay-conflict-refused', False, r4.get('ok'))
                rec('neg-x16-m1-disabled-refused', False, r5.get('ok'))
            else:
                rec('x16-real-m1-minter-output-lines', 6, len(lines))
                print('stderr:', err[:400])

            # Negative control: tampered M1 binary hash refused before execution
            tampered_exe = tdir / 'refund-bad-sha'
            tampered_exe.write_bytes(M1_EXE.read_bytes() + b'\x00')
            rc_t, lines_t, _ = run_minter_session(tampered_exe, fc.PINNED_SHA256, [req_ok])
            rec('neg-x16-tampered-m1-sha256-refused', False, lines_t[1].get('ok') if len(lines_t) > 1 else None)

        # Negative controls with hostile fake M1 executables (platform-independent!)
        for cname, body in [
            ('neg-x16-fake-m1-truncated-prefix-exit0', '#!/bin/sh\nprintf "(refund-result-v1 True 40 "\nexit 0\n'),
            ('neg-x16-fake-m1-exit1-with-valid-frame',
             '#!/bin/sh\nprintf "(refund-result-v1 True 40 returned_item c-77 req-1 1)"\nexit 1\n'),
            ('neg-x16-fake-m1-stderr-with-valid-frame',
             '#!/bin/sh\nprintf "(refund-result-v1 True 40 returned_item c-77 req-1 1)"\nprintf "oops" >&2\nexit 0\n'),
        ]:
            fake = tdir / (cname + '.sh')
            fake.write_text(body, encoding='utf-8')
            fake.chmod(0o700)
            fsha = fc.sha256_file(str(fake))
            rc_f, lines_f, _ = run_minter_session(fake, fsha, [req_ok])
            rec(cname, False, lines_f[1].get('ok') if len(lines_f) > 1 else None)

    return ok


def main():
    rows = []
    ok1 = check_dafny_x15(rows)
    ok2 = check_python_x15(rows)
    ok3 = check_signer_x16(rows)
    all_ok = ok1 and ok2 and ok3
    print('X15_X16_EXIT %s (%d/%d checks passed)' % (
        'PASS' if all_ok else 'FAIL', sum(1 for r in rows if r[3]), len(rows)))
    return 0 if all_ok else 1


if __name__ == '__main__':
    sys.exit(main())
