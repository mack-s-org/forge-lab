# Goal 19

## Goal

Cut out the entire Node.js, V8, npm, and SQLite layer from the trusted effect boundary—wiring the HOL4/CakeML-verified ARM64 native binary (b8ed5ec2…) directly to a zero-dependency, <200-line `#![forbid(unsafe_code)]` Rust binary write-ahead-log (WAL) sink, and validating it under continuous kill -9 crash injection and 10 GiB pipe floods.

## Directive (owner's text, verbatim)

```text
MASTER FRONTIER DIRECTIVE: THE NATIVE SILICON SINK
(CAKEML ARMV8 NATIVE BINARY -> ZERO-DEPENDENCY NATIVE WAL SINK WITH HARDWARE FSYNC)
DOCTRINE: "NEVER FAKE ANYTHING" — STRICT EPISTEMIC ACCOUNTING — ZERO V8 IN THE TCB

MISSION GOAL
Exise the entire JavaScript / Node.js / V8 / SQLite runtime from the trusted
execution path of the Refund Finality boundary. Replace it with an unbroken
native pipeline running directly on Apple Silicon ARM64 hardware:
  Raw Stdin Bytes -> CakeML ARM64 Binary (b8ed5ec2...) -> Atomic Pipe ->
  Native WAL Sink (sink.rs, #![forbid(unsafe_code)], 0 crates) ->
  POSIX fsync() Hardware Barrier -> Authorized Outbound Dispatch.

Every committed effect e must strictly satisfy:
  Committed(e) ==>
    SpecCleared(e) /\
    AcceptedByCakeMLARMv8Binary(e) /\
    CASMatched(e) /\
    FreshRequest(e) /\
    MonotonicEpoch(e) /\
    DurableWalFsync(e)
under explicit, audited OS kernel/syscall environmental assumptions.

==============================================================================
PRE-FLIGHT & HARD REPOSITORY RULES
==============================================================================
1. Inspect git status, running jobs, and current branch.
   - If PR 58 or any prior PR is still OPEN on origin, STOP and report.
   - Start from clean origin/main in branch `feat/native-silicon-sink`.
   - Do NOT touch untracked `.toolchain`, `node_modules`, or `results/`.
2. Protected paths stay at ZERO edits:
   - Do NOT modify `spec/`, `spec.lock`, `policy/`, `governance/gate-ratifications/`,
     `package.json`, `package-lock.json`, or `tsconfig.json`.
   - Do NOT edit the 8 froate modules in `gate/`.
   - Zero new npm packages. Zero external Cargo crates.
3. Preserve all existing evidence:
   - Slice 1 (`c7f2f41c...`), Slice 2 (`2721a293...`), Slice 3 (`3cdfebfc...`),
     and M1 Conformance (`f55391da...`) bundles MUST remain 100% byte-identical
     in scratch-clone checks.
   - All 28 Stage EXIT checks must pass exit 0.
4. Epistemic honesty:
   - Keep `in_logic_compiler_proof`, `native_wal_crash_tested`, `source_proof`,
     and `os_kernel_assumption` strictly separate in all schemas and reports.
   - Global `end_to_end=false` remains printed: macOS Darwin kernel, Mach-O
     loader, CakeML C basis stub, and physical SSD firmware remain explicit
     assumptions.
5. Single-loop execution: Keep design, Rust/Python code, and repairs in ONE
   main loop. Spawn subagents ONLY for (a) heavy crash-injection runs and (b)
   ONE fresh-context adversarial review before PR creation.

==============================================================================
PHASE 1: RECON & HARDWARE COMPONENT BINDING (PAUSE FOR APPROVAL)
==============================================================================
Inspect the existing native artifacts on disk:
- The compiled CakeML ARM64 native binary `b8ed5ec2...` (verify it runs natively
  on this Apple Silicon Mac via `arch` check).
- Local `rustc 1.92.0` (confirm `rustc -V` and that standalone compilation
  without Cargo works).
- Pinned vector corpus from `tests/refund-finality/` and Wave Gate 1.

Deliverable for Phase 1:
Print a 15-line architecture specification for the native pipeline:
1. Exact binary WAL record format (fixed-size binary struct with magic, epoch,
   pre-state hash, request ID, amount, and CRC32/checksum).
2. Concurrency model: OS file locking (`flock`) + monotonic epoch ratchet to
   permanently close the backup-rollback attack (C-ATT-10 / rollback exploit).
3. Exact anonymous OS pipe / descriptor protocol between the native sink and
   `b8ed5ec2...`.
4. Stop and wait for my explicit go-ahead before writing code.

==============================================================================
PHASE 2: BUILD THE NATIVE SINK (src/silicon_sink/sink.rs)
==============================================================================
Write `src/silicon_sink/sink.rs` under these strict constraints:
1. `#![forbid(unsafe_code)]` at the top of the file.
2. Standard library ONLY (`std::fs`, `std::io`, `std::os::unix`, `std::process`).
   Zero external crates. Compiles cleanly with:
   `rustc -D unsafe_code -C opt-level=3 src/silicon_sink/sink.rs -o build/silicon/native_sink`
