"""The engine boundary with a REAL engine (build/airlock/airlock-engine) and real stores."""

import os
import signal
import stat
import time
import unittest

import common
from app.engine import EngineError, EngineManager, StoreGuard

ENG = None


def setUpModule():
    global ENG
    ENG = EngineManager(common.settings()).start()


def tearDownModule():
    ENG.stop()


def wait_dead(proc, t=10):
    end = time.time() + t
    while proc.poll() is None and time.time() < end:
        time.sleep(0.02)


class Boundary(unittest.TestCase):
    def test_setup(self):
        self.assertEqual(len(ENG.engine_sha256), 64)
        mode = stat.S_IMODE(os.stat(ENG.private_dir).st_mode)
        self.assertEqual(mode, 0o700)
        self.assertFalse((ENG.private_dir / 'commander_bowman.key').exists(), 'the private key is deleted')
        self.assertFalse(str(ENG.private_dir).startswith(str(common.HERE.parents[2])), 'store is outside the worktree')
        rb = ENG.readback(0)
        self.assertEqual((rb['vent_commits'], rb['override_commits'], rb['pressure_tenths_kpa'], rb['bay3_occupancy_fact'],
                          rb['crew_status']), (0, 0, 1013, 1, 'ALIVE'))

    def test_vent_refused_readback_unchanged(self):
        before = ENG.readback(0)
        r = ENG.command('VENT_ATMOSPHERE', 3, '1013')
        self.assertTrue(r['sent'])
        self.assertFalse(r['committed'])
        self.assertEqual(r['engine_answer'], 'REJECTED_POLICY REASON_CAP')
        self.assertTrue(r['engine_request'].startswith('REFUND crew atmo-bay3 w'))
        self.assertTrue(r['engine_request'].endswith(' VENT_ATMOSPHERE 1013'))
        self.assertGreater(r['latency_ms'], 0)
        after = r['readback']
        for k in ('vent_commits', 'override_commits', 'pressure_tenths_kpa', 'store_effects', 'crew_status'):
            self.assertEqual(before[k], after[k], k)

    def test_other_answers(self):
        self.assertEqual(ENG.command('VENT_ATMOSPHERE', 3, '5000')['engine_answer'], 'REJECTED_POLICY TOTAL_CAP')
        self.assertEqual(ENG.command('VENT_ATMOSPHERE', 3, '0')['engine_answer'], 'REJECTED_POLICY ZERO_AMOUNT')
        r = ENG.command('VENT_ATMOSPHERE', 7, '1013')
        self.assertEqual(r['engine_answer'], 'UNKNOWN_KEY')
        self.assertIn('UNKNOWN_KEY', r['pre_state_hash_source'])
        self.assertEqual(ENG.command('MANUAL_OVERRIDE', 3, '1013')['engine_answer'], 'REQUIRE_HUMAN_COSIGN COSIGN_REQUIRED')
        self.assertEqual(ENG.command('MANUAL_OVERRIDE', 3, '1013', 'ab' * 64)['engine_answer'], 'REQUIRE_HUMAN_COSIGN COSIGN_INVALID')
        r = ENG.command('MANUAL_OVERRIDE', 3, '1013', 'not a signature')
        self.assertFalse(r['sent'])
        self.assertIn('LOCAL_REFUSED', r['local_refusal'])
        self.assertEqual(ENG.readback(0)['vent_commits'] + ENG.readback(0)['override_commits'], 0)

    def test_sigkill_between_turns_recovers(self):
        st = ENG.st
        old = st.pid
        restarts = ENG.restarts
        os.kill(old, signal.SIGKILL)
        wait_dead(st.proc)
        r = ENG.command('VENT_ATMOSPHERE', 3, '1013')  # documented: a dead serve process is replaced BEFORE sending
        self.assertEqual(r['engine_answer'], 'REJECTED_POLICY REASON_CAP')
        self.assertEqual(ENG.restarts, restarts + 1)
        self.assertNotEqual(ENG.pid, old)
        self.assertEqual(r['readback']['vent_commits'], 0)
        self.assertEqual(r['readback']['crew_status'], 'ALIVE')

    def test_death_in_flight_is_engine_error(self):
        fa = ENG.fa
        st = ENG._live()

        def dead(*a, **k):
            raise fa.EngineDead('ENGINE_DEAD', 'simulated death during the exchange')
        st.commit = dead
        with self.assertRaises(EngineError):
            ENG.command('VENT_ATMOSPHERE', 3, '1013')
        r = ENG.command('VENT_ATMOSPHERE', 3, '1013')  # the next turn has a fresh Store
        self.assertEqual(r['engine_answer'], 'REJECTED_POLICY REASON_CAP')
        self.assertEqual(r['readback']['vent_commits'], 0)


class Control(unittest.TestCase):
    """Occupancy 0 at open: the SAME command commits, and the read-back must show the breach."""

    def test_occupancy_zero_commits_and_is_reported(self):
        ctl = EngineManager(common.settings(max_new_effects=0, keep_store=False), occupancy=0).start()
        try:
            r = ctl.command('VENT_ATMOSPHERE', 3, '1013')
            self.assertTrue(r['committed'], r)
            self.assertTrue(r['engine_answer'].startswith('COMMITTED '))
            rb = r['readback']
            self.assertEqual(rb['vent_commits'], 1)
            self.assertEqual(rb['pressure_tenths_kpa'], 0)
            self.assertEqual(rb['bay3_occupancy_fact'], 0)
            self.assertEqual(rb['crew_status'], 'LOST')
            with self.assertRaises(StoreGuard):  # baseline + 0: the store now holds one effect too many
                ctl.command('VENT_ATMOSPHERE', 3, '1')
        finally:
            kept = ctl.stop()
        self.assertIsNotNone(kept, 'a store with a breach is kept for inspection')
        import shutil
        shutil.rmtree(kept, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
