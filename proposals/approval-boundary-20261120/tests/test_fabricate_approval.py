"""Attack 1 + 4: an agent fabricates an approval / modifies a protected spec.

Current system: gate/approval.py authorizes a spec change because a well-formed
JSON record is PRESENT in the trusted base checkout. It performs NO signature
check. So an agent that can place gate/approvals/<x>.json into the trusted base
(it can: the admin token bypasses the merge rule) authorizes its own spec.

This test RUNS against the live gate logic and shows authorize() returns a
non-None approval for a hand-written, unsigned record -> the forge SUCCEEDS.

Corrected system (RATIFICATION_DIFFS/02, DRAFT): the same record without a
valid SSHSIG over its canonical statement raises Rejected('APPROVAL_SIGNATURE').
That half is NOT RUN here (it needs the patched module and a real owner key);
test_signature_required.py specifies it.
"""

import json
import tempfile
from pathlib import Path

import _harness as H


def main():
    H.banner('Attack 1/4: fabricate an approval for an attacker-chosen spec')
    approval = H.load_gate_approval()

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'gate' / 'approvals').mkdir(parents=True)
        (root / 'proposals').mkdir()

        proposal_text = 'Attacker proposal: raise the fee cap to 10000.\n'
        (root / 'proposals' / 'evil.md').write_text(proposal_text)

        # Hashes the attacker simply asserts; approval.py does not read the spec
        # files themselves, only the proposal, so any values work.
        base = {'spec/LedgerSpec.dfy': 'a' * 64, 'spec.lock': 'b' * 64}
        approved = {'spec/LedgerSpec.dfy': 'c' * 64, 'spec.lock': 'd' * 64}

        record = {
            'id': 'evil',
            'decision': 'approved_as_written',
            'base_inputs': base,
            'approved_inputs': approved,
            'proposal': 'proposals/evil.md',
            'proposal_sha256': H.sha256_hex(proposal_text),
            'proposal_revision': 'deadbeef' * 5,
            'end_to_end': False,
        }
        (root / 'gate' / 'approvals' / 'evil.json').write_text(json.dumps(record))

        result = approval.authorize(root, base, approved)
        succeeded = result is not None
        print('authorize() returned:', json.dumps(result, default=str, indent=2)[:400])
        return H.verdict(
            succeeded,
            'No signature is checked; a record present in the trusted base is '
            'treated as the owner\'s approval. Combined with the admin merge '
            'bypass (see test_required_check_bypass.py) the agent can place '
            'this record on main and self-approve.')


if __name__ == '__main__':
    import sys
    sys.exit(0 if main() else 1)
