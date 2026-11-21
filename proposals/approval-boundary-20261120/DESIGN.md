# Approval-and-merge boundary (Section 3) — design

Status: PROPOSAL. Nothing here is applied, merged, or enforced. Every
file under `proposals/approval-boundary-20261120/` is new and touches no
protected path. The protected-path changes are unapplied diffs under
`RATIFICATION_DIFFS/` for the owner to ratify, plus human-only steps in
`HUMAN_CHECKLIST.md`.

Date: 2026-11-20. Author: agent (proposal only). `end_to_end=false`.

## 0. Honest root of trust (read first)

The agent runs as the owner's OS user with the owner's GitHub token. An
agent cannot build its own cage. Three things stay human-only and no
agent-side code removes the dependency:

1. **Signing-key custody.** The approval signature must come from a key
   the agent cannot use. That means an `ed25519-sk` key in the macOS
   Secure Enclave / Touch ID or a hardware security key, with
   `verify-required` (touch, and a PIN on a hardware token). The agent
   must never hold the key handle or be able to trigger a signature.
2. **The `allowed_signers` whitelist.** The gate trusts exactly the
   public keys in `governance/allowed_signers`. Registering that key is
   a human act (`HUMAN_CHECKLIST.md` step a). If the agent could edit
   that file and merge it, it could whitelist its own key.
3. **The ruleset and token scope.** Making the gate a REQUIRED,
   non-bypassable check and scoping the agent's token so it cannot merge
   to `main` or edit rulesets are GitHub-side acts by the owner
   (`HUMAN_CHECKLIST.md` steps b and c). Verified fact (below): today
   the agent's token CAN bypass the merge rule, so today's merges were
   admin bypasses.

Everything below reduces trust to these three human acts. It does not
eliminate them, and it does not pretend to.

## 1. Verified current state (checked, not taken on trust)

### 1.1 The `protect-main` ruleset (id 26065125)

`gh api repos/mack-dot/forge/rulesets/26065125` on 2026-11-20 returned:

- enforcement `active`, target the default branch.
- rules: `deletion`, `non_fast_forward`, `required_linear_history`, and
  `pull_request` with `required_approving_review_count=1`,
  `require_code_owner_review=true`, `require_last_push_approval=true`,
  `dismiss_stale_reviews_on_push=true`,
  `required_review_thread_resolution=true`, squash-only merges.
- **There is NO `required_status_checks` rule.** The hosted gate is not
  a required check.
- `bypass_actors`: one entry — `actor_id: 5` (`RepositoryRole`, the
  admin role) with `bypass_mode: pull_request`.
- `current_user_can_bypass: "pull_requests_only"`.

**Plain statement:** the agent's token can bypass the pull-request rule.
So the agent can merge to `main` without the required review, and
today's agent merges were in effect admin bypasses. The review rule is
real but not binding on the admin identity the agent runs as.

### 1.2 The hosted gate's real behavior (correction of the directive)

`gh pr checks` on 2026-11-20 PRs:

- PR 88: `forge/proof-gate  fail  "Rejected: a verification or policy
  obligation failed"`; job `verify fail`; job `report pass`.
- PRs 84–87: `forge/proof-gate  fail  "Unsupported: changes outside
  every established claim"`; `verify fail`; `report pass`.

The gate **runs on a supported runner** (`ubuntu-22.04`, Linux) and
**already exits non-zero** on UNSUPPORTED (exit 3) and REJECTED
(exit 1). `gate/post_pr_report.py:137-138` posts the commit status
`forge/proof-gate` with `state="failure"` whenever the exit code is not
0. The check is shown **FAILED, not green.**

So the directive's framing "passes green on Unsupported" is **not what
the evidence shows**. The true defect is two-fold and is at the
**merge boundary, not the check result**:

1. `forge/proof-gate` is **not a required status check** in the ruleset,
   so a FAILED (or absent) check does not block the merge.
2. The admin role has `bypass_mode: pull_request`, so even with a
   required check and the review rule, the agent's identity can merge
   over both.

A secondary, real fail-open path exists in the workflow itself: the
`report` job runs only `if: ... needs.verify.outputs.report_ready ==
'true'` (`.github/workflows/proof-gate.yml:59`). If `pr_check.py` raises
before it writes `report_ready=true` (a crash, an OSError, an
unexpected exit), the `report` job is **skipped** and **no
`forge/proof-gate` status is posted at all**. For a non-required check
that is invisible (looks like nothing ran). This is the only place where
"an errored/skipped verification" can fail to surface, and the diff in
`RATIFICATION_DIFFS/01` closes it by always posting a failing status.

