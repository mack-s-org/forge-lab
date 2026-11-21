# Ratification diffs — index, status, and one decision for the owner

All diffs apply cleanly against `main` (origin/main, verified with
`git apply --check`, exit 0 each, and exit 0 combined). They were authored and
checked in a read-only worktree at origin/main; nothing is applied here. The
`a/` and `b/` paths are repo-root relative, so apply from the repo root:

```
git apply proposals/approval-boundary-20261120/RATIFICATION_DIFFS/01-proof-gate-fail-closed.diff
```

| Diff | Target | Path class | Status | `git apply --check` |
|------|--------|-----------|--------|---------------------|
| `01-proof-gate-fail-closed.diff` | `.github/workflows/proof-gate.yml` | protected workflow | READY | exit 0 |
| `02-gate-approval-sshsig.diff` | `gate/approval.py` | **frozen PR-gate module** | **DRAFT / UNVERIFIED** | exit 0 |
| `03-readme-governance.diff` | `README.md` | docs (apply LAST) | READY, conditional | exit 0 |

## Important path facts

- `gate/approval.py` is in `PR_GATE_FILES`. It is **not** Tier-0 ratifiable
  (no control runs a changed PR gate). It changes **only by the owner's
  explicit merge**, not through a `governance/gate-ratifications` record. So
  diff 02 is a direct owner-merge item, reviewed by hand.
- `governance/allowed_signers` and the new `governance/approvals-sig/` are under
  `governance/`, which is outside `RATIFIABLE_PREFIXES = (gate/, toolchain/)`.
  They already change only by the owner's explicit merge; no agent ratification
  can touch them. No diff is needed to protect them — only the human act of
  creating `allowed_signers` (checklist a).

## Diff 02 is DRAFT / UNVERIFIED — why

It is a substantial change to a frozen module and it calls
`/usr/bin/ssh-keygen -Y verify`, which cannot be exercised without a real
hardware-backed owner key and a real signature. The diff is syntactically valid
(the patched file parses) and applies cleanly, and it carries the exact intended
behavior (SSHSIG over the canonical statement; a missing/invalid signature on a
hash-matching record is a hard `Rejected`; O_NOFOLLOW + fstat key hygiene). It
has NOT been run end-to-end. Before merging it the owner should: add fixtures to
`tests/test_signature_required.py` (a throwaway signer, `ssh-keygen -Y sign`,
cases A–D), confirm the canonical statement bytes match what the owner's signing
step produces, and have it reviewed by a fresh context. The records must also
gain the new fields `intent`, `signer_id`, and a `.sig` file under
`governance/approvals-sig/<id>.sig`; existing records (`gate/approvals/fees-v2
.json`, `governance/gate-ratifications/0001-print-effects.json`) would need
re-approval under the signed scheme or an explicit grandfather decision.

## One decision the owner must make: fail-close vs. doc PRs (DESIGN 2.5)

Making `forge/proof-gate` a required check means `UNSUPPORTED` (exit 3) blocks
merge. Today `UNSUPPORTED` is the EXPECTED verdict for doc/proposal PRs.

- **(A) Strict fail-close.** Required check must be exit 0. Doc PRs then need a
  signed allow or a separate path. Safest, most friction.
- **(B) Scoped fail-close (recommended).** Add a gate verdict "all changed files
  are outside every claim AND outside every protected path ⇒ ALLOWED (exit 0)",
  and reserve `UNSUPPORTED`/failure for "a protected path changed without a
  verified approval". Keeps doc PRs flowing; fail-closes protected paths. This
  needs a careful, separately-reviewed change to `gate/incremental.py`
  classification — NOT included here; it is flagged as a follow-up DRAFT so the
  enforcement-critical parts (signature + required/non-bypass) do not wait on it.

Diffs 01 and the checklist do not depend on A vs. B. If you require the check
before choosing B, doc PRs will block — pick A's manual path or hold doc PRs
until B lands.
