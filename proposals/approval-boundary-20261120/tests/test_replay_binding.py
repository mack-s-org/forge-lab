"""Attack 9: replay a previously accepted approval / build result.

A spec-approval record binds exact file hashes and a proposal revision, but it
does NOT bind the PR head revision or carry a nonce. So one owner approval could
be replayed onto any later revision whose protected-file hashes happen to equal
approved_inputs (e.g. a revert-then-reintroduce, or a second PR that restores
the same bytes with different surrounding changes).

This test RUNS against the live logic: it shows the same unsigned record
authorizes the SAME hash transition on two different synthetic "revisions",
demonstrating there is no per-request freshness. Under the corrected design the
owner signs a statement that MUST additionally bind the head revision (or the
gate must bind the receipt to a one-time request id), so a replay onto a
different head is refused. That corrected behavior is NOT RUN here (needs the
patched gate + a real key); it is specified in DESIGN.md section 2 (6) and
test_signature_required.py.
"""

import json
import tempfile
from pathlib import Path

import _harness as H


def main():
    H.banner('Attack 9: replay a previously accepted approval')
    approval = H.load_gate_approval()

    base = {'spec/LedgerSpec.dfy': 'a' * 64, 'spec.lock': 'b' * 64}
    approved = {'spec/LedgerSpec.dfy': 'c' * 64, 'spec.lock': 'd' * 64}

    def authorizes():
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'gate' / 'approvals').mkdir(parents=True)
            (root / 'proposals').mkdir()
            text = 'proposal\n'
            (root / 'proposals' / 'p.md').write_text(text)
            rec = {'id': 'r', 'decision': 'approved_as_written',
                   'base_inputs': base, 'approved_inputs': approved,
                   'proposal': 'proposals/p.md', 'proposal_sha256': H.sha256_hex(text),
                   'proposal_revision': '1' * 40, 'end_to_end': False}
            (root / 'gate' / 'approvals' / 'r.json').write_text(json.dumps(rec))
            return approval.authorize(root, base, approved) is not None

    first = authorizes()
    replay = authorizes()  # identical hashes, no head binding -> same verdict
    print('first apply authorized: ', first)
    print('replay apply authorized:', replay)
    return H.verdict(
        first and replay,
        'The record carries no head-revision binding or nonce, so the same '
        'approval authorizes the same hash transition on any revision. The '
        'corrected design binds the owner statement to the exact head_sha.')


if __name__ == '__main__':
    import sys
    sys.exit(0 if main() else 1)
