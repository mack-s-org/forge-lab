<!-- For the owner to APPEND to unsure.md. ID chosen as the next free one:
origin/main is at U928; open PR #89 uses U930. U932 avoids U929-U931 in case
pending PRs take them. The agent did NOT edit unsure.md (append-only, protected;
this is a proposal). Adjust the ID at append time if needed. -->

## U932 — Section 3 approval-and-merge boundary: proposal only, verified holes, unapplied diffs

- Refs U921 (assurance-chain Reports B/D; edges A1.4, A9.6, A9.9, A9.10/H_LOG),
  the m1b admission reports (B5, D8), and the Section 3 directive
  (`.directives/DIRECTIVE_SECTION3.md`). Scope: PROPOSAL. Nothing applied,
  nothing merged, no PR opened. Deliverables under
  `proposals/approval-boundary-20261120/`.
- Verified facts (read-only, 2026-11-20):
  - Ruleset `protect-main` (id 26065125) is active and has a `pull_request` rule
    (1 review, code-owner, last-push approval, thread resolution, squash only),
    `required_linear_history`, `deletion`, `non_fast_forward`. It has **no
    `required_status_checks`**. `bypass_actors` = `[{actor_id:5 RepositoryRole,
    bypass_mode:pull_request}]`; `current_user_can_bypass:"pull_requests_only"`.
    So the agent's admin token CAN bypass the merge rule; today's agent merges
    were in effect admin bypasses.
  - The hosted gate `forge/proof-gate` RUNS on `ubuntu-22.04` (supported) and
    already exits non-zero and posts a `failure` status on UNSUPPORTED (exit 3)
    and REJECTED (exit 1): PR 88 "Rejected", PRs 84-87 "Unsupported", all shown
    FAILED, `verify fail` / `report pass`. The directive's "passes green on
    Unsupported" is CORRECTED: the check is shown FAILED; the defect is that a
    failed/absent check does not BLOCK (not required + admin bypass). One real
    workflow fail-open remains: `report` runs only when `report_ready==true`, so
    a `pr_check.py` crash posts no status at all.
- Live holes confirmed by the harness (`tests/run_all.py`): (1/4) `gate/
  approval.py` accepts an unsigned, hand-written approval record present in the
  trusted base — NO signature is checked; (7) the gate is not a required,
  non-bypassable check; (9) approval records carry no head-revision binding or
  nonce, so an approval can be replayed onto another revision with equal hashes.
  Attacks 2/3 (reuse/tamper) are already rejected by exact-hash binding; 5/6/8
  (toolchain/artifact/race) are rejected by gate logic but MOOT until hole 7 is
  closed.
- Proposed, UNAPPLIED: `RATIFICATION_DIFFS/01` (workflow fail-close, READY,
  `git apply --check` exit 0), `02` (SSHSIG in `gate/approval.py`,
  DRAFT/UNVERIFIED — a frozen PR-gate module, not Tier-0 ratifiable, needs owner
  merge and a real key to test), `03` (README governance edit, apply LAST).
  Human-only steps in `HUMAN_CHECKLIST.md`: register a hardware `ed25519-sk` key
  to `governance/allowed_signers`; scope the agent token (no merge, no admin);
  make `forge/proof-gate` required and remove the admin bypass.
- Uncertainty: diff 02 is not run end-to-end; the fail-close vs. doc-PR choice
  (DESIGN 2.5) is open; existing unsigned approval records need re-approval or a
  grandfather decision under the signed scheme.
- Impact: until the human steps and diffs are applied, approval and merge remain
  forgeable by the agent identity. This entry does not change that; it records
  the verified state and the proposed fix.
- Next check: after the owner completes `HUMAN_CHECKLIST.md` (a)-(c), re-run
  `tests/run_all.py` and confirm holes 1/4, 7, 9 report "rejected"; implement
  `test_signature_required.py` cases A-D against the patched gate.
