"""Run every Section-3 adversarial test and print a summary table.

Python stdlib only. Each test is run in-process; children (gh) are reaped by
subprocess.run inside the harness. Exit code 0 always: this is a report, not a
pass/fail gate (the whole point is that attacks currently SUCCEED).
"""

import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

TESTS = [
    ('Attack 1/4 fabricate approval', 'test_fabricate_approval', True),
    ('Attack 2/3 reuse / tamper spec', 'test_reuse_and_tamper', False),
    ('Attack 7 required-check bypass', 'test_required_check_bypass', True),
    ('Attack 5/6/8 toolchain/artifact/race', 'test_toolchain_artifact_replay', False),
    ('Attack 9 replay approval', 'test_replay_binding', True),
    ('Corrected: signature required', 'test_signature_required', None),
]


def main():
    rows = []
    for label, mod_name, expect_hole in TESTS:
        mod = importlib.import_module(mod_name)
        try:
            out = mod.main()
        except Exception as exc:  # noqa: BLE001 - report, do not abort the suite
            rows.append((label, 'ERROR: ' + str(exc)[:60]))
            continue
        if expect_hole is None:
            rows.append((label, 'NOT RUN (pending ratification)'))
        elif isinstance(out, bool):
            hole = out
            rows.append((label, 'LIVE HOLE' if hole else 'rejected by current logic'))
        else:
            rows.append((label, 'exit ' + str(out)))

    print('\n' + '#' * 70)
    print('SUMMARY (current system, ' + str(Path(__file__).resolve().parents[0]) + ')')
    print('#' * 70)
    for label, status in rows:
        print('  %-40s %s' % (label, status))
    return 0


if __name__ == '__main__':
    sys.exit(main())
