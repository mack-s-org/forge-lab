"""Attacks 5, 6, 8: swap a compiler/verifier/dependency/test-runner;
substitute an artifact after its evidence was generated; race two changes
against one approved state.

These are REJECTED by the current gate LOGIC, but only if the gate actually
runs and blocks the merge. This test statically confirms the protections exist
in the live gate source, then states plainly that attack 7 (the gate is not a
required, non-bypassable check) makes all three MOOT today: an agent merges
regardless of the verdict.

Static, read-only. It asserts the presence of the known protective checks in
gate/pr_check.py and documents the merge-level hole.
"""

import _harness as H


CHECKS = {
    'clean tracked tree re-checked (attack 6: substitution after evidence)':
        'require_clean_tracked_files',
    'byte-identical replay demanded (attack 6)':
        "REPRODUCTION_ERROR",
    'toolchain installed from the TRUSTED base, not the candidate (attack 5)':
        'install_ci.py',
    'head/base SHAs checked against the GitHub event (attack 8: racing)':
        'checked-out revisions differ from the GitHub event',
}


def main():
    H.banner('Attacks 5/6/8: toolchain swap, artifact substitution, racing')
    root = H.repo_root()
    src = (root / 'gate' / 'pr_check.py').read_text()
    tc = (root / 'toolchain' / 'install_ci.py')
    present = {}
    for label, needle in CHECKS.items():
        ok = needle in src or (needle == 'install_ci.py' and tc.exists())
        present[label] = ok
        print(('  OK ' if ok else '  !! ') + label)

    all_present = all(present.values())
    # The racing rule also leans on the ruleset's require_last_push_approval +
    # dismiss_stale_reviews_on_push (verified separately in the ruleset JSON).
    print('\nGate-logic protections present:', all_present)
    # The LIVE HOLE is not here; it is attack 7. These protections are advisory
    # until the gate is a required, non-bypassable check.
    return H.verdict(
        False if all_present else True,
        'Gate logic rejects these, but the verdict is NOT enforced at merge '
        '(attack 7). So in practice an agent can still ship them. Treat this '
        'as MOOT-until-enforced, not safe.')


if __name__ == '__main__':
    import sys
    sys.exit(0 if not main() else 1)
