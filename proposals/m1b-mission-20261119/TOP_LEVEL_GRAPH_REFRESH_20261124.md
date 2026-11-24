# Refresh of the 45-link assurance graph (2026-11-24)

CURRENT none. Stage 9 deferred. Stage 12 unauthorized.
`end_to_end=false`. **Verdict: M1-B OPEN.**

This file refreshes [TOP_LEVEL_GRAPH_REFRESH_20261119.md](TOP_LEVEL_GRAPH_REFRESH_20261119.md)
and [TOP_LEVEL_GRAPH_REFRESH_20261119_APEX2.md](../apex2-contract-link-20261119/TOP_LEVEL_GRAPH_REFRESH_20261119_APEX2.md).
Earlier graph files are NOT edited. Read this file after them.

Rules (unchanged):
- Class is one of `MACHINE-CHECKED` (MC), `ASSUMPTION` (AS), `TESTED-UNPROVED` (TU),
  `NATIVE CHECK` (NC), `OWNER_GATED`, `MISSING`.
- The class of a row is the class of its WEAKEST part. A machine-checked sub-part does not raise the whole row.
- Every HOL4 result is MODEL level on one machine against pinned stored parent theories (not yet hosted-CI replayed).
- Every Dafny result is source level about a model; compiled JS/Rust/Python code stays NATIVE CHECK.
- No branch below is merged into `main`. No protected path (`gate/`, `spec/`, `spec.lock`, `toolchain/`, `governance/`, `.github/workflows/proof-gate.yml`) changed.

## 1. Links moved or prepared in this run (branched from `origin/main` `b0fe292d4`)

