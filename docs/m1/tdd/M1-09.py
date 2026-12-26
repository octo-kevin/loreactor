"""M1-09. Compare values and effects, never infer agreement from counts."""

from copy import deepcopy
import sys
import unittest
from unittest.mock import patch

from support import ROOT, RepoCase
from loreactor.baseline import baseline
from loreactor.errors import LoreactorError
from loreactor.journal import Journal
from loreactor.replay import replay
from loreactor.timeline import timeline

sys.path.insert(0, str(ROOT / "docs/m1/acceptance"))
from isolated import isolated


class Compare(RepoCase):
    def setUp(self):
        super().setUp()
        self.put("one.md", "### R01 Scope\n\nKeep.\nException: test.\n"
                 "### R02 Other\n\nOK.\n"
                 "## Scenarios\n\n| 场景 | 预期结果 | 关联需求 |\n| --- | --- | --- |\n"
                 "| A | B | R01、R02 |\n")
        self.commit()
        from loreactor.compare import compare
        self.compare = compare
        self.left = replay("HEAD", self.repo)
        self.right = baseline("HEAD", self.repo)

    def test_T01_omitted_revision_changes_only_one_rule_despite_equal_counts(self):
        from loreactor.compare import locate
        with isolated("a6097ca") as (repo, commit):
            log = timeline(commit, repo)
            for step in log["steps"]:
                if step["commit"].startswith("2a8c271"):
                    step["changes"] = []
            with patch("loreactor.replay.timeline", return_value=log):
                old = replay(commit, repo)
            frozen = baseline(commit, repo)
            self.assertEqual(len(old["facts"]), len(frozen["facts"]))
            result = self.compare(old, frozen)
            changes = result["differences"]
            self.assertEqual([(c["target"], c["kind"]) for c in changes], [("R10", "stale")])
            first = changes[0]
            self.assertIn("仅凭本地", str(first["history"]["value"]))
            self.assertIn("父分支已提交的记录", str(first["baseline"]["value"]))
            self.assertNotEqual(first["history"]["source"]["version"],
                                first["baseline"]["source"]["version"])
            self.assertEqual(len(locate(Journal(repo).all(), first)), 1)

    def test_T02_detect_links_exceptions_and_unfounded_extras(self):
        a, b, scenario = self.left["facts"]
        scenario["value"]["requirements"].remove("R02")
        a["value"]["rules"].pop()
        b["value"]["rules"].append("New rule")
        result = self.compare(self.left, self.right)
        self.assertCountEqual([c["kind"] for c in result["differences"]],
                              ["missing_link", "missing_exception", "extra_rule"])
        link = next(c for c in result["differences"] if c["kind"] == "missing_link")
        self.assertEqual(link["affects"], ["R02"])
        self.assertIsNone(link["history"])
        self.assertTrue(all(c["blocking"] for c in result["differences"]))

    def test_T03_partial_overlap_and_uncertain_scope(self):
        left = self.left["facts"][0]
        left["scope"] = ["web", "app"]
        right = self.right["facts"][0]
        right["scope"] = "web"
        app = deepcopy(right)
        app["scope"] = "app"
        app["source"]["path"] = "other.md"
        app["value"]["rules"][0] = "Opposite."
        self.right["facts"].append(app)
        changes = self.compare(self.left, self.right)["differences"]
        self.assertEqual([(d["scope"], d["kind"]) for d in changes], [("app", "stale")])
        self.assertEqual(changes[0]["baseline"]["source"]["path"], "other.md")
        app["scope"] = None
        changes = self.compare(self.left, self.right)["differences"]
        self.assertIn("unknown_scope", [d["kind"] for d in changes])
        app["scope"] = "web"
        self.assertIn("conflict", [d["kind"] for d in self.compare(self.left, self.right)["differences"]])
        del app["id"]
        self.assertIn("unlocated", [d["kind"] for d in self.compare(self.left, self.right)["differences"]])

    def test_T04_mismatch_requires_realignment_and_gaps_have_no_invented_value(self):
        with self.assertRaisesRegex(LoreactorError, "BASELINE_MISMATCH"):
            self.compare(self.left, dict(self.right, commit="other"))
        with self.assertRaisesRegex(LoreactorError, "RULE_MISMATCH"):
            self.compare(dict(self.left, rule="new"), self.right)
        with self.assertRaisesRegex(LoreactorError, "INCOMPLETE_HISTORY"):
            self.compare(dict(self.left, complete=False), self.right)
        self.left["gaps"] = [dict(code="NO_PROOF", target="R01", scope="project",
                                  source=self.left["facts"][0]["source"], blocking=True)]
        result = self.compare(self.left, self.right)
        self.assertEqual(len(result["differences"]), 1)
        gap = result["differences"][0]
        self.assertEqual(gap["kind"], "evidence_gap")
        self.assertIsNone(gap["baseline"])
        self.assertTrue(gap["blocking"])
        self.assertEqual(result["advisories"][0]["kind"], "evidence_gap")
        self.assertFalse(result["advisories"][0]["blocking"])

    def test_T03_explanation_is_bound_to_the_difference_without_deciding_it(self):
        self.left["facts"][0]["value"]["rules"][0] = "Preserve."
        changes = self.compare(self.left, self.right)["differences"]
        note = dict(id=changes[0]["id"], judgment="equivalent",
                    reason="same action and same scope", impact="unchanged")
        result = self.compare(self.left, self.right, explanations=[note])
        self.assertEqual(result["differences"][0]["explanation"], note)
        self.assertTrue(result["differences"][0]["blocking"])
        self.left["facts"][0]["value"]["rules"][0] = "Remove."
        with self.assertRaisesRegex(LoreactorError, "STALE_EXPLANATION"):
            self.compare(self.left, self.right, explanations=[note])

    def test_T02_equal_results_cannot_hide_missing_scenario_owners(self):
        for owners in (["R01", "R77"], []):
            with self.subTest(owners=owners):
                for side in (self.left, self.right):
                    side["facts"][-1]["value"]["requirements"] = owners
                issue, = self.compare(self.left, self.right)["differences"]
                self.assertEqual(issue["kind"], "unlocated")
                self.assertEqual(issue["field"], "requirements")
                self.assertEqual(issue["baseline"]["source"]["path"], "one.md")
                self.assertEqual(issue["history"]["source"]["start"], 12)
                self.assertEqual(issue["affects"], ["R77"] if owners else ["*"])

    def test_T03_orphan_test_file_is_locatable_but_cannot_be_accepted(self):
        self.put("docs/tdd/S-03.py", "# No corresponding task declaration.")
        commit = self.commit()
        result = self.compare(replay(commit, self.repo), baseline(commit, self.repo))
        issue, = result["differences"]
        self.assertEqual((issue["target"], issue["field"]), ("S-03/tdd", "task"))
        self.assertEqual(issue["baseline"]["source"]["path"], "docs/tdd/S-03.py")
        self.assertEqual(issue["scope"], "?")

    def test_T04_no_identified_requirements_is_an_unresolved_coverage_gap(self):
        self.put("one.md", "The export excludes deleted items.")
        commit = self.commit()
        result = self.compare(replay(commit, self.repo), baseline(commit, self.repo))
        issue, = result["differences"]
        self.assertEqual(issue["field"], "NO_REQUIREMENTS")
        self.assertEqual(issue["affects"], ["*"])
        self.assertEqual(issue["baseline"]["sources"][0]["path"], "one.md")

    def test_T03_same_task_slot_different_documents_and_invalid_identity(self):
        for folder in ("one", "two"):
            self.put(folder + "/specs/S-10.md", "# S-10\n\nR01\n\n" + folder)
        version = self.commit()
        history, end = replay(version, self.repo), baseline(version, self.repo)
        issue, = self.compare(history, end)["differences"]
        self.assertEqual(issue["field"], "attachment")
        self.assertEqual({v["source"]["path"] for v in issue["baseline"]["alternatives"]},
                         {"one/specs/S-10.md", "two/specs/S-10.md"})
        end["facts"][0]["value"]["task"] = []
        with self.assertRaisesRegex(LoreactorError, "INVALID_FACT"):
            self.compare(history, end)


if __name__ == "__main__":
    unittest.main(verbosity=2)
