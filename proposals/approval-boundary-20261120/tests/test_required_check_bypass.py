"""Attack 7 (+ the enabler for all others): disable / bypass the required check.

Read-only. Queries the live `protect-main` ruleset with `gh api` and checks:
  - whether `forge/proof-gate` is a REQUIRED status check (it is not), and
  - whether an admin bypass actor with bypass_mode `pull_request` exists.

If the gate is not required OR an admin bypass exists, the agent's token can
merge over a failed/absent gate and over the review rule. This is the central
LIVE HOLE: every gate verdict is advisory today.

Needs the `gh` CLI authenticated. If `gh` is unavailable the test prints
SKIPPED and exits 0 (it asserts nothing it cannot verify).
"""

import json

import _harness as H

RULESET = 'repos/mack-dot/forge/rulesets/26065125'
ADMIN_ROLE_ID = 5  # RepositoryRole 5 == admin


def main():
    H.banner('Attack 7: the gate is not a required, non-bypassable check')
    code, out, err = H.gh_json([RULESET])
    if code != 0:
        print('SKIPPED: gh api failed:', err.strip()[:200])
        return False
    rs = json.loads(out)

    rules = rs.get('rules', [])
    required = []
    for rule in rules:
        if rule.get('type') == 'required_status_checks':
            for chk in rule.get('parameters', {}).get('required_status_checks', []):
                required.append(chk.get('context'))
    gate_required = 'forge/proof-gate' in required
    print('required status checks:', required or '(none)')
    print('forge/proof-gate required:', gate_required)

    bypass = rs.get('bypass_actors', [])
    admin_bypass = any(a.get('actor_id') == ADMIN_ROLE_ID
                       and a.get('actor_type') == 'RepositoryRole'
                       and a.get('bypass_mode') == 'pull_request' for a in bypass)
    print('bypass_actors:', json.dumps(bypass))
    print('current_user_can_bypass:', rs.get('current_user_can_bypass'))

    hole = (not gate_required) or admin_bypass
    return H.verdict(
        hole,
        'gate_required=%s, admin_pull_request_bypass=%s. With either true, the '
        'owner-token agent merges over the gate and the review rule. Fix: '
        'HUMAN_CHECKLIST.md steps b and c.' % (gate_required, admin_bypass))


if __name__ == '__main__':
    import sys
    sys.exit(0 if main() else 1)