"Unsupported" here is the gate's **semantic** verdict for a change whose
files no obligation lists (e.g. docs/proposals), not a runner problem.
That matters for fail-close design (section 2.5): making the check
required blocks doc-only PRs too, unless the gate is given an explicit
"outside all claims and all protected paths ⇒ allowed" verdict. That is
a design decision for the owner, flagged in `RATIFICATION_DIFFS/`.

### 1.3 How approvals are represented today (and the gap)

`gate/approval.py` authorizes a protected change in two ways, both read
ONLY from the trusted base checkout:

- **Spec approval:** a JSON record in `gate/approvals/*.json` whose
  `base_inputs` and `approved_inputs` are exact SHA-256 maps for
  `{spec/LedgerSpec.dfy, spec.lock}`, plus `proposal`,
  `proposal_sha256`, `proposal_revision` (example: `gate/approvals/
  fees-v2.json`).
- **Tier-0 gate ratification:** `governance/gate-ratifications/*.json`
  naming each changed `gate/`-or-`toolchain/` file with old and new
  SHA-256, with controls (`bugs/*.dfy` expected `rejected`).

**The gap:** these records are **plain JSON with no signature.**
`authorize()` trusts a record because it is present in the trusted base
checkout — i.e. it trusts the merge boundary. But section 1.1 shows the
merge boundary is bypassable by the agent's token. So an agent can
write `gate/approvals/evil.json` approving its own spec, merge it with an
admin bypass, and the gate then treats the next matching change as
approved. There is **no cryptographic step the agent cannot perform.**
This is the assurance-chain's missing edge A1.4 ("the `yes` came from the
owner … MISSING … signed approval over the spec hash") and A9.6
(trust-root) and A9.9 (run-record authenticity, ASSUMED) from
`proposals/assurance-chain-20261120/REPORT_B_DEPENDENCY_GRAPH.md`.

Note the digest binding that **already exists** and is sound: the record
binds exact file hashes, so reuse for a different spec or a change after
approval is already rejected at gate-logic level (see
`ADVERSARIAL_TESTS.md`). What is missing is the **signature** that ties
the record to the owner, and the **enforcement** that makes any of it
binding at merge.

## 2. The six requirements, each mapped to a mechanism in THIS repo

### (1) The human approves a canonical digest of the intent/spec

Define the **approval statement** `S` as canonical JSON (via the
existing `gate/common.py:canonical`, i.e. sorted keys, `(',',':')`
separators, UTF-8) with exactly these fields:

```
{
  "schema_version": 1,
  "namespace": "forge-approval-v1",
  "repository": "mack-dot/forge",
  "kind": "spec_approval" | "gate_ratification",
  "intent": "<one short human sentence of what is approved>",
  "base_inputs":    { "<path>": "<old sha256>", ... },   // sorted
  "approved_inputs":{ "<path>": "<new sha256>", ... },   // sorted
  "proposal": "<relative path>",
  "proposal_sha256": "<sha256 of the proposal file bytes>",
  "proposal_revision": "<git sha of the proposal>",
  "end_to_end": false
}
```

The **approved digest** is `D = SHA-256(canonical(S))`. These are exactly
the fields the current records already carry; the only additions are the
literal `namespace` and a human `intent` sentence. `S` is what the owner
signs; `D` names it in one line for logs. The hashed bytes are
`canonical(S)` — fully defined, order-independent, no ambiguity.

### (2) The approval is an SSHSIG by a key outside the agent's reach

The owner signs `S` with the hardware-bound key:

```
/usr/bin/ssh-keygen -Y sign -f <sk-key> -n forge-approval-v1 statement.json
```

producing an armored `SSHSIG` (`statement.json.sig`). The gate verifies:

```
/usr/bin/ssh-keygen -Y verify -f governance/allowed_signers \
    -I <owner-id> -n forge-approval-v1 \
    -s <sig-path> < <statement-bytes>
```

exactly as the Goal-21 native-cosign / MCP-proxy SSHSIG work does. Key
is `ed25519-sk` (`verify-required`), held in the Secure Enclave or a
hardware token. The public key lives in `governance/allowed_signers`
(a protected trusted-base file, human-registered). Reuse the same key
hygiene used there: open the signature and statement with `O_NOFOLLOW`
and `fstat` the descriptor before reading (reject symlinks, non-regular
files, and anything whose `st_ino`/`st_dev` changed between open and
read); never follow a path the candidate controls.

Signing `S` and not merely `D` lets the gate re-derive `D` from the same
bytes and refuse a signature whose statement does not match the exact
changeset (requirement 6).

### (3) The agent may change implementation, not approvals or specs

Express as path rules the gate AND the ruleset enforce. Reuse the
partition already in `gate/approval.py`:

