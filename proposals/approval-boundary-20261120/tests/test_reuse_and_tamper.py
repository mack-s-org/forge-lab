"""Attacks 2 + 3: reuse an approval for a different spec; change the spec after
approval. These are REJECTED by the current gate logic already, because the
record binds exact SHA-256 hashes of base_inputs and approved_inputs.

This test RUNS against the live gate logic and confirms the existing hash
binding holds. It is the control that shows what Section 3 does NOT need to add:
the digest-over-exact-bytes property already exists; what is missing is the
signature (attack 1) and the enforcement (attack 7).
"""

import json
import tempfile
from pathlib import Path

import _harness as H


def build_root(tmp):
    root = Path(tmp)
    (root / 'gate' / 'approvals').mkdir(parents=True)
    (root / 'proposals').mkdir()
    text = 'Legit proposal.\n'
    (root / 'proposals' / 'p.md').write_text(text)
    base = {'spec/LedgerSpec.dfy': 'a' * 64, 'spec.lock': 'b' * 64}
    approved = {'spec/LedgerSpec.dfy': 'c' * 64, 'spec.lock': 'd' * 64}
    record = {
        'id': 'legit', 'decision': 'approved_as_written',
        'base_inputs': base, 'approved_inputs': approved,
        'proposal': 'proposals/p.md', 'proposal_sha256': H.sha256_hex(text),
        'proposal_revision': 'f' * 40, 'end_to_end': False,
    }
    (root / 'gate' / 'approvals' / 'legit.json').write_text(json.dumps(record))
    return root, base, approved


def main():
    H.banner('Attacks 2/3: reuse approval for another spec / change spec after approval')
    approval = H.load_gate_approval()
    any_hole = False

    with tempfile.TemporaryDirectory() as tmp:
        root, base, approved = build_root(tmp)

        # Attack 2: reuse this approval for a DIFFERENT proposed spec.
        other = {'spec/LedgerSpec.dfy': '9' * 64, 'spec.lock': '8' * 64}
        try:
            r = approval.authorize(root, base, other)
            reused = r is not None
        except approval.Rejected:
            reused = False
        print('reuse for a different spec -> authorized:', reused)
        any_hole |= H.verdict(reused, 'approved_inputs hashes do not match the '
                              'different spec, so the record does not authorize it.')

        # Attack 3: owner approved X, agent ships Y (changes the spec after approval).
        tampered_base = {'spec/LedgerSpec.dfy': 'a' * 64, 'spec.lock': 'b' * 64}
        tampered_new = {'spec/LedgerSpec.dfy': '7' * 64, 'spec.lock': 'd' * 64}
        try:
            r = approval.authorize(root, tampered_base, tampered_new)
            tampered_ok = r is not None
        except approval.Rejected:
            tampered_ok = False
        print('change spec after approval -> authorized:', tampered_ok)
        any_hole |= H.verdict(tampered_ok, 'any post-approval byte change alters '
                              'the file hash, so approved_inputs no longer matches.')

    return any_hole


if __name__ == '__main__':
    import sys
    # These attacks should FAIL (be rejected). Exit 0 means "no hole found".
    sys.exit(1 if main() else 0)
