"""Independently break one part of each of the 15 legacy proof chains."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import runpy
import unittest

fixture = runpy.run_path(str(Path(__file__).resolve().parents[1]/"tdd/M5-05.py"))
from loreactor.effective import effective
from loreactor.technical import classify
from loreactor.codec import digest
from loreactor.eligibility import eligibility

TECH = fixture["TECH"]
ROOT = fixture["ROOT"]


def changes(row):
    body = row["content"]
    for key, value in (("rules", body["rules"]+["new"]), ("title","new"), ("scope","project"),
                       ("criteria", body["criteria"][:-1]), ("status","pending"), ("constraints",[]),
                       ("supersedes", ["earlier"]), ("target","other"), ("depends",["new"])):
        yield key, dict(row, content=dict(body, **{key:value}))
    for key, value in (("version","0"*64), ("start", 0), ("end", 1), ("commit","HEAD")):
        yield key, dict(row, sources=[dict(row["sources"][0], **{key:value}),*row["sources"][1:]])
    yield "spec", dict(row, sources=row["sources"][:-1])
    yield "origin", dict(row, refs=[])


class Controls(unittest.TestCase):
    sample = fixture["PlanRead"]

    @classmethod
    def setUpClass(cls):
        sample = cls.sample
        sample.setUpClass()
        cls.frame = fixture["projected"](ROOT, sample.commit, sample.rows, sample.result)

    def test_every_scoped_contract_rejects_independent_errors(self):
        sample = self.sample
        counts = Counter()
        rows = sample.rows
        before = digest(rows)
        accepted = classify(ROOT, rows, sample.result, tips=[sample.commit])
        self.assertEqual(len(accepted), 15)
        for key, proof in accepted.items():
            self.assertIn("business", proof, (key, proof))
            focus = {k:v for k,v in rows.items() if v["kind"]!="revision" or k==key}
            for name, edit in changes(rows[key]):
                trial = classify(ROOT, dict(focus, **{key:edit}), sample.result, tips=[sample.commit])
                self.assertNotIn("business", trial.get(key, {}), (name,key))
                counts[name] += 1
        self.assertEqual(sum(counts.values()),225)
        self.assertEqual(digest(rows), before)
        print(json.dumps(dict(witnesses=len(accepted), rejected=counts), sort_keys=True))

    def test_missing_votes_and_mismatched_task_boundaries_are_not_authority(self):
        sample = self.sample
        for key, op in (("review", "M4-plan-approval"), ("task","M4-plan#M4-01"),
                        ("input","M4-input"), ("plan","M4-plan")):
            rows = dict(sample.rows)
            change = deepcopy(rows[op])
            if key=="review":
                change["content"]["rework"] = change["content"]["approve"][:]
            if key=="task":
                change["content"]["boundary"]["allow"] = ["different"]
            if key=="input":
                change["content"]["approved_plan"] = sample.commit
            if key=="plan":
                change["content"]["tasks"]["M4-01"]["goal"] = "other"
            rows[op] = change
            trial = classify(ROOT, rows, sample.result, tips=[sample.commit])
            self.assertIn("error", trial["M4-technical-R03"], key)

    def test_new_business_value_cannot_inherit_the_old_plan(self):
        sample = self.sample
        old = effective(self.frame, "R04", "M4-technical")
        initial, = [v for v in old["effective"] if v["baseline"]]
        replacement = dict(sample.rows[TECH], op_id="updated", refs=[],
                           content=dict(id="R04",scope="project",status="confirmed",rules=["new"],
                                        supersedes=[initial["ref"]]))
        frame = dict(self.frame, operations=dict(sample.rows, updated=replacement))
        state = effective(frame, "R04", "M4-technical")
        self.assertNotIn(TECH, [r["ref"] for r in state["effective"]])
        self.assertFalse(eligibility(frame,"R04","M4-technical",state=state)["allowed"]["implement"])
        self.assertTrue(any(g["code"]=="STALE_TECHNICAL_BASIS" for g in state["gaps"]))
        other = effective(frame, "R03", "M4-technical")
        self.assertTrue(eligibility(frame,"R03","M4-technical",state=other)["allowed"]["implement"])
        unrelated = dict(replacement, content=dict(replacement["content"], scope="mobile"))
        web = dict(self.frame, operations=dict(sample.rows, updated=unrelated))
        self.assertTrue(eligibility(web,"R04","M4-technical")["allowed"]["implement"])


class Pinned(fixture["RepoCase"]):
    def test_resolution_must_belong_to_the_same_checked_snapshot(self):
        review = fixture["review"]
        uid = fixture["begin"](self.repo, fixture["competing"](self.repo, self.git))
        book = fixture["Journal"](self.repo)
        for problem in review.evaluate(book.all(), uid)["unresolved"]:
            fixture["pass_review"](book, problem)
        result = review.evaluate(book.all(), uid)
        records = {r["op_id"]:r for r in book.all()}
        frame = fixture["projected"](self.repo,self.git("rev-parse", "HEAD"),records,result)
        wrong = [dict(frame, version="prior"), dict(frame, commit="other"),
                 dict(frame, checked=dict(frame["checked"], binding="different"))]
        for altered in wrong:
            denied = eligibility(altered,"R04","project")
            self.assertFalse(denied["allowed"]["accept"])
            self.assertIn("REVIEW_REQUIRED", [x["code"] for x in denied["reasons"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
