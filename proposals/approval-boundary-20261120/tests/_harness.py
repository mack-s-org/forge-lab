"""Shared helpers for the Section-3 adversarial tests (Python stdlib only).

These tests load the LIVE gate modules (gate/approval.py, gate/common.py) and
exercise approval authorization logic directly. Read-only: they build throwaway
trusted-base directories under a temp dir and never touch the real repo.
"""

import hashlib
import os
import subprocess
import sys
from pathlib import Path


def repo_root():
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / 'gate' / 'approval.py').is_file() and (parent / '.git').exists():
            return parent
    raise SystemExit('could not locate the forge repo root from ' + str(here))


def load_gate_approval():
    """Import the live gate/approval.py with gate/ on sys.path."""
    root = repo_root()
    gate_dir = str(root / 'gate')
    if gate_dir not in sys.path:
        sys.path.insert(0, gate_dir)
    import approval  # noqa: E402  (deliberate late import)
    return approval


def sha256_hex(data):
    if isinstance(data, str):
        data = data.encode('utf-8')
    return hashlib.sha256(data).hexdigest()


def gh_json(args):
    """Run a read-only `gh api` call; return (exit_code, stdout_text)."""
    child = subprocess.run(['gh', 'api'] + args, capture_output=True, text=True)
    return child.returncode, child.stdout, child.stderr


def banner(name):
    print('\n' + '=' * 70)
    print(name)
    print('=' * 70)


def verdict(succeeds_today, note):
    tag = 'LIVE HOLE (attack SUCCEEDS today)' if succeeds_today else 'rejected by current logic'
    print('RESULT: ' + tag)
    print('NOTE:   ' + note)
    return succeeds_today