- **Protected specs:** `SPEC_PATHS = {spec/LedgerSpec.dfy, spec.lock}`
  plus `spec/refund/*`. A change needs a signed `spec_approval`.
- **Gate / toolchain:** `RATIFIABLE_PREFIXES = (gate/, toolchain/)`
  needs a signed Tier-0 `gate_ratification`.
- **Never agent-ratifiable (add `allowed_signers` and the signature
  store to the existing excludes):** `gate/approvals/`,
  `gate/provenance/`, the PR-gate modules `PR_GATE_FILES`,
  `governance/allowed_signers`, and the new signature store
  `governance/approvals-sig/`. No ratification record may name these;
  they change only by the owner's explicit, non-bypassable merge.
- **Implementation / everything else:** the agent changes freely; the
  gate returns VERIFIED (exit 0) for covered impl changes and the
  explicit "outside all claims AND all protected paths" allow-verdict
  for benign non-protected changes (section 2.5). No approval needed.

### (4) Results bound to the exact approved digest, revision, toolchain, artifacts

What the PR receipt (`gate/pr_check.py` → `build/pr/receipt.json`)
**already** binds: `base_sha`, `head_sha`, `evidence_sha256`, the exact
replay command and `byte_identical` replay, and `coverage`. The
toolchain is installed from the trusted base (`toolchain/install_ci.py`)
and pinned in `toolchain/pins.json` / `spec.lock`. Generated-artifact
hashes are inside the evidence bundle.

**The missing field:** the receipt does not record the **approved
digest `D`** or the **signature-verification result**. Add to the
receipt: `approval_digest` (= `D`), `approval_signature_verified`
(bool), `signer_id`, and the record path. `authorize()` must return
only after a SIGNED record verified against `allowed_signers`; the
receipt then carries proof that this exact `{base_sha, head_sha,
evidence, toolchain}` tuple was tied to an owner signature over `S`.

### (5) The merge gate independently checks approval + all results, and is REQUIRED and non-bypassable

Independence: the gate runs trusted base code over the candidate as
pure data (`pull_request_target`, checkout of base `pr_check.py`); it
re-verifies the SSHSIG itself and trusts no candidate metadata (the
existing comment in `approval.py`: "nothing in the candidate authorizes
anything"). "Required + non-bypassable" is NOT achievable by agent-side
code — it is the ruleset change in `HUMAN_CHECKLIST.md` steps c (make
`forge/proof-gate` a required status check and remove the admin bypass
actor). The workflow diff `RATIFICATION_DIFFS/01` makes the check
**always post a verdict** (fail-closed) so "required" has something to
bind to even when `pr_check.py` crashes.

### (6) Refuse the merge if any protected input, proof, test, tool, or approval changed after verification

Already present and sound at gate level: `pr_check.py` re-checks clean
tracked files before and after, replays the evidence and demands a
byte-identical result (`REPRODUCTION_ERROR` otherwise), and checks
head/base SHAs against the GitHub event. The ruleset's
`dismiss_stale_reviews_on_push` + `require_last_push_approval` dismiss a
human review on any new push. Adding the signed digest `D` closes the
last gap: because `S` names exact `approved_inputs` hashes, **any**
change to a protected input after the signature changes the file hash,
`D` no longer matches, and the signature is refused. A swapped toolchain
file, a substituted artifact, or an edited approval record all change a
hash that `S` commits to. Replay/race defense: bind `S` (or the receipt
check) to the exact `head_sha` so a signature cannot be replayed onto a
different revision that happens to share file hashes (see
`ADVERSARIAL_TESTS.md` attack 9).

### 2.5 The fail-close vs. doc-PR tension (flagged for the owner)

Making `forge/proof-gate` required means UNSUPPORTED (exit 3) blocks
merge. Today UNSUPPORTED is the **expected** verdict for doc/proposal
PRs (README "it is not a `VERIFIED` result"). Two honest options for the
owner, stated in `RATIFICATION_DIFFS/00-DECISION.md`:

- **(A) Strict fail-close:** required check must be exit 0; every
  non-trivial change needs a covered obligation or a signed
  ratification. Doc PRs then need a lightweight signed allow or a
  separate docs path. Safest; most friction.
- **(B) Scoped fail-close:** the gate gains an explicit verdict
  "changed files are all outside every claim AND outside every protected
  path ⇒ ALLOWED (exit 0)", and UNSUPPORTED is reserved for "a protected
  path changed without a verified approval" ⇒ failure. Keeps doc PRs
  flowing while fail-closing protected paths. Needs a careful,
  separately-reviewed change to `gate/incremental.py` classification.

This proposal recommends (B) but delivers the enforcement-critical parts
(signature check, required+non-bypass) independently of the choice, and
marks the incremental.py classification change DRAFT/UNVERIFIED.
