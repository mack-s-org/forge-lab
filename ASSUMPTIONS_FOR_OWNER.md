# Irreducible Assumptions for Owner Approval (`ASSUMPTIONS_FOR_OWNER.md`)

**Status:** `end_to_end=false`. Draft for owner review. Nothing here is approved until Mack explicitly reviews and merges this file.

## Rule
Only assumptions that CANNOT be discharged by proof with the available tools belong here.
"Hard", "slow", or "failed attempts" NEVER qualify as irreducible. Every item below states:
1. Exact narrowed wording;
2. Written argument why no proof with available tools can discharge it;
3. Concrete falsifier / mitigation.

---

## 1. Allowed Irreducible Assumptions

### A-ISA — Physical CPU Matches the L3 ARMv8-A ISA Model (Link X11, hardware layer)
- **Exact wording:** The physical ARM64 processor executing the static ELF instructions implements the semantics of the pinned HOL4 L3 ARMv8 model (`arm8_target` / `NextStateARM8`) for every instruction executed in `cake_main`, `cml_main`, `_start`, and `cml_exit`.
- **Why irreducible:** Formal proofs inside HOL4/Dafny reason over mathematical ISA models, not physical transistor silicon or microcode errata. No software verifier can prove physical hardware obeys its ISA specification.
- **Mitigation / falsifier:** Differential conformance across independent ARM64 hardware + CI runners (`ubuntu-24.04-arm`, macOS Apple Silicon).

### A-KERNEL — Linux Kernel / Firmware Between Steps & Across `svc #0` (Link X11, OS layer)
- **Exact wording:** On Linux ARM64 executing the static, loader-free ELF binary (`refund-linux-arm64-static`, zero `PT_INTERP`, zero `PT_DYNAMIC`, zero `.got`/`.plt`):
  1. `execve` maps the two `PT_LOAD` segments verbatim into virtual memory and transfers control to `_start` with zeroed `.bss`;
  2. Between user-space instructions, the kernel preserves user registers and mapped segment memory;
  3. The ONLY three `svc #0` instructions in `.text` (`SYS_read = 63` on fd 0, `SYS_write = 64` on fd 1/2, `SYS_exit_group = 94`) perform Linux kernel read/write/exit_group semantics accurately and terminate the process with the low 8 bits of `x0` (`0` for Success, `2` for Resource_limit_hit).
- **Why irreducible:** In the pinned L3 ARMv8 model, `svc #0` is a fault/boundary outside user-mode semantics; Linux kernel C/assembly and hardware MMU/firmware are not verified in HOL4 or Dafny.
- **Narrowing achieved (X5 + V2 + X10):** Eliminated `dyld`, `libSystem`, `glibc`, `ld.so`, `malloc`, `.got`/`.plt`, `openat`, and `close` entirely; reduced the kernel interface to 3 audited `svc #0` sites.
- **Explicit exclusion:** The processor-bit erasure run lift (`X11e`, `TBI0`/`SA0` ML-08/ML-09) is **NOT** claimed as irreducible here; it remains open proof work.

### A-PROOF-KERNELS — Trusted Proof Checkers and Solvers
- **Exact wording:** The pinned HOL4 kernel (`9783a499`) running on Poly/ML 5.9.2, and pinned Dafny 4.11.0 with Boogie and Z3 4.12.1, are logically sound (do not prove `False` from valid inputs without axioms/oracles).
- **Why irreducible:** By Gödel's second incompleteness theorem and the de Bruijn criterion, a proof checker cannot establish its own soundness from inside itself.
- **Mitigation / falsifier:** Every theorem closure is scanned for axioms (`bool` 4 axioms only in HOL4; zero axioms / `gate/expected-audit.md` byte-equal in Dafny), zero non-`DISK_THM` oracles, zero `assume`/`expect`/`cheat`/`mk_thm`, and paired with planted negative controls that exit != 0; independent CI replay (V5) eliminates single-machine corruption.

### A-KEY — Physical Key Custody and Ed25519 Hardness (Links S1, U6)
- **Exact wording:** (a) The owner's hardware FIDO2 signing key (`sk-ssh-ed25519`, Link S1) remains physically under Mack's custody and cannot be operated by an agent process; (b) the minter's Ed25519 signing key (Link U6) is confidential to the host boundary outside the untrusted agent; (c) Ed25519 is EUF-CMA unforgeable.
- **Why irreducible:** Physical custody and computational cryptographic hardness assumptions cannot be discharged by deductive proof tools.
- **Mitigation / falsifier:** Hardware touch-required YubiKey (S1), airlock host-side key monopoly (M2.1), non-admin agent GitHub identity (E4).

### A-CROSS-SEM — Cross-Tool Semantic Identification `BETA-PLAIN` (Link S7)
- **Exact wording:** On the 10-operator fragment narrowed by APEX-2 (`/\\`, `\\/`, `==>`, `<=>`, `~`, `=`, `<=`, `+`, `-`, integer literals, integer-sequence literals) over mathematical integers, booleans, and byte sequences `< 256`, the printed Dafny predicate `FlatPlain` (`HolLink.dfy`) has the same mathematical meaning as the HOL4 predicate `flat_plain` (`forge_refundFlatContract`).
- **Why irreducible:** No available tool in the pinned toolchain formalizes Dafny 4.11's semantics inside HOL4 or HOL4's logic inside Dafny. APEX-2 already eliminated the patched exporter (`S4`) and export reader (`T2b`) from the contract-link path and narrowed the cross-tool boundary to this single plain 10-operator formula (32 controls verified).

---

## 2. Explicitly NOT Irreducible (Still Open / Owner-Gated — Keeps `end_to_end=false`)

The following items are **NOT** irreducible assumptions and MUST NOT be relabeled as such:
- **S1** (OWNER_GATED): Mack runs physical YubiKey signing steps.
- **E2 / E4** (OWNER_GATED): Mack applies solo-owner-safe GitHub ruleset JSON and removes admin token from agent environment.
- **M4b** (OWNER_GATED): Mack validates macOS `vfkit` microVM boundary.
- **X7 (R6 remaining pieces)**: R6 main V-spec and "no `close`/`open_in`" HOL4 lemma (partially mitigated by loader-free ELF having zero `open`/`close` syscalls, but HOL4 R6 model proof remains open).
- **X8 (ML-05..ML-15) & X11e (ML-08/ML-09)**: Full ARMv8 trace-lift beyond `forge_refundX8Glue` (`ML-01..ML-04` + `G5`).
- **U5b**: Formal refinement proof from `StorageCrashContract.dfy` / `ShellCoreV6.dfy` to `src/silicon_sink/sink.rs` / `ts/refund-finality/sink.ts`.
- **V5**: Independent second-machine / GitHub Actions CI replay of all HOL4 + Dafny + ELF proofs (workflow prepared in `.github/workflows/m1-e2e-replay.yml`).
