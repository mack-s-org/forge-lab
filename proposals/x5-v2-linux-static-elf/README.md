# Links X5 + V2 + X10: Static, Loader-Free Direct-Syscall Linux ARM64 ELF Refund Binary

Status: `end_to_end=false`. Built and verified on Linux ARM64 (`alpine:3`, `aarch64`).

## Why Linux ELF (not macOS Mach-O)
Apple Darwin/XNU forbids completely static, `dyld`/`libSystem`-free direct-syscall Mach-O binaries.
Targeting a static, non-PIE, loader-free Linux ARM64 ELF eliminates the entire dynamic loader (`ld.so`/`dyld`),
`libc`/`libSystem`, `malloc`, `.got`/`.plt`, `PT_INTERP`, and `PT_DYNAMIC` attack surface (Link V2) and fixes
entry-state addresses by static linker layout (Link X5).

## Properties Verified by `scripts/exit_x5_v2_linux_elf.py`
1. **Loader-free static ELF64 AArch64 (`ET_EXEC`)**: zero `PT_INTERP`, zero `PT_DYNAMIC`, zero `.got`/`.plt`/`.rela.*`.
2. **Exact HOL4-proved code & bitmap slices (V1/V2)**:
   - `cake_main` (130,436 bytes): SHA-256 `3c67983c93b3f7bbb340c2c517f6315ae2dc6260f2b401fb09d3b5a24ba15deb` (byte-identical to `forge_refundImage`).
   - `cake_bitmaps` (20,248 bytes): SHA-256 `68d3f080066fdaeb12ff1c061a875b1502172be0857a2af02f77f6f18f36fb76` (byte-identical to `forge_refundImage`).
3. **Minimal 3-syscall surface**: scanning all `.text` instructions finds **exact 3 `svc #0`** instructions in the entire binary:
   - `SYS_read (63)` (stdin fd 0 only),
   - `SYS_write (64)` (stdout fd 1 / stderr fd 2 only),
   - `SYS_exit_group (94)` (via 64-bit `cml_exit`).
   Zero `openat`, zero `close`, zero `mmap`, zero `execve`, zero `socket`.
4. **Model-total FFI (fixes U393 / X6)**: `linux_minimal_ffi.c` has zero `assert`/`abort` calls; `fficlose` with `alen == 0` and `ffiopen_in` return cleanly without syscalls or aborts.
5. **64-bit exact `cml_exit` (X10)**: `cbz x0, +8; mov x0, #2; mov x8, #94; svc #0` (exact bytes `400000b4400080d2c80b80d2010000d4`, matching `forge_refundExitStep` in HOL4). Any non-zero 64-bit `x0` exits 2 (never 0).
6. **Planted negative controls**: `PT_INTERP` injection, 1-byte code flip, 1-byte bitmap flip, 32-bit `cbz w0` exit patch, and extra `svc #0` injection are all refused.

## Remaining Irreducible Boundary
Below the Linux kernel `execve` / `svc #0` boundary (initial `PT_LOAD` mapping and syscall semantics), hardware CPU and Linux kernel behaviour remain irreducible assumptions (Link X11, listed in `ASSUMPTIONS_FOR_OWNER.md`).
