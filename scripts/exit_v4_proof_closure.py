#!/usr/bin/env python3
"""Link V3/V4 EXIT script: Pinned HOL4 definition closure, load-time .dat SHA-1 guard,
and planted negative controls (real HOL4 + manifest tamper controls).

Modes:
  --case export    Run HOL4 with dat_guard.sml + closure_export.sml on the real M1 theorem
                   forge_refundSlideProfileA.refund_profile_a_sl and write the pinned manifest.
  --case verify    Replay HOL4 closure export against the committed pinned manifest, run
                   walk_sha1_chain on real .dat files, and run a real HOL4 dat_guard tamper
                   negative control (mutated .dat copy must abort HOL load with exit != 0).
  --case controls  Run all offline manifest + synthetic negative controls (no HOL4 required;
                   runs on any CI runner): mutated DEF, injected cheat oracle, injected False0
                   axiom, truncated export, swapped .dat, --require-independent refusal.
  --case all       Run controls, plus verify when local HOL4 toolchain and M1 results exist.

Environment overrides (never hardcoded):
  FORGE_TOOLCHAIN   Path to .toolchain directory (default: <repo>/.toolchain)
  FORGE_M1_RESULTS  Path to results directory containing M1 HOL4 .dat/.sig/.sml files
                    (default: <repo>/results)
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROOF_DIR = ROOT / 'proposals/m1b-mission-20261119/proofs/proof-identity'
DRAFT_DIR = ROOT / 'proposals/m1b-mission-20261119/drafts/proof-identity'
MANIFEST_PATH = PROOF_DIR / 'manifest-refund-profile-a-sl.json'
EXPORT_SNAPSHOT = PROOF_DIR / 'export-refund-profile-a-sl.txt'
ALLOWED_ORACLES = ['DISK_THM']
ALLOWED_AXIOMS = ['bool.BOOL_CASES_AX', 'bool.ETA_AX', 'bool.INFINITY_AX', 'bool.SELECT_AX']

sys.path.insert(0, str(PROOF_DIR))
import check_closure  # noqa: E402


def sha(path, algo):
    h = hashlib.new(algo)
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def toolchain_dir():
    return Path(os.environ.get('FORGE_TOOLCHAIN', str(ROOT / '.toolchain'))).resolve()


def results_dir():
    return Path(os.environ.get('FORGE_M1_RESULTS', str(ROOT / 'results'))).resolve()


def hol_paths():
    tc = toolchain_dir() / 'experiments/refund-cakeml-20261104'
    return (
        tc / 'HOL/bin/hol',
        tc / 'cakeml/cv_translator/cake_compile_heap',
        tc / 'HOL',
        tc / 'cakeml',
        tc / 'poly-install/bin',
    )


def remap_result_path(p_str, res_root):
    marker = '/results/'
    if marker in p_str:
        rel = p_str.split(marker, 1)[1]
        return res_root / rel
    return Path(p_str)


def collect_e4_theory_args(res_root):
    inv_path = res_root / 'round4-m1-replay-20261118/slide-s3-copy/attempt-0001/e4-0001/invocation.json'
    if not inv_path.is_file():
        raise FileNotFoundError('missing e4-0001 invocation.json under %s' % res_root)
    inv = json.loads(inv_path.read_text(encoding='utf-8'))
    raw_args = inv['argv'][3:-1]  # skip hol, run, --holstate=..., and trailing proof.sml
    files = []
    for item in raw_args:
        p = remap_result_path(item, res_root)
        alt = p.parent / '.hol/objs' / p.name
        if not p.is_file() and not alt.is_file():
            raise FileNotFoundError('missing theory input: %s' % p)
        files.append(p)
    e4_dir = res_root / 'round4-m1-replay-20261118/slide-s3-copy/attempt-0001/e4-0001'
    for suffix in ('.sig', '.sml'):
        p = e4_dir / ('forge_refundSlideProfileATheory' + suffix)
        alt = e4_dir / '.hol/objs' / ('forge_refundSlideProfileATheory' + suffix)
        if not p.is_file() and not alt.is_file():
            raise FileNotFoundError('missing target theory file: %s' % alt)
        files.append(p)
    return files


def run_hol_closure_export(theory_files, out_file, target_thy='forge_refundSlideProfileA',
                           target_thm='refund_profile_a_sl'):
    hol_bin, heap, holdir, cakemldir, polybin = hol_paths()
    env = dict(os.environ)
    env['HOLDIR'] = str(holdir)
    env['CAKEMLDIR'] = str(cakemldir)
    env['PATH'] = str(polybin) + os.pathsep + env.get('PATH', '')
    env['FORGE_THY'] = target_thy
    env['FORGE_THM'] = target_thm
    env['FORGE_STOP'] = 'NON_FORGE'
    env['FORGE_CLOSURE_OUT'] = str(out_file)
    argv = [
        str(hol_bin), 'run', '--holstate=' + str(heap),
        str(PROOF_DIR / 'dat_guard.sml'),
        *(str(p) for p in theory_files),
        str(PROOF_DIR / 'closure_export.sml'),
    ]
    res = subprocess.run(argv, cwd=str(cakemldir / 'compiler/dafny/forge_refundArm8Compile_experiment'),
                         env=env, capture_output=True, text=True, timeout=300)
    return res


def index_all_dats(search_roots):
    idx = {}
    for root in search_roots:
        if not root.exists():
            continue
        for dp, _, fns in os.walk(root):
            for fn in fns:
                if fn.endswith('Theory.dat'):
                    thy = fn[:-len('Theory.dat')]
                    idx.setdefault(thy, []).append(Path(dp) / fn)
    return idx


def resolve_dat_hashes(export_path, search_roots):
    recs = check_closure.parse_export(export_path.read_text(encoding='utf-8'))
    loaded = {f[0]: Path(f[2]) for k, f, _ in recs if k == 'LOADED_DAT'}
    anc = {f[0]: f[1] for k, f, _ in recs if k == 'ANCESTOR' and not (f[0] == 'min' and f[1] == '')}
    idx = index_all_dats(search_roots)
    dat_map = {}
    missing = []
    for thy, want_sha1 in sorted(anc.items()):
        chosen = None
        if thy in loaded and loaded[thy].is_file():
            if sha(loaded[thy], 'sha1') == want_sha1:
                chosen = loaded[thy]
        if chosen is None:
            for cand in sorted(idx.get(thy, [])):
                if sha(cand, 'sha1') == want_sha1:
                    chosen = cand
                    break
        if chosen is None:
            missing.append((thy, want_sha1))
        else:
            dat_map[thy] = {'sha1': want_sha1, 'sha256': sha(chosen, 'sha256')}
    return dat_map, loaded, missing, recs


def case_export():
    res_root = results_dir()
    hol_bin, heap, holdir, cakemldir, _ = hol_paths()
    theory_files = collect_e4_theory_args(res_root)
    with tempfile.TemporaryDirectory(prefix='v4-export-') as td:
        tmp_export = Path(td) / 'export.txt'
        proc = run_hol_closure_export(theory_files, tmp_export)
        print('hol_closure_export exit=%d' % proc.returncode)
        if proc.returncode != 0:
            print(proc.stdout[-1000:])
            print(proc.stderr[-1000:])
            return 1
        dat_map, loaded, missing, recs = resolve_dat_hashes(tmp_export, [res_root, holdir, cakemldir])
        if missing:
            print('REFUSE unresolved ancestor .dat files: %d (first 5: %r)' % (len(missing), missing[:5]))
            return 1
        clean_records = [r[2] for r in recs if r[0] not in ('LOADED_DAT', 'FORMAT', 'END')]
        manifest = {
            'format': 'forge.closure-manifest/1',
            'target': ['forge_refundSlideProfileA', 'refund_profile_a_sl'],
            'allowed_oracles': ALLOWED_ORACLES,
            'allowed_axioms': ALLOWED_AXIOMS,
            'reference': {
                'computed_by': 'local-hol4-v4-export',
                'machine': 'darwin-arm64-local-unindependent',
                'independent': False,
                'record': 'proposals/m1b-mission-20261119/proofs/proof-identity/manifest-refund-profile-a-sl.json',
            },
            'dat': dat_map,
            'records': clean_records,
        }
        MANIFEST_PATH.write_text(json.dumps(manifest, indent=1, sort_keys=True) + '\n', encoding='utf-8')
        # Save path-free export snapshot (strip machine-local paths from LOADED_DAT so no host home path is committed).
        snap_lines = ['FORMAT\tforge.closure-export/1'] + clean_records
        snap_lines.append('END\t%d' % len(snap_lines))
        EXPORT_SNAPSHOT.write_text('\n'.join(snap_lines) + '\n', encoding='utf-8')
        dat_args = ['%s=%s' % (t, p) for t, p in sorted(loaded.items())]
        reasons, _ = check_closure.check(str(tmp_export), str(MANIFEST_PATH), dat_args, require_independent=False)
        print('manifest written: ancestors=%d defs=%d loaded_dats=%d verify_reasons=%d' % (
            len(dat_map), sum(1 for r in recs if r[0] == 'DEF'), len(loaded), len(reasons)))
        for r in reasons:
            print('REFUSE', r)
        return 0 if not reasons else 1


def case_controls():
    if not MANIFEST_PATH.is_file() or not EXPORT_SNAPSHOT.is_file():
        print('REFUSE missing committed manifest or snapshot; run --case export first')
        return 1
    results = []
    ok = True

    def check_ctl(name, expected, actual, detail=''):
        nonlocal ok
        good = (expected == actual)
        ok = ok and good
        results.append({'control': name, 'expected': expected, 'actual': actual, 'ok': good, 'detail': detail})
        print('%-44s expected=%s actual=%s %s' % (name, expected, actual, 'OK' if good else 'FAIL'))

    # 1. Clean baseline against committed pinned manifest (offline, path-free snapshot).
    reasons, _ = check_closure.check(str(EXPORT_SNAPSHOT), str(MANIFEST_PATH), [], require_independent=False)
    check_ctl('real-baseline-closure-equal', 0, 0 if not reasons else 1, '; '.join(reasons[:3]))

    # 2. --require-independent must REFUSE same-machine manifest until independent CI/second-machine replay pins it.
    reasons_ind, _ = check_closure.check(str(EXPORT_SNAPSHOT), str(MANIFEST_PATH), [], require_independent=True)
    check_ctl('real-require-independent-refuses-local', 1, 0 if not reasons_ind else 1, '; '.join(reasons_ind[:2]))

    snap_text = EXPORT_SNAPSHOT.read_text(encoding='utf-8')
    snap_lines = snap_text.splitlines()
    with tempfile.TemporaryDirectory(prefix='v4-ctl-') as td:
        tdir = Path(td)

        def run_tampered(name, mutate_fn):
            lines = mutate_fn(list(snap_lines))
            p = tdir / (name + '.txt')
            p.write_text('\n'.join(lines) + '\n', encoding='utf-8')
            rc = subprocess.run([sys.executable, str(PROOF_DIR / 'check_closure.py'), str(p), str(MANIFEST_PATH)],
                                capture_output=True, text=True)
            check_ctl(name, 1, rc.returncode, rc.stdout.strip().splitlines()[0] if rc.stdout.strip() else '')

        # 3. Planted mutated definition (H2 attack on real M1 definition closure)
        def mutate_def(lines):
            out = []
            mutated = False
            for ln in lines:
                if not mutated and ln.startswith('DEF\t'):
                    out.append(ln + ' (v fake_tamper (min$bool))')
                    mutated = True
                else:
                    out.append(ln)
            assert mutated, 'no DEF line found'
            return out
        run_tampered('neg-real-mutated-definition-H2', mutate_def)

        # 4. Planted disallowed oracle (cheat)
        def inject_oracle(lines):
            out = []
            mutated = False
            for ln in lines:
                if not mutated and ln.startswith('THM_TAG\tforge_refundSlideProfileA.refund_profile_a_sl\t'):
                    parts = ln.split('\t')
                    parts[2] = 'DISK_THM,cheat'
                    out.append('\t'.join(parts))
                    mutated = True
                else:
                    out.append(ln)
            assert mutated
            return out
        run_tampered('neg-real-injected-cheat-oracle', inject_oracle)

        # 5. Planted non-zero hypothesis count
        def inject_hyp(lines):
            out = []
            mutated = False
            for ln in lines:
                if not mutated and ln.startswith('THM_TAG\tforge_refundSlideProfileA.refund_profile_a_sl\t'):
                    parts = ln.split('\t')
                    parts[3] = '1'
                    out.append('\t'.join(parts))
                    mutated = True
                else:
                    out.append(ln)
            assert mutated
            return out
        run_tampered('neg-real-nonzero-hypothesis', inject_hyp)

        # 6. Planted False0 axiom in ancestry
        def inject_axiom(lines):
            body = lines[:-1] + ['AXIOM\tforge_evil.False0\t(c bool$F (min$bool))']
            return body + ['END\t%d' % len(body)]
        run_tampered('neg-real-injected-False0-axiom', inject_axiom)

        # 7. Truncated export
        def truncate_export(lines):
            return lines[:-3] + [lines[-1]]
        run_tampered('neg-real-truncated-export', truncate_export)

    # 8. All 11 synthetic controls from draft suite
    syn = subprocess.run([sys.executable, str(DRAFT_DIR / 'run_synthetic_controls.py')], capture_output=True, text=True)
    check_ctl('synthetic-11-controls-suite', 0, syn.returncode, '11 synthetic controls')
    return 0 if ok else 1


def case_verify():
    res_root = results_dir()
    hol_bin, heap, holdir, cakemldir, _ = hol_paths()
    if not hol_bin.is_file() or not heap.is_file():
        print('SKIP live HOL4 verify: toolchain not present at %s' % hol_bin)
        return 2
    theory_files = collect_e4_theory_args(res_root)
    with tempfile.TemporaryDirectory(prefix='v4-verify-') as td:
        tdir = Path(td)
        live_export = tdir / 'live_export.txt'
        proc = run_hol_closure_export(theory_files, live_export)
        print('live-hol-closure-export exit=%d' % proc.returncode)
        if proc.returncode != 0:
            print(proc.stderr[-800:])
            return 1
        recs = check_closure.parse_export(live_export.read_text(encoding='utf-8'))
        loaded = {f[0]: f[2] for k, f, _ in recs if k == 'LOADED_DAT'}
        dat_args = ['%s=%s' % (t, p) for t, p in sorted(loaded.items())]
        reasons, _ = check_closure.check(str(live_export), str(MANIFEST_PATH), dat_args, require_independent=False)
        print('live-check-against-pinned-manifest reasons=%d' % len(reasons))
        if reasons:
            for r in reasons[:10]:
                print('REFUSE', r)
            return 1

        # Real SHA-1 chain walk across all 541 real .dat files on disk
        e4_dat = res_root / 'round4-m1-replay-20261118/slide-s3-copy/attempt-0001/e4-0001/.hol/objs/forge_refundSlideProfileATheory.dat'
        walk_out = tdir / 'walk.json'
        walk = subprocess.run([
            sys.executable, str(DRAFT_DIR / 'walk_sha1_chain.py'), str(e4_dat),
            '--search', str(res_root), '--search', str(holdir), '--search', str(cakemldir),
            '--out', str(walk_out),
        ], capture_output=True, text=True)
        print('walk-sha1-chain exit=%d %s' % (walk.returncode, walk.stdout.strip()))
        if walk.returncode != 0:
            return 1

        # REAL planted negative control inside HOL4: copy target .sig/.sml/.dat to temp dir,
        # mutate 1 byte of the .dat file, and prove dat_guard.sml ABORTS HOL4 load with exit != 0!
        tamper_dir = tdir / 'tamper_case'
        tamper_objs = tamper_dir / '.hol/objs'
        tamper_objs.mkdir(parents=True)
        e4_objs = e4_dat.parent
        for ext in ('.sig', '.sml', '.dat'):
            shutil.copy2(e4_objs / ('forge_refundSlideProfileATheory' + ext),
                         tamper_objs / ('forge_refundSlideProfileATheory' + ext))
        tamper_dat = tamper_objs / 'forge_refundSlideProfileATheory.dat'
        tamper_dat.write_bytes(tamper_dat.read_bytes() + b' ')
        tampered_files = theory_files[:-2] + [
            tamper_dir / 'forge_refundSlideProfileATheory.sig',
            tamper_dir / 'forge_refundSlideProfileATheory.sml',
        ]
        tamper_proc = run_hol_closure_export(tampered_files, tdir / 'tamper_export.txt')
        caught = (tamper_proc.returncode != 0) and ('FORGE_DAT_HASH_MISMATCH' in (tamper_proc.stderr + tamper_proc.stdout))
        print('neg-live-hol-dat-guard-tamper exit=%d caught=%s' % (tamper_proc.returncode, caught))
        if not caught:
            print('FAIL: dat_guard did not catch tampered .dat!')
            print(tamper_proc.stdout[-500:])
            print(tamper_proc.stderr[-500:])
            return 1
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--case', choices=['export', 'verify', 'controls', 'all'], default='all')
    a = ap.parse_args()
    if a.case == 'export':
        return case_export()
    if a.case == 'controls':
        return case_controls()
    if a.case == 'verify':
        return case_verify()
    rc_ctl = case_controls()
    if rc_ctl != 0:
        return rc_ctl
    hol_bin, heap, _, _, _ = hol_paths()
    if hol_bin.is_file() and heap.is_file() and results_dir().is_dir():
        return case_verify()
    print('NOTE: offline controls passed; local HOL4/M1 results not present for live verify')
    return 0


if __name__ == '__main__':
    sys.exit(main())
