# Approval-and-merge boundary (Section 3) — proposal

PROPOSAL only. Nothing here is applied, merged, or enforced. Every file is new;
no protected path is touched by this folder. For the owner to review and apply.

- `DESIGN.md` — the boundary: verified current state, the six requirements each
  mapped to a mechanism in this repo, and the honest human-only root of trust.
- `RATIFICATION_DIFFS/` — exact, unapplied diffs (all `git apply --check` exit 0
  against origin/main); `00-DECISION.md` indexes them and states the one owner
  decision (fail-close vs. doc PRs).
- `ADVERSARIAL_TESTS.md` + `tests/` — the attack plan and a runnable harness
  (`python3 -I tests/run_all.py`). Reports which attacks SUCCEED today.
- `HUMAN_CHECKLIST.md` — the ordered, human-only steps the agent must never do
  (key registration, token scope-down, make the gate required / remove bypass),
  each with a read-back verification.
- `UNSURE_ENTRY_U932.md`, `ROADMAP_NOTE.md` — records for the owner to append.

Verified headline: today approval and merge are forgeable by the agent identity
(no signature in `gate/approval.py`; the gate is not a required, non-bypassable
check; the admin token bypasses the merge rule). The diffs + the human steps
close that; the agent cannot close it alone.