3. Pipeline Mechanics:
   - Takes incoming request over standard input or domain socket.
   - Pipes request into `b8ed5ec2...` over an anonymous OS pipe.
   - Reads exact decision frame from the CakeML ARM64 binary.
   - If rejected: drops authority immediately, emits 0 effects, writes nothing.
   - If accepted:
     a. Validates request ID canonical format (rejects `\0`, index substitutions,
        and whitespace variations).
     b. Reads the current WAL tail: verifies `pre_state_hash` matches current
        state AND `request_id` has never been committed.
     c. Verifies monotonic epoch (rejects state rollback / stale backup replay).
     d. Writes 64-byte binary record to `ledger.wal`.
     e. Calls `File::sync_all()` (kernel `fsync` syscall to force hardware SSD
        flush).
     f. Dispatches effect callback ONLY after `sync_all()` returns exit 0.
4. Clean diagnostic error codes: distinct exit/return codes for
   `STALE_STATE_HASH`, `DUPLICATE_REQUEST_ID`, `MALFORMED_ID`, `EPOCH_REGRESSION`,
   and `CAKEML_REJECTED`.

==============================================================================
PHASE 3: THE BRUTAL FAULT-INJECTION & 10 GIB FLOOD SUITE
==============================================================================
Build `tests/silicon_sink/test_silicon_crash.py` and `scripts/exit_silicon_sink.py`:
1. The `kill -9` Crash Matrix:
   - Spawns concurrent refund worker processes against a single `ledger.wal`.
   - Sends randomized `SIGKILL` (`kill -9`) signals at 5 distinct microsecond
     cut-points:
       (a) pre-WAL write,
       (b) mid-write (partial record),
       (c) post-write / pre-fsync,
       (d) post-fsync / pre-dispatch,
       (e) mid-dispatch.
   - Reboots the native sink after each kill and verifies:
       - 0 corrupted records admitted on recovery.
       - Exactly 0 double-refunds or double-credits committed.
       - Partial/truncated WAL records are cleanly discarded at recovery.
       - Re-running the interrupted request either completes cleanly once or
         safely detects the already-committed transaction.
   - Minimum 100 randomized kill iterations; 100% must recover cleanly.
2. The 10 GiB No-Newline Native Flood:
   - Streams `10,737,418,240` bytes with no newline directly through the native
     pipeline into `b8ed5ec2...`.
   - Asserts peak RSS memory stays flat (below 50 MiB).
   - Asserts zero process crashes or memory leaks.
   - Asserts the very next valid request on the next byte executes and commits
     in under 2 milliseconds.
3. Concurrent TOCTOU Race Storm:
   - 100 concurrent native processes firing refunds against a single account
     balance. Exactly 1 must commit; 99 must fail with `STALE_STATE_HASH`.
     Total money refunded must strictly equal the single authorized amount.
4. Negative Mutations (N/N checks):
   - At least 10 deliberately mutated copies of `sink.rs` (removing `fsync`,
     removing CAS check, ignoring epoch, ignoring request ID uniqueness, etc.).
   - The test suite must fail on 100% of the mutated copies.

==============================================================================
PHASE 4: SCRATCH-CLONE VERIFICATION, TCB AUDIT & PR CREATION
==============================================================================
1. Run ONE fresh-context adversarial review against `sink.rs` and the test
   harness. Fix any confirmed FAIL-OPEN, HIGH, or MEDIUM issues in one pass.
2. Verify in a fresh scratch clone:
   - All 28 Stage EXIT cases exit 0.
   - `check_frozen_pr_gate.py` exits 0.
   - Slices 1, 2, 3, and M1 conformance bundle digests remain byte-identical.
   - `scripts/exit_silicon_sink.py` passes 100%.
3. Produce `proposals/forge2-native-silicon-sink/REPORT.md`:
   - Full TCB Comparison Table: Old Node/V8/SQLite Stack vs. Native Silicon Sink.
   - Exact lines of code added (`<250` LOC Rust, 0 crates).
   - Exact measured latency, throughput, peak memory, and crash recovery stats.
   - Complete Epistemic Assurance Table: what is CakeML-proved, what is
     native-crash-tested, and what remains an explicit OS/hardware assumption.
4. Commit, push `feat/native-silicon-sink`, open PR without admin bypass or
   self-merge, confirm hosted `pr_check.py == 3` (UNSUPPORTED, expected),
   print the complete EXIT table + PR URL, and PAUSE for my review and merge.
```
