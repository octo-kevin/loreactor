"""M1-13. Handoff exercises only the released product interfaces and its own fixtures."""

import sys
import unittest

from support import ROOT, RepoCase
from review_fixture import competing, pass_review

sys.path.insert(0, str(ROOT / "docs/m1/acceptance"))


class Handoff(RepoCase):
    def test_T01_transfer_clean_sample_and_recover_without_original_state(self):
        from handoff import run
        out = self.base / "delivery"
        result = run(ROOT, "8f6744c", output=out)
        self.assertTrue(result["handed_off"])
        self.assertEqual(result["recovery"]["imported"], result["operations"])
        self.assertTrue(all(result["recovery"]["equal"].values()))
        self.assertTrue(result["recovery"]["started_empty"])
        self.assertEqual(result["recovery"]["files"], 12)
        self.assertTrue((out / "view/index.md").is_file())
        self.assertTrue((out / "records.bundle").is_file())
        self.assertEqual(result["remaining"], [])
        self.assertEqual(result["evidence_gaps"], 23)
        self.assertEqual(result["questions"], 0)

    def test_T02_keep_processing_then_reject_and_repair(self):
        from handoff import run
        notes = competing(self.repo, self.git)
        self.put("later.md", "### R09 Continue\n\nKeep going.")
        self.commit()
        stopped = run(self.repo, self.branch, notes=notes)
        self.assertFalse(stopped["handed_off"])
        self.assertEqual(len(stopped["remaining"]), 2)
        self.assertIn("later.md", stopped["covered"])
        self.assertEqual(stopped["questions"], 0)

        def synthetic_decisions(book, problems):
            for item in problems:
                pass_review(book, item)

        fixed = run(self.repo, self.branch, notes=notes, repair=synthetic_decisions)
        self.assertTrue(fixed["handed_off"])
        self.assertEqual(fixed["checks"], ["blocked", "passed"])
        self.assertEqual(len(fixed["resolved"]), 2)
        self.assertEqual(fixed["remaining"], [])
        self.assertFalse((self.repo / ".loreactor").exists())

    def test_T03_report_new_commits_and_exclude_derived_material(self):
        from handoff import run
        self.put("spec.md", "### R04 Rule\n\nCurrent")
        self.put("docs/current/auto.md", "### R99 Wrong")
        start = self.commit()

        def advance():
            self.put("new.md", "### R10 Later")
            self.commit()

        report = run(self.repo, self.branch, after_pin=advance)
        self.assertEqual(report["source"], start)
        self.assertEqual(report["current"], self.git("rev-parse", "HEAD"))
        self.assertFalse(report["up_to_date"])
        self.assertEqual(report["increment"], ["new.md"])
        self.assertEqual(report["requirements"], ["R04"])
        self.assertNotIn("docs/current/auto.md", report["covered"])
        self.assertTrue(report["handed_off"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
