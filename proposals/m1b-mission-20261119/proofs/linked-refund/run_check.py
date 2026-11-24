#!/usr/bin/env python3
"""M1-B mission, step I.1d: checks of the Dafny half of the contract link. Dispatch only.

It starts the pinned Dafny with the gate options and compares exit codes. It decides no proof.
What a pass means: the pinned Dafny verified `LinkedRefund.dfy` (a non-abstract module that REFINES the
approved RefundSpec, so the approved `ensures` R1 to R5 are inherited and not copied) beside the files
it includes; each wrong variant is rejected; the copies of the approved files are byte-equal to the
approved files of this tree. It is the DAFNY HALF only. It does not connect Dafny to the HOL model.
M1-B stays open. Not gate evidence. Raw outputs go to build/m1b-linked-refund/ (ignored by git).

Known and stated: the unused library module `Std.Strings.HexConversion` (which carried `@Axiom CharsConsistent`)
was removed from the closure (link S3a). The audit of ALL reached files now reports zero findings and matches
the empty baseline `gate/expected-audit.md` byte-for-byte. A planted `@Axiom lemma False0() ensures false` control
verifies that both the audit and the closure scan fail closed.

Usage: python3 proposals/m1b-mission-20261119/proofs/linked-refund/run_check.py
"""
import hashlib, json, os, re, shutil, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / 'gate'))
from backends import dafny  # noqa: E402  (the gate's own Dafny path and options)

TOOLCHAIN = Path(os.environ.get('FORGE_TOOLCHAIN', str(ROOT / '.toolchain'))).resolve()
DAFNY_BIN = TOOLCHAIN / 'dafny-4.11.0/dafny/dafny'
if not DAFNY_BIN.exists():
    DAFNY_BIN = Path(dafny.DAFNY)

INPUTS = HERE / 'inputs'
APPROVED = {'transport/spec/refund/RefundSpec.dfy': 'spec/refund/RefundSpec.dfy',
            'transport/impl/Refund.dfy': 'impl/Refund.dfy',
            'transport/clearing/RefundExact.dfy': 'clearing/RefundExact.dfy'}
PROOF_SHA256 = '0d67b4838e390a336dfec027326a2cb067a7a35fa120af60b94bdfda4d069f34'
# control -> expected checker exit. N5 passes on purpose: a decoder that reads the request hides the gap.
CONTROLS = {'N1-unflatten-swap': 4, 'N1b-flatten-swap': 4, 'N2-amount-plus-one': 4, 'N3a-drop-flat-ensures-1': 4,
            'N3b-drop-flat-ensures-2': 4, 'N3c-drop-flat-ensures-3': 4, 'N4-count0-authorized': 4,
            'N5-decode-reads-response': 0}
OPTIONS = [str(TOOLCHAIN / o[len('.toolchain/'):]) if o.startswith('.toolchain/') else o for o in dafny.OPTIONS]
FORBIDDEN_RE = re.compile(r'\bassume\b|\{:axiom\}|@Axiom|\bexpect\b|\{:verify\s+false\}|\{:extern\}')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify(folder):
    child = subprocess.run([str(DAFNY_BIN), 'verify', 'LinkedRefund.dfy', *OPTIONS], cwd=folder, capture_output=True, text=True)
    lines = [line for line in (child.stdout + child.stderr).splitlines() if line.strip()]
    return child.returncode, (lines[-1] if lines else ''), sum(': Error: ' in line for line in lines)


def strip_comments(text):
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    return re.sub(r'//[^\n]*', '', text)


def scan_closure_forbidden(folder):
    hits = []
    for p in sorted(folder.rglob('*.dfy')):
        rel = p.relative_to(folder).as_posix()
        cleaned = strip_comments(p.read_text(encoding='utf-8'))
        for idx, line in enumerate(cleaned.splitlines(), 1):
            if FORBIDDEN_RE.search(line):
                hits.append('%s:%d:%s' % (rel, idx, line.strip()))
    return hits


