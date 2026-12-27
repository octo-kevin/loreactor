"""M1-17 offline behavior checks."""

import importlib
import unittest
from support import ROOT, RepoCase
from coverage_fixture import point, item, sample
from loreactor.journal import Journal
from loreactor.errors import LoreactorError


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.coverage_history")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.coverage_history":
                raise
            self.fail("missing implementation: " + error.name)

    def policy_input(self):
        ref, ids, note = sample(self, "# Duty\n\nConfirm impact\n\nImplementation\n\nIllustration")
        note["knowledge"] = [point("policy", "confirm", ["R01", "R03"]),
                             point("flow", "apply", ["R04"], depends=["policy"]),
                             point("picture", "show", ["R05"], display=["policy"])]
        note["items"] = [item(ids[0]), item(ids[1], "policy"), item(ids[2], "flow"),
                         item(ids[3], "picture")]
        return ref, ids, note

    def test_T01_time_order_and_disputes(self):
        first, ids, note = self.policy_input()
        note["items"][1]["disposition"] = "dispute"
        self.put("new.md", "later")
        second = self.commit()
        last = dict(note, commit=second, items=[dict(note["items"][1], disposition="extract")],
                    knowledge=note["knowledge"][:1])
        result = self.cli("coverage-history", "--ref", second, data={"notes": [note, last]})
        old = self.api.read_history(Journal(self.repo).all(), result["steps"][0]["id"])
        self.assertEqual(old["items"][ids[1]]["disposition"], "dispute")
        self.assertEqual(len(old["items"]), 4)
        self.assertEqual(result["items"][ids[1]]["disposition"], "extract")
        self.assertEqual(len(result["items"]), 5)
        self.assertEqual([s["commit"] for s in result["steps"]], [first, second])

    def test_T02_transitive_not_display(self):
        _, ids, note = self.policy_input()
        self.put("policy.md", "# Duty\n\nReject impact\n\nImplementation\n\nIllustration")
        tip = self.commit()
        result = self.api.track(tip, self.repo, notes=[note])
        impact = result["steps"][-1]["impact"]
        self.assertEqual(impact["points"], ["flow", "policy"])
        self.assertEqual(impact["requirements"], ["R01", "R03", "R04"])
        self.assertIn(ids[1], impact["origins"])
        self.assertTrue(any(row["points"] == ["flow"] and not row["complete"]
                            for row in result["items"].values()))
        self.assertFalse(any(row["points"] == ["picture"] and not row["complete"]
                             for row in result["items"].values()))

    def test_T03_move_scope_delete_and_rule(self):
        _, ids, note = self.policy_input()
        self.git("mv", "policy.md", "moved.md")
        moved = self.commit()
        a = self.api.track(moved, self.repo, notes=[note])
        self.assertEqual(a["steps"][-1]["impact"]["points"], [])
        self.assertEqual(len(a["steps"][-1]["reuse"]), 4)
        self.assertEqual({p["path"] for p in a["items"].values()}, {"moved.md"})
        b = self.api.track(moved, self.repo, notes=[note], rules={moved: "scope/2"})
        self.assertEqual(len(b["steps"][-1]["impact"]["points"]), 3)
        self.put("moved.md", "# Changed\n\nConfirm impact\n\nImplementation\n\nIllustration")
        scoped = self.commit()
        self.git("rm", "moved.md")
        end = self.commit()
        result = self.api.track(end, self.repo, notes=[note])
        self.assertEqual(result["steps"][-2]["commit"], scoped)
        self.assertIn("context", result["steps"][-2]["impact"]["origins"].values())
        self.assertEqual(result["items"], {})
        self.assertEqual(len(result["steps"][-1]["removed"]), 4)
        old = self.api.read_history(Journal(self.repo).all(), a["steps"][0]["id"])
        self.assertEqual(old["items"][ids[1]]["path"], "policy.md")

    def test_T04_resume_incremental_and_input_isolation(self):
        first, _, note = self.policy_input()
        self.put("other.md", "noise")
        end = self.commit()
        with self.assertRaises(InterruptedError):
            self.api.track(end, self.repo, notes=[note], after=lambda *_: self.interrupt())
        journal = Journal(self.repo)
        self.assertEqual(len(journal.all()), 1)
        partial = self.api.track(first, self.repo, notes=[note])
        self.assertEqual(len(journal.all()), 1)
        resumed = self.api.track(end, self.repo, notes=[note])
        whole = self.api.track(end, self.repo, notes=[note], write=False)
        self.assertEqual(resumed, whole)
        self.assertEqual(resumed["steps"][:1], partial["steps"])
        self.assertEqual(resumed["steps"][-1]["impact"]["points"], [])
        self.assertEqual(self.api.read_history(journal.all(), resumed["id"]), resumed)
        alternate = self.api.track(end, self.repo, notes=[dict(note, actor="another")])
        self.assertNotEqual(alternate["id"], resumed["id"])
        self.assertEqual(len(journal.all()), 4)
        with self.assertRaisesRegex(LoreactorError, "INVALID_STEP_INPUT"):
            self.api.track(first, self.repo, notes=[dict(note, commit=end)])

    def interrupt(self):
        raise InterruptedError


if __name__ == "__main__":
    unittest.main(verbosity=2)
