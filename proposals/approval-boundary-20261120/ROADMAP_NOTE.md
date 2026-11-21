<!-- One line for the orchestrator's ROADMAP section. PROPOSAL only. -->

Section 3 (unforgeable approval): PROPOSAL delivered under
`proposals/approval-boundary-20261120/` — nothing applied, nothing merged, no PR.
Verified: `protect-main` (id 26065125) has NO required status check and an admin
`pull_request` bypass (agent token can bypass merge); `forge/proof-gate` runs on
ubuntu-22.04 and is shown FAILED (not green) on UNSUPPORTED/REJECTED but does not
BLOCK. Live holes: fabricate approval (no signature in `gate/approval.py`),
bypass required check (not required + admin bypass), replay approval (no
head/nonce binding). Unapplied diffs 01 (workflow fail-close, apply-check exit 0),
02 (SSHSIG in approval.py, DRAFT/UNVERIFIED), 03 (README, apply last); human-only
steps in `HUMAN_CHECKLIST.md`. See entry U932 (append pending).