| Link | Class before | Evidence (branch, commit, actual exits, negative controls) | Class now | Still open |
| --- | --- | --- | --- | --- |
| **S3a** | MC (axiom module still in closure) | `feat/s3a-zero-axiom` (`9bde46ae1`): removed unused `@Axiom` `Std.Strings.HexConversion`; `run_check.py` exit `0` (`1486 verified, 0 errors`, 34-file `dafny audit` `[]` == `gate/expected-audit.md`); 7 controls `N1..N4` exit `4` + planted `False0` caught; clean-clone PASS (`0`) | **MC (zero-axiom closure)** | hosted CI replay (V5) |
| **S6/S7** | MC / AS (`BETA-PLAIN`) | Replayed `proposals/apex2-contract-link-20261119/check_link.py` on pinned Dafny 4.11.0 + Z3 4.12.1: exit `0` (`17 files equal`, `11 verified, 0 errors`, `CHECK_LINK PASS`). Written irreducibility argument for narrowed 10-operator `BETA-PLAIN` in `ASSUMPTIONS_FOR_OWNER.md` (`A-CROSS-SEM`) | **MC (S6) / IRREDUCIBLE CANDIDATE (S7)** | owner sign-off on `ASSUMPTIONS_FOR_OWNER.md`; T4i stdin encoding (S8) |
| **X4** | MC (single slide `0x4000`) | `feat/x4-x8-x10-hol` (`fbf2481e9`): `forge_refundAllSlidesSat` proves all 11 premises AND conclusion of `refund_profile_a_sl` universally for EVERY permitted slide `slide_ok sl` and every refund request (`exit=0`, `complete=True`, 4 `bool` axioms, `DISK_THM` only, 0 `mk_thm`); planted dropped `slide_ok` control exit `1` (`caught=True`) | **MC (all permitted slides, model)** | real loader state (X5); hosted CI replay (V5) |
| **X5 + V2** | AS / MISSING | `feat/x5-v2-linux-static-elf` (`bb0733683`): built static, non-PIE, loader-free, libc-free Linux ARM64 ELF `refund-linux-arm64-static` (`5fd2b93a...`) in native `linux/arm64` Docker (`alpine:3`): 0 `PT_INTERP`, 0 `PT_DYNAMIC`, 0 `.got`/`.plt`, exact 3 `svc #0` syscalls (`63`/`64`/`94`), byte-identical HOL4 `cake_main` (130,436 B) & `cake_bitmaps` (20,248 B), model-total FFI (fixes U393); `exit_x5_v2_linux_elf.py` 8/8 exit `0`, 8 live vectors + 6 MB resource-stop exit `2`, 5 planted ELF tamper controls exit `!= 0`; clean-clone PASS (`0`) | **NC + STATIC ELF VERIFIED; below `svc #0` narrowed to AS (`A-KERNEL`/`A-ISA`)** | formal HOL4 entry-state lift for ELF `_start`; hosted Linux ARM64 CI replay (V5) |
| **X8** | MISSING (generic trace only) | `feat/x4-x8-x10-hol` (`fbf2481e9`): `forge_refundX8Glue` (`ML-01..ML-04` + `G5` `XG_compose`) exit `0` (`complete=True`, 4 `bool` axioms, `DISK_THM` only); planted drop-`arm8_ok` control exit `1` (`caught=True`); clean-clone replay PASS (`0`) | **MISSING (full row); glue sub-part MC** | `ML-05..ML-15` full ARMv8 trace lift; below `svc #0` is X11 (`A-KERNEL`/`A-ISA`) |
| **X10** | MISSING (model halt register only) | `feat/x4-x8-x10-hol` (`fbf2481e9`): `forge_refundExitStub` (`arm8-heap`) + `forge_refundExitStep` composed with `LE-0004` (`refund_profile_a_sl_exit_never_zero_on_resource_stop`): Success -> 2 L3 ARMv8 steps to `svc #0` with `x0=0, x8=94`; Resource_limit_hit -> 3 steps to `svc #0` with `x0=2, x8=94` for ANY 64-bit `x0 <> 0` (`exit=0`, `complete=True`, 4 `bool` axioms, `DISK_THM` only); planted 32-bit `cbz w0` control exit `1` (`caught=True`); live 6 MB Linux ELF resource-stop exit `2` | **MC down to Linux `svc #0` boundary** | kernel `SYS_exit_group` semantics (`A-KERNEL`) |
| **X15** | MISSING (uncommitted prototype) | `feat/x15-x16-fail-closed-signer` (`635216d2c`): committed `impl/M1FailClosedCaller.dfy` (0 axioms, audit == empty baseline, neg exit-0-only exit `4`, `False0` caught) + promoted `scripts/m1_frame.py` and `scripts/m1_fail_closed.py`; 58 strict prefixes + D0..D12 refused; real M1 Mach-O checks exit `0`; clean-clone PASS (`0`) | **MC (caller model) + NC (Python wrapper)** | Python wrapper refinement |
| **X16** | MISSING (signer used compiled Dafny JS) | `feat/x15-x16-fail-closed-signer` (`635216d2c`): `ts/refund-finality/m1_minter.ts` consumes pinned M1 binary via `scripts/m1_fail_closed.py`; `exit_x15_x16.py` 28/28 exit `0`, independently verified Ed25519 signature, 8/8 negative controls refused; clean-clone PASS (`0`) | **NC (M1-gated signer)** | TypeScript refinement; owner merge |
| **U7** | TU (power loss untested) | `feat/u7-crash-recovery` (`72710485f`): `impl/StorageCrashContract.dfy` (0 axioms, audit == empty baseline, neg ack-before-fsync exit `4`, `False0` caught) + `scripts/exit_u7_crash_recovery.py` 15/15 exit `0` (14 real `SIGKILL` mid-write points, 63 WAL + 11 ratchet torn tails, fault-injected pre-`sync_all` page-cache loss, 2 mutated `sink.rs` controls caught); clean-clone PASS (`0`) | **MC (storage contract) + FINITE TEST (crash suite)** | refinement to `sink.rs` (U5b); Linux CI run (V5) |
| **V1** | MC (second extraction TU) | `feat/v1-second-extraction` (`aa887df43`): pure-Python Mach-O64 parser `scripts/exit_v1_second_extraction.py` independently verifies `cake_main`, `cake_bitmaps`, and 27-insn `_cml_main` without `otool`/`nm`/HOL; 5/5 exit `0`, 3 1-byte flip controls exit `!= 0`; clean-clone PASS (`0`) | **MC (independent second extraction verified)** | hosted CI replay (V5) |
| **V3 + V4** | TU / MISSING | `feat/v4-proof-closure` (`9c4b7149a`): `dat_guard.sml` + `closure_export.sml` + `check_closure.py` + pinned manifest (`541` ancestor `.dat` SHA-1/SHA-256, `39` canonical defs, `258` loaded `.dat`s, 4 `bool` axioms, `DISK_THM` only); `exit_v4_proof_closure.py --case all` exit `0` (5 real manifest tamper controls exit `1`, 11 synthetic controls exit `0`, `walk_sha1_chain.py` 541/541 exit `0`, live 1-byte mutated `.dat` caught by `dat_guard` exit `1`); clean-clone controls PASS (`0`) | **MC (model, same machine)** | independent second-machine replay (V5) |
| **V5** | MISSING | `feat/owner-handoff-e2e`: additive `.github/workflows/m1-e2e-replay.yml` prepared for `ubuntu-24.04-arm` + `ubuntu-latest` | **MISSING (workflow prepared; hosted CI NOT RUN)** | owner PR merge + hosted GitHub Actions run |
| **S1, E2, E4, M4b** | MISSING | `feat/owner-handoff-e2e`: exact solo-safe zero-bypass ruleset (`ruleset-main-solo-safe.json`, `bypass_actors: []`, `approvals: 0`, `forge/proof-gate` `integration_id: 15368`), two-account ruleset (`ruleset-main-two-account.json`), and exact YubiKey/ruleset/non-admin/vfkit commands in `proposals/e2e-owner-handoff/OWNER_COMMANDS.md` | **OWNER_GATED** | Mack runs owner commands |

## 2. Links still OPEN (explicitly NOT relabeled irreducible — keeps `end_to_end=false`)

- **X7 (R6 remaining pieces)**: R6 main V-spec and HOL4 "no `close`/`open_in`" proof remain open (natively mitigated on the static Linux ELF which has zero `open`/`close` syscalls, but HOL4 R6 model proof is not complete).
- **X8 (`ML-05..ML-15`) & X11e (`ML-08`/`ML-09`)**: full ARMv8 instruction-by-instruction trace lift and processor-bit erasure run lift remain open.
- **U3 / T19**: hardened `sink.ts` is not yet merged on `main` (owner merge pending).
- **U5b**: formal refinement from `StorageCrashContract.dfy` / `ShellCoreV6.dfy` to `src/silicon_sink/sink.rs` / `ts/refund-finality/sink.ts` remains open.
- **S8 (T4i)**: stdin byte-encoding link from raw bytes to the 9 canonical values remains open.
- **V5**: hosted GitHub Actions independent-runner replay has not yet executed.
- **Irreducible assumption approval**: Mack must review and approve [ASSUMPTIONS_FOR_OWNER.md](../../ASSUMPTIONS_FOR_OWNER.md) before `end_to_end=true` may ever be proposed.
