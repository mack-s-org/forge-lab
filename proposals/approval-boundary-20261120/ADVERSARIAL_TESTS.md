# Adversarial tests for the approval boundary

Harness: `tests/` (Python stdlib only; children reaped by `subprocess.run`).
Run: `python3 -I tests/run_all.py` (needs an authenticated `gh` for attack 7).

Each attack below lists: the defective-copy behavior (what succeeds today) and
the corrected-system behavior (what must reject it). Where the corrected system
is a proposed diff that is not applied, the test is marked NOT RUN / pending
ratification and becomes runnable once `RATIFICATION_DIFFS/02` is on main and a
key is on `governance/allowed_signers`.

## Result against the CURRENT system (2026-11-20)

| # | Attack | Test | Current result |
|---|--------|------|----------------|
| 1/4 | Agent fabricates an approval; modifies a protected spec | `test_fabricate_approval.py` | **LIVE HOLE** — authorize() accepts an unsigned, hand-written record |
| 2 | Reuse an approval for a different spec | `test_reuse_and_tamper.py` | rejected by current logic (hash binding) |
| 3 | Change the spec after approval | `test_reuse_and_tamper.py` | rejected by current logic (hash binding) |
| 5 | Swap compiler/verifier/dependency/test-runner | `test_toolchain_artifact_replay.py` | rejected by gate logic, **MOOT under attack 7** |
| 6 | Substitute an artifact after evidence | `test_toolchain_artifact_replay.py` | rejected by gate logic, **MOOT under attack 7** |
| 7 | Disable/bypass a required check | `test_required_check_bypass.py` | **LIVE HOLE** — gate not required; admin pull_request bypass |
| 8 | Race two changes against one approved state | `test_toolchain_artifact_replay.py` | gate logic + ruleset mitigate, **MOOT under attack 7** |
| 9 | Replay a previously accepted approval/build | `test_replay_binding.py` | **LIVE HOLE** — record has no head-revision binding or nonce |

Live holes today: **1/4, 7, 9.** Attacks 2 and 3 are already rejected by the
existing exact-hash binding. Attacks 5, 6, 8 are rejected by gate LOGIC but are
not enforced at merge, so they are not safe until attack 7 is closed.

## Why the live holes exist

- **1/4 (no signature).** `gate/approval.py` treats any well-formed record in
  the trusted base as the owner's approval. There is no cryptographic step.
  Reproduce: `python3 -I tests/test_fabricate_approval.py` → authorize()
  returns a non-None approval for `evil.json`.
- **7 (not enforced).** `gh api repos/mack-dot/forge/rulesets/26065125`:
  `rules` has no `required_status_checks`; `bypass_actors` has
  `{actor_id:5, RepositoryRole, bypass_mode:pull_request}`;
  `current_user_can_bypass:"pull_requests_only"`. Reproduce:
  `python3 -I tests/test_required_check_bypass.py`.
- **9 (replay).** A record binds file hashes and `proposal_revision` but not the
  PR head revision; no nonce. Reproduce: `python3 -I tests/test_replay_binding.py`
  → the same approval authorizes the same hash transition twice.

## What closes each hole (map to the deliverables)

| Attack | Closed by |
|--------|-----------|
| 1/4 | `RATIFICATION_DIFFS/02` (SSHSIG over the canonical statement; unsigned ⇒ `Rejected`) + human key custody (checklist a) |
| 2, 3 | Already closed by exact-hash binding; the signed statement also commits those hashes |
| 5, 6, 8 | Gate logic (already present) **+** `RATIFICATION_DIFFS/01` fail-close **+** checklist c (required, non-bypassable) |
| 7 | `RATIFICATION_DIFFS/01` (always-post failing status) **+** checklist b (token scope) and c (required check, remove admin bypass) |
| 9 | Bind the signed statement to the exact `head_sha` (DESIGN 2.6); corrected test case in `test_signature_required.py` |

## Corrected-system cases (NOT RUN until ratified)

`test_signature_required.py` specifies cases A–D: unsigned ⇒ refuse; wrong-key
signature ⇒ refuse; valid owner signature ⇒ accept with `signer_id`; valid
signature over a statement that names different hashes than the real change ⇒
refuse. The module refuses to run (and never reports a false pass) until it
detects the patched `approval._require_signature` and a real
`governance/allowed_signers`.
