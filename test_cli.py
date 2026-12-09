import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ledger import seal
from make_demo import fixture

HERE = Path(__file__).resolve().parent


class LedgerTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def command(self, script, *args):
        return subprocess.run([sys.executable, str(HERE / script), *map(str, args)],
                              capture_output=True, text=True, check=False)

    def generate(self, routine=False):
        out = self.root / "generated"
        result = self.command("make_demo.py", "--out", out, *(["--routine"] if routine else []))
        self.assertEqual(result.returncode, 0, result.stderr)
        head = (out / "demo-head.txt").read_text().strip()
        self.assertEqual(result.stdout.strip(), head)
        return out / "ledger.json", head

    def audit(self, file, head, date="2026-11-10"):
        return self.command("ledger.py", file, "--expected-head", head, "--as-of", date)

    def reseal(self, alter):
        doc, old = fixture()
        raw = [row["receipt"] for row in doc["records"]]
        alter(raw)
        new, head = seal(doc["actors"], raw)
        path = self.root / "altered.json"
        path.write_text(json.dumps(new))
        return path, head, old

    def test_routine_boundary_is_verified(self):
        path, head = self.generate(routine=True)
        result = self.audit(path, head, "2026-11-02")
        self.assertEqual(result.returncode, 0, result.stderr)
        finding = json.loads(result.stdout)["findings"][0]
        self.assertEqual((finding["verification_age_days"], finding["status"]), (30, "verified"))

    def test_main_demo_detects_expiry_and_reopened_overdue(self):
        path, head = self.generate()
        result = self.audit(path, head)
        self.assertEqual(result.returncode, 1, result.stderr)
        findings = {row["finding"]: row for row in json.loads(result.stdout)["findings"]}
        self.assertEqual(findings["lab-baseline"]["status"], "verification_expired")
        self.assertEqual(findings["lab-retention"]["status"], "reopened")
        self.assertEqual(findings["lab-retention"]["history"][-2]["status"], "verified")
        self.assertTrue(findings["lab-retention"]["overdue"])

    def test_direct_receipt_tampering_stops_before_report(self):
        path, head = self.generate()
        data = json.loads(path.read_text())
        data["records"][0]["receipt"]["severity"] = "low"
        path.write_text(json.dumps(data))
        result = self.audit(path, head)
        self.assertEqual(result.returncode, 2)
        self.assertIn("receipt digest mismatch", result.stderr)
        self.assertFalse(result.stdout)

    def test_whole_rewrite_still_fails_independent_checkpoint(self):
        path, _, old = self.reseal(lambda rows: rows[0].update(severity="low"))
        result = self.audit(path, old)
        self.assertEqual(result.returncode, 2)
        self.assertIn("independently pinned head", result.stderr)

    def test_retest_cannot_be_performed_by_remediator(self):
        path, head, _ = self.reseal(lambda rows: rows[2].update(actor="lab-remediator"))
        self.assertIn("requires reviewer independence", self.audit(path, head).stderr)

    def test_wrong_action_reference_is_rejected(self):
        path, head, _ = self.reseal(lambda rows: rows[2].update(action_receipt="lab-b-action"))
        self.assertIn("and the active action", self.audit(path, head).stderr)

    def test_failed_retest_requires_new_action(self):
        def alter(rows):
            rows.append({**rows[-1], "id": "lab-b-second-pass", "kind": "retest_passed"})
        path, head, _ = self.reseal(alter)
        self.assertIn("and the active action", self.audit(path, head).stderr)

    def test_nonmonotonic_record_date_is_rejected(self):
        path, head, _ = self.reseal(lambda rows: rows[-1].update(date="2026-10-20"))
        self.assertIn("out-of-order", self.audit(path, head).stderr)

    def test_new_action_after_failure_can_restore_verification(self):
        def alter(rows):
            rows.extend([
                {**rows[-3], "id": "lab-b-new-action", "date": "2026-11-02"},
                {**rows[-2], "id": "lab-b-new-pass", "date": "2026-11-03",
                 "action_receipt": "lab-b-new-action"},
            ])
        path, head, _ = self.reseal(alter)
        result = self.audit(path, head)
        self.assertEqual(result.returncode, 1, result.stderr)  # old baseline verification still expired
        self.assertEqual(json.loads(result.stdout)["findings"][1]["status"], "verified")


if __name__ == "__main__":
    unittest.main()
