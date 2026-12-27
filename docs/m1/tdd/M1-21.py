"""Verify the retained intake and repeat the controlled failures on an isolated Git history."""
import json
from pathlib import Path
import sys
import unittest

from support import ROOT
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"acceptance"))


class Contract(unittest.TestCase):
    def setUp(self):
        try:
            import coverage_trial
        except ModuleNotFoundError as exc:
            if exc.name != "coverage_trial":
                raise
            self.fail("missing independent coverage trial")
        self.trial=coverage_trial
        self.path=Path(__file__).resolve().parents[1]/"evidence"/"coverage-trial.json"
        self.assertTrue(self.path.is_file(),"missing frozen independent intake")

    def test_T01_retrospective_crosswalk(self):
        data=json.loads(self.path.read_text())
        self.trial.verify(data,ROOT)
        self.assertEqual(len(data["crosswalk"]),24)
        self.assertEqual(len({m["path"] for m in data["crosswalk"]}),14)
        data["crosswalk"][0]["reason"]=""
        with self.assertRaises(ValueError):
            self.trial.verify(data,ROOT)

    def test_T02_unnumbered_constraint_and_reversal(self):
        result=self.trial.mutations()
        for name in ("fresh","incremental"):
            self.assertTrue(result[name]["reversal"])
            self.assertTrue(result[name]["outside"])
            self.assertTrue(result[name]["later"])
        self.assertEqual(result["fresh"]["problems"],result["incremental"]["problems"])

    def test_T03_move_wording_header_and_delete(self):
        results=self.trial.mutations()["steps"]
        self.assertEqual([s["case"] for s in results],["move","wording","header","delete"])
        self.assertTrue(all(s["same"] for s in results))
        self.assertTrue(results[0]["reuse"])
        self.assertFalse(results[0]["affected"])
        self.assertEqual(results[1]["owners"],["R10"])
        self.assertIn("context",results[2]["reasons"])
        self.assertIn("removed",results[3]["reasons"])

    def test_T04_restored_and_blocked_results(self):
        data=json.loads(self.path.read_text())
        for name in ("fixed","start","blocked"):
            sample=data[name]
            self.assertEqual(sample["operations"],sample["recovered"])
            self.assertTrue(sample["operations"])
            self.assertEqual(sample["second_import"],0)
            self.assertEqual(sample["local_check"],sample["restored_check"])
            self.assertTrue(sample["review"])
            if name=="blocked":
                self.assertTrue(sample["unresolved"])
                self.assertFalse(sample["view"])
            elif name=="fixed":
                self.assertFalse(sample["unresolved"])
                self.assertEqual(sample["view"],sample["restored_view"])
                self.assertTrue(sample["view"])
                self.assertEqual(sample["counts"],[10,10,23,60,42])


if __name__ == "__main__":
    unittest.main(verbosity=2)
