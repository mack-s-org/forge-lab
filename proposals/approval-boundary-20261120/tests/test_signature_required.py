"""Corrected-system test (NOT RUN — pending ratification of RATIFICATION_DIFFS/02
and a real owner key). Runnable once the patched gate/approval.py is on main and
a hardware-backed key is on governance/allowed_signers.

It specifies the pass/fail behavior the corrected system MUST show:

 A. A record whose hashes match the change but with NO signature file
    -> authorize() raises Rejected('APPROVAL_SIGNATURE').
 B. A record with a signature made by a key NOT on allowed_signers
    -> Rejected('APPROVAL_SIGNATURE').
 C. A record with a valid owner signature over its canonical statement
    -> authorize() returns an approval whose 'signature.signer_id' is the owner.
 D. A valid signature whose statement names DIFFERENT approved_inputs than the
    actual change -> Rejected (the gate rebuilds the statement from the real
    hashes; the signed bytes no longer match).

This module is import-safe but its main() is guarded: it refuses to run until it
detects the patched module (the _require_signature symbol) and a signer key, so
it never reports a false pass against the current, unpatched system.
"""

import _harness as H


def corrected_system_available():
    approval = H.load_gate_approval()
    root = H.repo_root()
    has_patch = hasattr(approval, '_require_signature')
    has_signers = (root / 'governance' / 'allowed_signers').is_file()
    return has_patch and has_signers, has_patch, has_signers


def main():
    H.banner('Corrected system: a missing/invalid signature is a hard refusal')
    ready, has_patch, has_signers = corrected_system_available()
    if not ready:
        print('NOT RUN / pending ratification.')
        print('  patched approval._require_signature present:', has_patch)
        print('  governance/allowed_signers present:         ', has_signers)
        print('Apply RATIFICATION_DIFFS/02 and complete HUMAN_CHECKLIST.md step a,')
        print('then this test runs cases A-D above.')
        return 0

    # --- Cases A-D run only once the corrected system exists. ---
    # Intentionally left as a specification; wire fixtures (statement bytes, a
    # test signer added to a throwaway allowed_signers, ssh-keygen -Y sign) when
    # the owner is ready to self-test. Do NOT fabricate a pass before then.
    print('Corrected system detected. Implement fixtures A-D before relying on this.')
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main())
