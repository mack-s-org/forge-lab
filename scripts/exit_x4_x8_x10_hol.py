#!/usr/bin/env python3
"""Links X4 (all permitted slides), X10 (64-bit cml_exit ARM8 step theorem), and X8 (trace glue)
HOL4 runner and negative-control verifier.

Runs strictly ONE HOL4 process at a time. No hardcoded paths (uses FORGE_TOOLCHAIN / FORGE_M1_RESULTS).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOL_DIR = ROOT / 'proposals/m1b-mission-20261119/proofs/hol-closure'


def toolchain_dir():
    return Path(os.environ.get('FORGE_TOOLCHAIN', str(ROOT / '.toolchain'))).resolve()


def results_dir():
    return Path(os.environ.get('FORGE_M1_RESULTS', str(ROOT / 'results'))).resolve()


def hol_env_and_bin():
    tc = toolchain_dir() / 'experiments/refund-cakeml-20261104'
    hol_bin = tc / 'HOL/bin/hol'
    heap = tc / 'cakeml/cv_translator/cake_compile_heap'
    cwd = tc / 'cakeml/compiler/dafny/forge_refundArm8Compile_experiment'
    env = dict(os.environ)
    env['HOLDIR'] = str(tc / 'HOL')
    env['CAKEMLDIR'] = str(tc / 'cakeml')
    env['PATH'] = str(tc / 'poly-install/bin') + os.pathsep + env.get('PATH', '')
    return hol_bin, heap, cwd, env


def remap(p_str, res_root):
    marker = '/results/'
    if marker in p_str:
        return res_root / p_str.split(marker, 1)[1]
    return Path(p_str)


def load_deps_file(deps_path: Path, res_root: Path):
    out = []
    for line in deps_path.read_text(encoding='utf-8').splitlines():
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        p = remap(s, res_root)
        alt = p.parent / '.hol/objs' / p.name
        if not p.is_file() and not alt.is_file():
            raise FileNotFoundError('missing dep: %s' % p)
        out.append(str(p))
    return out


def run_hol_case(name, sml_path: Path, dep_files, out_dir: Path, extra_env=None, timeout=300, use_arm8_heap=False):
    hol_bin, heap, cwd, env = hol_env_and_bin()
    if use_arm8_heap:
        tc = toolchain_dir() / 'experiments/refund-cakeml-20261104'
        heap = tc / 'HOL/examples/l3-machine-code/arm8/step/arm8-heap'
        cwd = tc / 'HOL/examples/l3-machine-code/arm8/step'
    out_dir.mkdir(parents=True, exist_ok=True)
    env['FORGE_HOL_OUT'] = str(out_dir)
    env['TMPDIR'] = str(out_dir)
    if extra_env:
        env.update(extra_env)
    argv = [str(hol_bin), 'run', '--holstate=' + str(heap), *dep_files, str(sml_path)]
    proc = subprocess.run(argv, cwd=str(cwd), env=env, capture_output=True, text=True, timeout=timeout)
    (out_dir / 'stdout.log').write_text(proc.stdout, encoding='utf-8')
    (out_dir / 'stderr.log').write_text(proc.stderr, encoding='utf-8')
    complete = ('EXACT_COMPLETE' in proc.stdout)
    return proc.returncode, complete, proc.stdout, proc.stderr


def run_x10(res_root: Path, work: Path):
    preload = work / 'preload_arm8_step.sml'
    preload.write_text(
        'val _ = load (valOf (OS.Process.getEnv "HOLDIR") ^ "/examples/l3-machine-code/arm8/step/arm8_stepLib");\n',
        encoding='utf-8',
    )
    stub_out = work / 'x10_stub'
    rc1, comp1, out1, err1 = run_hol_case(
        'x10_stub', HOL_DIR / 'x10_exit_stub.sml', [str(preload)], stub_out, timeout=180, use_arm8_heap=True,
    )
    print('x10-hol-64bit-cml-exit-stub              exit=%d complete=%s' % (rc1, comp1), flush=True)
    if rc1 != 0 or not comp1:
        print(out1[-1200:], flush=True)
        print(err1[-600:], flush=True)
        return False

    # Planted negative control: replace 64-bit cbz x0 (b4000040) with 32-bit cbz w0 (34000040)!
    # The proof MUST FAIL (exit != 0) because 0x100000000w <> 0w takes the branch on 32-bit cbz w0!
    mut_sml = work / 'x10_neg_32bit.sml'
    src = (HOL_DIR / 'x10_exit_stub.sml').read_text(encoding='utf-8')
    mut = src.replace('"b4000040"', '"34000040"').replace('0xb4w', '0x34w').replace('forge_refundExitStub', 'forge_refundExitStubNeg')
    assert mut != src
    mut_sml.write_text(mut, encoding='utf-8')
    rc_n, comp_n, _, _ = run_hol_case('x10_neg', mut_sml, [str(preload)], work / 'x10_neg', timeout=120, use_arm8_heap=True)
    caught = (rc_n != 0) or (not comp_n)
    print('neg-x10-hol-32bit-cbz-w0-fails           exit=%d complete=%s caught=%s' % (rc_n, comp_n, caught), flush=True)
    if not caught:
        return False

    # Part 2: compose forge_refundExitStub with LE-0004 (refund_profile_a_sl_halt) under cake_compile_heap
    ra = res_root / 'm1b-routeA-20261119/attempt-0001'
    deps = load_deps_file(ra / 'deps-LE.txt', res_root)
    deps += [
        str(ra / 'LE-0004/forge_refundLExitTheory.sig'),
        str(ra / 'LE-0004/forge_refundLExitTheory.sml'),
        str(stub_out / 'forge_refundExitStubTheory.sig'),
        str(stub_out / 'forge_refundExitStubTheory.sml'),
    ]
    rc2, comp2, out2, err2 = run_hol_case('x10_comp', HOL_DIR / 'x10_halt_exit.sml', deps, work / 'x10_comp', timeout=300)
    print('x10-hol-halt-exit-composition            exit=%d complete=%s' % (rc2, comp2), flush=True)
    if rc2 != 0 or not comp2:
        print(out2[-1200:], flush=True)
        print(err2[-600:], flush=True)
        return False
    return True


def run_x4(res_root: Path, work: Path):
    ra = res_root / 'm1b-routeA-20261119/attempt-0001'
    deps = load_deps_file(ra / 'deps-L1.txt', res_root)
    fs = res_root / 'round4-m1-replay-20261118/slide-s3-copy/attempt-0001/fs-r4-0001'
    deps += [
        str(fs / 'forge_refundInputSatTheory.sig'),
        str(fs / 'forge_refundInputSatTheory.sml'),
    ]
    rc, comp, out, err = run_hol_case('x4', HOL_DIR / 'x4_all_slides.sml', deps, work / 'x4')
    print('x4-hol-all-permitted-slides-sat          exit=%d complete=%s' % (rc, comp), flush=True)
    if rc != 0 or not comp:
        for line in out.splitlines():
            if any(k in line for k in ('LEMMA_FAILED', 'SHOW ', '  ASM ', '  GOAL ', 'Fail')):
                print(line, flush=True)
        print(err[-600:], flush=True)
        return False

    # Planted negative control: remove `slide_ok ^slv` antecedent -> proof MUST FAIL (exit != 0)!
    mut_sml = work / 'x4_neg_noslideok.sml'
    src = (HOL_DIR / 'x4_all_slides.sml').read_text(encoding='utf-8')
    mut = src.replace('mk_imp (``slide_ok ^slv``, list_mk_exists (ex_vars, prof_ante))',
                      'list_mk_exists (ex_vars, prof_ante)').replace('forge_refundAllSlidesSat', 'forge_refundAllSlidesSatNeg')
    assert mut != src
    mut_sml.write_text(mut, encoding='utf-8')
    rc_n, comp_n, _, _ = run_hol_case('x4_neg', mut_sml, deps, work / 'x4_neg', timeout=120)
    caught = (rc_n != 0) or (not comp_n)
    print('neg-x4-hol-drop-slide-ok-fails           exit=%d complete=%s caught=%s' % (rc_n, comp_n, caught), flush=True)
    return caught


def run_x8(res_root: Path, work: Path):
    x8_dir = res_root / 'night-shift-20261119/orch-A/x8glue'
    tr_dir = res_root / 'night-shift-20261119/orch-A/trace'
    deps = load_deps_file(x8_dir / 'deps-XG2.txt', res_root)
    rc, comp, out, err = run_hol_case(
        'x8', HOL_DIR / 'x8_glue.sml', deps, work / 'x8',
        extra_env={'FORGE_X8_DIR': str(x8_dir), 'FORGE_TR_DIR': str(tr_dir)},
        timeout=300,
    )
    print('x8-hol-refund-trace-glue-compose         exit=%d complete=%s' % (rc, comp), flush=True)
    if rc != 0 or not comp:
        print(out[-1200:], flush=True)
        print(err[-600:], flush=True)
        return False

    # Planted negative control: weaken XG_guard_def by dropping arm8_ok -> XG_contract_at MUST FAIL (exit != 0)!
    neg_x8_dir = work / 'neg_x8_dir'
    shutil.copytree(x8_dir, neg_x8_dir)
    cmn = (neg_x8_dir / 'xg_common.sml').read_text(encoding='utf-8')
    mut = cmn.replace('arm8_ok s /\\\\ ', '')
    assert mut != cmn
    (neg_x8_dir / 'xg_common.sml').write_text(mut, encoding='utf-8')
    rc_n, comp_n, _, _ = run_hol_case(
        'x8_neg', HOL_DIR / 'x8_glue.sml', deps, work / 'x8_neg',
        extra_env={'FORGE_X8_DIR': str(neg_x8_dir), 'FORGE_TR_DIR': str(tr_dir)},
        timeout=180,
    )
    caught = (rc_n != 0) or (not comp_n)
    print('neg-x8-hol-drop-arm8-ok-from-guard-fails exit=%d complete=%s caught=%s' % (rc_n, comp_n, caught), flush=True)
    return caught


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--case', choices=['x10', 'x4', 'x8', 'all'], default='all')
    a = ap.parse_args()
    res_root = results_dir()
    hol_bin, heap, _, _ = hol_env_and_bin()
    if not hol_bin.is_file() or not heap.is_file():
        print('FAIL missing HOL4 toolchain at %s' % hol_bin)
        return 2
    forbidden = ('mk_thm', 'cheat', 'new_axiom')
    for sml in sorted(HOL_DIR.glob('*.sml')):
        txt = sml.read_text(encoding='utf-8')
        for tok in forbidden:
            if tok in txt:
                print('FAIL forbidden token %s in %s' % (tok, sml.name))
                return 1
    print('lexical-cheat-scan-hol-closure           exit=0 files=%d clean=True' % len(list(HOL_DIR.glob('*.sml'))), flush=True)
    ok = True
    with tempfile.TemporaryDirectory(prefix='hol-x4-x8-x10-', dir='/tmp') as td:
        work = Path(td)
        if a.case in ('x10', 'all'):
            ok = run_x10(res_root, work) and ok
        if a.case in ('x4', 'all'):
            ok = run_x4(res_root, work) and ok
        if a.case in ('x8', 'all'):
            ok = run_x8(res_root, work) and ok
    print('X4_X8_X10_HOL_EXIT %s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
