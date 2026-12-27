"""M5-05. An intake review can justify a separation, never a blanket exemption."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from review_fixture import begin, competing, pass_review
from loreactor import query_snapshot, review
from loreactor.baseline import baseline
from loreactor.check import RULE
from loreactor.codec import digest
from loreactor.effective import effective
from loreactor.eligibility import eligibility
from loreactor.journal import Journal
from loreactor.planning import plan_status
from loreactor.snapshot import git

TECH = "M4-technical-R04"


def projected(repo, commit, records, result, *, channel="checked"):
    """Supply the output of the intake stage only. The reader still has to check the Git sources."""
    tree = git(repo, "rev-parse", commit+"^{tree}").decode().strip()
    state = dict(result, rule=RULE, snapshot=dict(kind="commit", commit=commit, tree=tree),
                 channel=channel, binding=digest([RULE, tree, result]))
    with patch.object(query_snapshot, "inspect", return_value=records), \
         patch.object(query_snapshot, "check", return_value=state):
        return query_snapshot.snapshot(repo, ref=commit)


class PlanRead(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = query_snapshot.snapshot(ROOT, ref="74386bd")
        cls.commit = raw["commit"]
        facts = baseline(cls.commit, ROOT)["facts"]
        cls.rows = raw["operations"]
        record = dict(commit=cls.commit, conflicts=[])
        ref = review.identity("review", record)
        cls.rows[ref] = dict(op_id=ref, kind="review", refs=[], sources=[], baseline=None, content=record)
        cls.result = dict(commit=cls.commit, review=ref, approved=facts, unresolved=[], resolved=[])

    def test_T01_scoped_plan_is_preserved_without_accepting_the_product(self):
        before = digest(self.rows)
        frame = projected(ROOT, self.commit, self.rows, self.result)
        state = effective(frame, "R04", "M4-technical")
        self.assertEqual(len(state["disputes"]), 0)
        facts = {r["ref"]:r for r in state["effective"]}
        business, = [v for v in facts.values() if v["baseline"]]
        self.assertEqual(len(facts), 2)
        self.assertEqual(facts[TECH].get("role"), "technical-conditions")
        self.assertEqual(facts[TECH]["criteria"], self.rows[TECH]["content"]["criteria"])
        self.assertEqual((business["evidence"], business["claims"]), ({}, []))
        plan = plan_status(frame, "M4-plan")
        self.assertTrue(all(t["ready"] for t in plan["tasks"].values()))
        self.assertEqual(before, digest(self.rows))

    def test_T02_lookalikes_missing_criteria_and_invalid_reviews_keep_the_dispute(self):
        changes = [
            lambda rows: rows[TECH]["content"]["rules"].append("different"),
            lambda rows: rows[TECH]["sources"][0].update(version="0"*64),
            lambda rows: rows[TECH]["content"]["criteria"].pop(),
            lambda rows: rows[TECH]["sources"].pop(),
            lambda rows: rows["M4-plan-approval"]["content"].update(plan_version="obsolete"),
            lambda rows: rows["M4-input"]["content"].update(approved=""),
        ]
        for i, change in enumerate(changes):
            rows = deepcopy(self.rows)
            change(rows)
            frame = projected(ROOT, self.commit, rows, self.result)
            state = effective(frame, "R04", "M4-technical")
            self.assertEqual(len(state["disputes"]), 1, i)
            self.assertTrue(state["disputes"][0].get("technical_errors", {}).get(TECH), i)
            self.assertFalse(eligibility(frame, "R04", "M4-technical", state=state)["allowed"]["implement"])
        rows = deepcopy(self.rows)
        extra = deepcopy(rows[TECH])
        extra.update(op_id="independent", refs=[])
        extra["content"]["rules"].append("unrelated business assertion")
        rows["independent"] = extra
        state = effective(projected(ROOT, self.commit, rows, self.result), "R04", "M4-technical")
        heads = state["disputes"][0]["heads"]
        self.assertIn("independent", heads)
        self.assertNotIn(TECH, heads)
        self.assertTrue(any(v.startswith("fact-") for v in heads))


class IntakeRead(RepoCase):
    def test_T03_only_the_receipted_decision_and_recheck_are_closed(self):
        uid = begin(self.repo, competing(self.repo, self.git))
        book = Journal(self.repo)
        for problem in review.evaluate(book.all(), uid)["unresolved"]:
            pass_review(book, problem)
        result = review.evaluate(book.all(), uid)
        self.assertFalse(result["unresolved"])
        records = {r["op_id"]:r for r in book.all()}
        commit = self.git("rev-parse", "HEAD")

        def holds(rows, channel="checked"):
            frame = projected(self.repo, commit, rows, result, channel=channel)
            decision = eligibility(frame, "R04", "project")
            return {r["ref"] for r in decision["reasons"] if r["code"] == "REVIEW_REQUIRED"}

        self.assertEqual(holds(records), set())
        choice = result["resolved"][0]
        clone = dict(records[choice["conflict"]], op_id="new-case")
        self.assertEqual(holds(dict(records, **{"new-case": clone})), {"new-case"})
        for field in ("decision", "recheck"):
            stale = deepcopy(records)
            stale[choice[field]]["content"].update({"choice":"other"} if field == "decision"
                                                     else {"evidence":""})
            self.assertIn(choice["conflict"], holds(stale))
        self.assertIn(choice["conflict"], holds(records, channel="prior"))
        missing = dict(records)
        del missing[choice["recheck"]]
        self.assertIn(choice["conflict"], holds(missing))


if __name__ == "__main__":
    unittest.main(verbosity=2)
