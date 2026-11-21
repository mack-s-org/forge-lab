# Human-only checklist (owner)

These steps establish the cage. The agent must NEVER do (a), (b), or (c): doing
so would be the agent certifying its own cage — registering its own key,
widening its own token, or declaring its own check binding. Each step has a
verification you run and read back yourself. Commands use the owner's identity
and a hardware token; the agent cannot complete them (no key handle, no touch).

> ## ⚠️ DEADLOCK WARNING — READ BEFORE DOING ANYTHING
> Do them in THIS order. Step (c) LOCKS the door and MUST be last, AFTER the
> diffs are merged and the new gate is proven to pass a valid signed PR.
>
> If you make `forge/proof-gate` a required check AND remove the admin bypass
> (step c) while the gate still returns UNSUPPORTED/REJECTED (exit 3) — which it
> does today on any PR that touches `gate/` or `.github/`, i.e. the ratification
> diffs THEMSELVES — GitHub will block even YOU from merging the fix. You would
> brick the repo: no path left to merge the diff that makes the gate passable.
>
> **Correct order:**
> 1. (a) register the hardware key + `allowed_signers`.
> 2. (b) scope down the AGENT's token (this does not touch your own admin identity).
> 3. (d) **While you still hold admin bypass**, owner-merge diff 01 (workflow
>    fail-closed), then — after review — diff 02 (SSHSIG approval).
> 4. **Prove the new gate works**: open one test PR with a valid hardware-signed
>    approval and confirm `forge/proof-gate` goes GREEN; open one with no/invalid
>    signature and confirm it goes RED. Also confirm an ordinary implementation
>    PR that should pass actually returns a PASS (not UNSUPPORTED) — if it returns
>    UNSUPPORTED, you still have a deadlock; resolve the "scoped ALLOWED" verdict
>    (00-DECISION.md option B) BEFORE step (c).
> 5. (c) ONLY NOW make `forge/proof-gate` required and set `bypass_actors: []` —
>    locking the door behind you.
> 6. Apply diff 03 (README) last.
>
> Steps (a) and (b) are safe to do first and lock nothing. The old ordering in
> this file (c before d) was wrong and would deadlock; it is corrected here.

## (a) Register the hardware-backed SSH key — AGENT MUST NOT DO THIS

1. Create an `ed25519-sk` key in the Secure Enclave / on a hardware token, with
   touch and PIN required:
   ```
   ssh-keygen -t ed25519-sk -O resident -O verify-required -C forge-owner \
     -f ~/.ssh/forge_owner_sk
   ```
2. Add the PUBLIC key to the repo whitelist file `governance/allowed_signers`
   (create it if absent), in the allowed-signers format:
   ```
   forge-owner sk-ssh-ed25519@openssh.com AAAA...   # the .pub contents, one line
   ```
   Commit it via a normal owner merge (it is outside the ratifiable prefixes, so
   only your merge puts it on main).
3. **Self-test** that signing then verifying round-trips with the namespace the
   gate uses:
   ```
   printf 'selftest' > /tmp/s.txt
   ssh-keygen -Y sign -f ~/.ssh/forge_owner_sk -n forge-approval-v1 /tmp/s.txt   # touch+PIN
   ssh-keygen -Y verify -f governance/allowed_signers -I forge-owner \
     -n forge-approval-v1 -s /tmp/s.txt.sig < /tmp/s.txt
   ```
   Verify: the last command prints `Good "forge-approval-v1" signature...` and
   exits 0. Confirm the key really needs touch: a signing attempt with the token
   unplugged / no touch must FAIL.

## (b) Scope down the agent's GitHub token — AGENT MUST NOT DO THIS

Replace the agent's broad token with a fine-grained personal access token whose
repository permissions are:

- **Contents: Read and write** (push branches),
- **Pull requests: Read and write** (open PRs),
- **Metadata: Read** (required),
- **Administration: No access** (cannot edit rulesets),
- no permission that grants merge to a protected branch, and the token's user
  must NOT be an org/repo admin for `mack-dot/forge` (so it is not a bypass
  actor). Merge to `main` is the owner's act.

Verify:
```
gh auth status                       # confirm the active token is the scoped one
gh api repos/mack-dot/forge/rulesets/26065125 --jq '.current_user_can_bypass'
```
Verify the second command returns `"none"` for the agent's token (not
`"pull_requests_only"`). Also attempt a merge with the agent token on a scratch
PR and confirm it is refused.

## (c) Make the gate required and remove the admin bypass — AGENT MUST NOT DO THIS — DO THIS LAST (after (d) and the green/red test)

1. Add `forge/proof-gate` (and, for defense in depth, the `fail_closed` job from
   diff 01) as REQUIRED status checks, and remove the admin bypass actor, in the
   `protect-main` ruleset. Read the current ruleset first:
   ```
   gh api repos/mack-dot/forge/rulesets/26065125 > ruleset.json
   ```
   Edit `ruleset.json`: (i) append to `rules` a
   `{"type":"required_status_checks","parameters":{"required_status_checks":
   [{"context":"forge/proof-gate"}],"strict_required_status_checks_policy":true}}`
   rule; (ii) set `"bypass_actors": []`. Then:
   ```
   gh api -X PUT repos/mack-dot/forge/rulesets/26065125 --input ruleset.json
   ```
2. **Verify, read back:**
   ```
   gh api repos/mack-dot/forge/rulesets/26065125 \
     --jq '{checks: [.rules[]|select(.type=="required_status_checks")
            |.parameters.required_status_checks[].context], bypass: .bypass_actors}'
   ```
   Confirm `checks` contains `forge/proof-gate` and `bypass` is `[]`. Then run
   `python3 -I proposals/approval-boundary-20261120/tests/test_required_check_bypass.py`
   and confirm it now reports "rejected by current logic" (no live hole).

## (d) Apply the ratification diffs — DO THIS BEFORE (c), while you still hold admin bypass

1. Owner-merge `RATIFICATION_DIFFS/01-proof-gate-fail-closed.diff` (workflow).
2. Owner-merge `RATIFICATION_DIFFS/02-gate-approval-sshsig.diff` only after a
   fresh-context review and the fixtures in `tests/test_signature_required.py`
   pass (it is DRAFT/UNVERIFIED). Re-approve or grandfather the existing
   `gate/approvals/*.json` and `governance/gate-ratifications/*.json` under the
   signed scheme.
3. Apply `RATIFICATION_DIFFS/03-readme-governance.diff` LAST, once (a)-(c) and
   step 1-2 are done, so the README's "now enforced" statement is true.

## What the agent may do (for contrast)

Propose spec/impl changes, push branches, open PRs, and produce signed-statement
drafts for you to sign. It may never sign, merge to `main`, edit the ruleset,
edit `governance/allowed_signers`, or widen its own token.
