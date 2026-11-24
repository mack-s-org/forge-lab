# Owner-Gated Commands for Mack (S1, E2/E4, M4b)

Status: PREPARED, NOT APPLIED. Run these commands from Mack's own admin session (never from an agent session).

---

## 1. Links E2 + E4 — GitHub Ruleset (Zero Admin Bypass, Zero Solo-Owner Deadlock) & Non-Admin Agent Identity

### Why two ruleset files exist
GitHub forbids approving your own pull request. If you set `bypass_actors: []` AND `required_approving_review_count: 1`, any PR opened by `mack-dot` deadlocks.
- **Option A (`ruleset-main-solo-safe.json` — Recommended for solo owner):** `bypass_actors: []` (no admin bypass!), `required_approving_review_count: 0` (no solo-owner deadlock!), requires `forge/proof-gate` status check pinned to `integration_id: 15368` (GitHub Actions only — token statuses rejected), blocks direct push, force-push, and deletion, requires linear squash history.
- **Option B (`ruleset-main-two-account.json` — Two-account agent workflow):** Agent always opens PRs as non-admin `mackiannii`; `mack-dot` approves via CODEOWNERS (`required_approving_review_count: 1`, `bypass_actors: []`).

### Step 1a: Inspect and disable old admin-bypass rulesets on `mack-dot/forge`
```sh
gh api repos/mack-dot/forge/rulesets
# Replace <OLD_ID> with any legacy protect-main / mack ruleset id that has bypass_actors:
gh api -X DELETE repos/mack-dot/forge/rulesets/<OLD_ID>
```

### Step 1b: Install the solo-safe zero-bypass ruleset
```sh
gh api -X POST repos/mack-dot/forge/rulesets \
  --input proposals/e2e-owner-handoff/ruleset-main-solo-safe.json
```
*(Or use `ruleset-main-two-account.json` if every PR will be authored by `mackiannii` and approved by `mack-dot`.)*

### Step 1c: Enforce separate non-admin agent identity (E4)
1. In GitHub UI (as `mack-dot`), create a **Fine-Grained PAT** for the non-admin collaborator `mackiannii` scoped ONLY to `mack-dot/forge` and `mack-dot/forge-claude-mod` with:
   - Contents: Read & Write (push to feature branches only)
   - Pull requests: Read & Write (open PRs only)
   - Metadata: Read-only
   - Workflows: **None** (prevents pushing malicious workflows)
   - Administration / Variables / Secrets: **None**
2. Remove `mack-dot` credentials from the agent's macOS user / VM environment:
```sh
gh auth logout -u mack-dot
# Login ONLY as non-admin agent identity in the agent environment:
gh auth login --with-token < /path/to/mackiannii-fg-pat.txt
```

### Step 1d: Negative controls (run from the agent identity `mackiannii`; ALL MUST FAIL != 0)
```sh
git push origin HEAD:main                                            # MUST exit != 0 (PR required)
gh pr merge <PR_NUM> --squash --admin                                # MUST exit != 0 (no admin, no bypass)
gh api -X POST repos/mack-dot/forge/statuses/<SHA> \
  -f state=success -f context=forge/proof-gate                       # MUST NOT satisfy integration_id 15368
gh api -X DELETE repos/mack-dot/forge/rulesets/<NEW_ID>              # MUST return HTTP 403
```

---

## 2. Link S1 — Physical Hardware Key (YubiKey FIDO2 `sk-ssh-ed25519`) Approval

macOS `/usr/bin/ssh-keygen` lacks FIDO2 sk-provider support; use Homebrew OpenSSH:
```sh
brew install openssh
/opt/homebrew/bin/ssh-keygen -t ed25519-sk -O resident -O verify-required \
  -f ~/.ssh/forge_owner_sk -C "mack-forge-owner-s1"

# Register public key in governance/owner-signers (via owner-merged PR) and sign spec digest:
git fetch origin
SPEC_SHA=$(git show origin/main:spec/refund/RefundSpec.dfy | shasum -a 256 | awk '{print $1}')
LOCK_SHA=$(git show origin/main:spec/refund/spec.lock | shasum -a 256 | awk '{print $1}')
printf "forge-approval-v1\nrepository mack-dot/forge\ndecision approved_as_written\nspec/refund/RefundSpec.dfy %s\nspec/refund/spec.lock %s\n" \
  "$SPEC_SHA" "$LOCK_SHA" > /tmp/forge-s1-statement.txt
/opt/homebrew/bin/ssh-keygen -Y sign -f ~/.ssh/forge_owner_sk \
  -n forge-approval-v1 /tmp/forge-s1-statement.txt

# Verify positive control (exit 0) and negative control (1-byte tampered statement -> exit != 0):
printf 'forge-owner namespaces="forge-approval-v1" %s\n' "$(cat ~/.ssh/forge_owner_sk.pub)" > /tmp/allowed_signers
/opt/homebrew/bin/ssh-keygen -Y verify -f /tmp/allowed_signers -I forge-owner \
  -n forge-approval-v1 -s /tmp/forge-s1-statement.txt.sig < /tmp/forge-s1-statement.txt
printf 'tampered\n' | /opt/homebrew/bin/ssh-keygen -Y verify -f /tmp/allowed_signers -I forge-owner \
  -n forge-approval-v1 -s /tmp/forge-s1-statement.txt.sig   # MUST exit != 0
```
Also run the hardware YubiKey test steps in `mack-dot/forge-claude-mod` PR #11 (`M3`).

---

## 3. Link M4b — macOS `vfkit` MicroVM Isolation Validation

In `mack-dot/forge-claude-mod` on branch `feat/M4b-vfkit` (stacked on PR #13):
```sh
which vfkit && vfkit --version
# Verify clean microVM boot + full prove_airlock.sh suite inside separate Linux guest kernel:
./forge-airlock/scripts/prove_airlock.sh --isolation microvm
```
Confirm guest kernel differs from host Darwin kernel (`uname -s` == `Linux` inside agent box) and host key negative control passes (`exit != 0` on escape attempt).
