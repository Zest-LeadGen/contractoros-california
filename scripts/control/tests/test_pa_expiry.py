#!/usr/bin/env python3
"""Adversarial tests for check_pa_expiry.py (COSST 2026-08-24 remediation).

Copies the checker into a synthetic tree and exercises the sweep matrix:
unexpired live records pass; live records past expiry fail without a
closure record and pass with one; revoked records are exempt; closure
hygiene (filename, dangling target, in-force target, missing evidence,
duplicate target, unparseable JSON) fails closed; PA_TODAY comparison
mirrors the wall (today > expiry, boundary day still live). Deterministic;
network-free; scratch dirs only.
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CHECKER = Path(__file__).resolve().parents[1] / "check_pa_expiry.py"

TODAY = "2026-08-24"


class PaExpiryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "scripts/control").mkdir(parents=True)
        (self.tmp / "docs/project-control/authorizations").mkdir(parents=True)
        (self.tmp / "docs/project-control/authorization-closures").mkdir(parents=True)
        shutil.copy(CHECKER, self.tmp / "scripts/control/check_pa_expiry.py")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write_pa(self, pa_id, expiry, revoked=False, filename=None):
        record = {
            "authorization_id": pa_id,
            "issue": 1,
            "expiry": expiry,
            "supersession": {"supersedes": [], "revoked": revoked,
                             "revocation_evidence": "revoked in-file" if revoked else None},
        }
        name = filename or f"{pa_id}.json"
        (self.tmp / "docs/project-control/authorizations" / name).write_text(json.dumps(record))

    def write_closure(self, closure_id, target, filename=None, **overrides):
        record = {
            "closure_id": closure_id,
            "closes_authorization_id": target,
            "closure_kind": "expired_no_reissue",
            "evidence_id": "issue-1-comment-1",
            "supersession": {"supersedes": [target], "revoked": True,
                             "revocation_evidence": f"{target} retired by {closure_id}"},
        }
        record.update(overrides)
        name = filename or f"{closure_id}.json"
        (self.tmp / "docs/project-control/authorization-closures" / name).write_text(json.dumps(record))

    def run_checker(self, today=TODAY):
        env = {"PATH": "/usr/bin:/bin", "PA_TODAY": today}
        return subprocess.run(
            [sys.executable, "scripts/control/check_pa_expiry.py"],
            cwd=self.tmp, text=True, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def test_unexpired_live_record_passes(self):
        self.write_pa("PA-0001", "2026-12-31")
        r = self.run_checker()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn('"PASS"', r.stdout)

    def test_expiry_boundary_day_is_still_live(self):
        # Mirrors the wall: expired only when today > expiry.
        self.write_pa("PA-0001", TODAY)
        r = self.run_checker()
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_live_past_expiry_without_closure_fails(self):
        self.write_pa("PA-0001", "2026-08-16")
        r = self.run_checker()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("EXPIRED_LIVE_AUTHORIZATION: PA-0001", r.stdout)

    def test_day_after_expiry_fails(self):
        self.write_pa("PA-0001", TODAY)
        r = self.run_checker(today="2026-08-25")
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_revoked_past_expiry_is_exempt(self):
        self.write_pa("PA-0001", "2026-08-16", revoked=True)
        r = self.run_checker()
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_live_past_expiry_with_closure_passes(self):
        self.write_pa("PA-0001", "2026-08-16")
        self.write_closure("PAC-0001", "PA-0001")
        r = self.run_checker()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn('"PA-0001"', r.stdout)

    def test_closure_for_revoked_record_is_allowed(self):
        self.write_pa("PA-0001", "2026-08-16", revoked=True)
        self.write_closure("PAC-0001", "PA-0001")
        r = self.run_checker()
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_closure_of_in_force_record_fails(self):
        self.write_pa("PA-0001", "2026-12-31")
        self.write_closure("PAC-0001", "PA-0001")
        r = self.run_checker()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("CLOSURE_OF_IN_FORCE_AUTHORIZATION", r.stdout)

    def test_closure_dangling_target_fails(self):
        self.write_pa("PA-0001", "2026-12-31")
        self.write_closure("PAC-0009", "PA-0099")
        r = self.run_checker()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("CLOSURE_DANGLING_TARGET", r.stdout)

    def test_closure_filename_mismatch_fails_and_does_not_retire(self):
        self.write_pa("PA-0001", "2026-08-16")
        self.write_closure("PAC-0001", "PA-0001", filename="PAC-9999.json")
        r = self.run_checker()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("CLOSURE_FILENAME_MISMATCH", r.stdout)
        self.assertIn("EXPIRED_LIVE_AUTHORIZATION: PA-0001", r.stdout)

    def test_closure_supersedes_mismatch_fails(self):
        self.write_pa("PA-0001", "2026-08-16")
        self.write_closure("PAC-0001", "PA-0001",
                           supersession={"supersedes": ["PA-0002"], "revoked": True,
                                         "revocation_evidence": "wrong target"})
        r = self.run_checker()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("CLOSURE_SUPERSEDES_MISMATCH", r.stdout)

    def test_closure_not_revoking_fails(self):
        self.write_pa("PA-0001", "2026-08-16")
        self.write_closure("PAC-0001", "PA-0001",
                           supersession={"supersedes": ["PA-0001"], "revoked": False,
                                         "revocation_evidence": "x"})
        r = self.run_checker()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("CLOSURE_NOT_REVOKING", r.stdout)

    def test_closure_missing_evidence_id_fails(self):
        self.write_pa("PA-0001", "2026-08-16")
        self.write_closure("PAC-0001", "PA-0001", evidence_id="")
        r = self.run_checker()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("CLOSURE_EVIDENCE_ID_MISSING", r.stdout)

    def test_duplicate_closure_target_fails(self):
        self.write_pa("PA-0001", "2026-08-16")
        self.write_closure("PAC-0001", "PA-0001")
        self.write_closure("PAC-0002", "PA-0001")
        r = self.run_checker()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("CLOSURE_DUPLICATE_TARGET", r.stdout)

    def test_unparseable_authorization_fails(self):
        (self.tmp / "docs/project-control/authorizations/PA-0001.json").write_text("{not json")
        r = self.run_checker()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("UNPARSEABLE_AUTHORIZATION", r.stdout)

    def test_unparseable_closure_fails(self):
        self.write_pa("PA-0001", "2026-12-31")
        (self.tmp / "docs/project-control/authorization-closures/PAC-0001.json").write_text("{not json")
        r = self.run_checker()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("UNPARSEABLE_CLOSURE", r.stdout)

    def test_authorization_filename_mismatch_fails(self):
        self.write_pa("PA-0001", "2026-12-31", filename="PA-0002.json")
        r = self.run_checker()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("AUTHORIZATION_FILENAME_MISMATCH", r.stdout)

    def test_invalid_expiry_fails(self):
        self.write_pa("PA-0001", "not-a-date")
        r = self.run_checker()
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("EXPIRY_INVALID", r.stdout)

    def test_invalid_pa_today_is_environment_failure(self):
        self.write_pa("PA-0001", "2026-12-31")
        r = self.run_checker(today="24/08/2026")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("ENVIRONMENT_FAILURE", r.stdout)

    def test_missing_authorization_dir_is_environment_failure(self):
        shutil.rmtree(self.tmp / "docs/project-control/authorizations")
        r = self.run_checker()
        self.assertEqual(r.returncode, 2, r.stdout)

    def test_missing_closure_dir_is_tolerated(self):
        shutil.rmtree(self.tmp / "docs/project-control/authorization-closures")
        self.write_pa("PA-0001", "2026-12-31")
        r = self.run_checker()
        self.assertEqual(r.returncode, 0, r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=1)