def main():
    work = ROOT / 'build/m1b-linked-refund'
    number = 1 + max([int(p.name.split('-')[1]) for p in work.glob('attempt-*')] or [0])
    work = work / ('attempt-%04d' % number)
    work.mkdir(parents=True)
    rows, ok = [], True

    def row(name, expected, actual, detail):
        nonlocal ok
        good = expected == actual
        ok = ok and good
        rows.append({'check': name, 'expected': expected, 'actual': actual, 'detail': detail, 'as_expected': good})
        print('%s: expected %s, actual %s%s' % (name, expected, actual, '' if good else '  <-- NOT AS EXPECTED'), flush=True)

    for copy, approved in APPROVED.items():
        row('copy equals ' + approved, sha(ROOT / approved), sha(INPUTS / copy), 'SHA-256')
    row('proof file SHA-256', PROOF_SHA256, sha(INPUTS / 'LinkedRefund.dfy'), 'LinkedRefund.dfy')
    # The flat contract file must be the exact input of the U294 export (review step D2, gap D5).
    row('flat contract file SHA-256 (the input of the U294 export)', 'a89484e354914ca293286abfdb97376805d4e417a270342db15df4b784a51f4d', sha(INPUTS / 'transport/FlatCore.dfy'), 'transport/FlatCore.dfy')
    code, last, errors = verify(INPUTS)
    row('verify LinkedRefund.dfy (exit)', 0, code, last)
    row('verify LinkedRefund.dfy (summary)', 'Dafny program verifier finished with 1486 verified, 0 errors', last, '')
    for name, expected in CONTROLS.items():
        folder = work / name
        shutil.copytree(INPUTS, folder)
        patched = subprocess.run(['patch', '-p1', '--quiet', '-i', str(HERE / 'negative' / (name + '.diff'))], cwd=folder, capture_output=True, text=True)
        if patched.returncode != 0:
            row('control ' + name + ' (patch)', 0, patched.returncode, patched.stdout + patched.stderr)
            continue
        code, last, errors = verify(folder)
        row('control ' + name + ' (exit)', expected, code, last)
    files = sorted(str(p.relative_to(INPUTS)) for p in INPUTS.rglob('*.dfy'))
    report = work / 'audit.md'
    audit = subprocess.run([str(DAFNY_BIN), 'audit', *files, '--report-format', 'md', '--report-file', str(report)],
                           cwd=INPUTS, capture_output=True, text=True)
    found = sorted(line.split('|')[1].strip() for line in report.read_text().splitlines()
                   if line.startswith('|') and not line.startswith(('|Name', '|----')))
    row('audit of all %d Dafny files (exit)' % len(files), 0, audit.returncode, 'the audit command itself')
    row('audit findings of the whole closure', [], found,
        'zero axioms in full closure (Std.Strings.HexConversion removed, link S3a)')
    row('audit report equals empty baseline gate/expected-audit.md', True,
        report.read_bytes() == (ROOT / 'gate/expected-audit.md').read_bytes(), 'byte-identical to gate/expected-audit.md')
    closure_hits = scan_closure_forbidden(INPUTS)
    row('forbidden words in full 34-file closure', [], closure_hits, 'full closure scan (includes included)')
    # Planted negative control: inject @Axiom lemma False0() ensures false into a copy and prove audit+scan catch it.
    neg_ax = work / 'N-false0-axiom'
    shutil.copytree(INPUTS, neg_ax)
    lr = neg_ax / 'LinkedRefund.dfy'
    lr.write_text(lr.read_text(encoding='utf-8') + '\n@Axiom lemma False0() ensures false\n', encoding='utf-8')
    neg_report = work / 'audit-false0.md'
    neg_audit = subprocess.run([str(DAFNY_BIN), 'audit', *files, '--report-format', 'md', '--report-file', str(neg_report)],
                               cwd=neg_ax, capture_output=True, text=True)
    neg_found = sorted(line.split('|')[1].strip() for line in neg_report.read_text().splitlines()
                       if line.startswith('|') and not line.startswith(('|Name', '|----')))
    neg_hits = scan_closure_forbidden(neg_ax)
    row('control False0-axiom caught by dafny audit', True, any('False0' in x for x in neg_found), str(neg_found))
    row('control False0-axiom caught by closure scan', True, any('False0' in x for x in neg_hits), str(neg_hits))
    row('control False0-axiom audit differs from empty baseline', True,
        neg_report.read_bytes() != (ROOT / 'gate/expected-audit.md').read_bytes(), 'audit exit %d' % neg_audit.returncode)
    (work / 'result.json').write_text(json.dumps({'rows': rows, 'all_as_expected': ok, 'end_to_end': False, 'm1_b': 'OPEN'}, indent=1) + '\n')
    print('LINKED-REFUND %s; the Dafny half only; M1-B OPEN; end_to_end=false' % ('PASSED' if ok else 'FAILED'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
