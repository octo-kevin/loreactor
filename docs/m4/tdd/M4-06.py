"""M4-06 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.workspace import Workspace, event
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError
import json
from loreactor.effective import effective
from loreactor.eligibility import eligibility
from loreactor.merge_candidates import compare


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.resolution")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.resolution":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)

        self.at = "2026-12-27T08:00:00+00:00"
        self.base_rev = self.add(self.rule("base", "30", "project", None))

    def rule(self, op, days, scope="web", prior="base", **fields):
        return event(op, "revision", dict(id="R07", scope=scope, target="period",
                     rules=[days], status="confirmed", supersedes=[prior] if prior else [], **fields),
                     baseline=prior)

    def add(self, *rows):
        self.work.append(rows, expect=self.work.frame()["version"])
        return self.flush()

    def flush(self):
        self.assertEqual(self.work.seal()["state"], "sealed")
        return self.commit()

    def call(self, verb, **data):
        return getattr(self.api, verb)(self.work, dict(expect=self.work.frame()["version"],
                    at=self.at, actor="fixture-owner", **data))

    def state(self, repo=None):
        return self.api.status(snapshot(repo or self.repo))

    def merge(self, other):
        self.git("merge", "--quiet", "--no-ff", "-m", "test-integrate offline branches", other)
        return self.git("rev-parse", "HEAD")

    def register(self, commit):
        version=compare(self.repo, commit)["version"]
        return self.call("register", merge=commit, version=version, analysis="review the common period")

    def prepare(self, shared=False):
        left=self.add(self.rule("a", "7", ["web","mobile"]))
        self.git("switch","-qc",self.branch_name("right"),self.base_rev)
        self.add(self.rule("b", "7" if shared else "14", ["web","mobile"]))
        self.merged=self.merge(left)
        head=self.git("rev-parse","HEAD")
        self.register(self.merged)
        self.assertEqual(head,self.git("rev-parse","HEAD"))
        return {p["scope"]:p for p in self.state()["cases"].values()}

    @staticmethod
    def target(row):
        return {k:row[k] for k in ("ref", "scope", "version")}

    def decide(self, row, choice="a", **overrides):
        data=dict(**self.target(row), role="human", reply="Use this exact option in the fixture",
                  choices={"rules":choice}, evidence="fixture approval #1")
        data.update(overrides)
        return self.call("decide", **data)["decision"]

    def review(self, row, vote):
        return self.call("review", **self.target(row), decision=vote, proof="read both source records")

    def gate(self, area):
        return eligibility(self.work.frame(), "R07", area)["allowed"]

    def test_T01_two_scopes_only_one_recovered(self):
        rows=self.prepare()
        self.assertEqual(set(rows), {"web","mobile"})
        self.assertFalse(self.gate("web")["implement"])
        self.assertTrue(self.gate("desktop")["implement"])
        web=rows["web"]
        self.assertEqual(web["last"]["rules"], ["30"])
        vote=self.decide(web)
        self.assertFalse(self.gate("web")["accept"])
        self.review(web,vote)
        self.assertTrue(self.gate("web")["accept"])
        self.assertFalse(self.gate("mobile")["publish"])
        self.assertEqual(self.state()["blocking"],[rows["mobile"]["ref"]])
        rule,=effective(self.work.frame(),"R07","web")["effective"]
        self.assertEqual((rule["rules"],set(rule["supersedes"])),(["7"],{"a","b"}))
        self.assertEqual(set(rows["mobile"]["path"]), {"a","b"})

    def test_T02_rendering_unsupported_vote_or_absent_review_never_clears(self):
        web=self.prepare()["web"]
        self.put("docs/current/index.md","7\n")
        for changes in (dict(role="agent"),dict(reply=""),dict(evidence=""),dict(scope="mobile"),
                        dict(version=self.base_rev),dict(choices={"rules":"base"})):
            with self.assertRaises(LoreactorError, msg=changes):
                self.decide(web,**changes)
        self.assertIn("decision", self.state()["cases"][web["ref"]]["missing"])
        vote=self.decide(web)
        self.assertEqual(self.state()["cases"][web["ref"]]["missing"],["review"])
        with self.assertRaises(LoreactorError):
            self.review(web,vote+"-bogus")
        self.assertTrue(self.gate("web")["supplement"])
        self.assertFalse(self.gate("web")["publish"])

    def test_T02_incomplete_chain_on_replay_stays_blocked(self):
        web=self.prepare()["web"]
        vote=self.decide(web)
        receipt=self.review(web,vote)
        frame=self.work.frame()
        for key in (vote,receipt["review"],receipt["revision"],"a","b"):
            cut=dict(frame,operations={k:v for k,v in frame["operations"].items() if k!=key})
            self.assertIn(web["ref"],self.api.status(cut)["blocking"],key)
            self.assertFalse(eligibility(cut,"R07","web")["allowed"]["implement"],key)

    def test_T03_verified_bypass_and_missing_check_survive_without_cache(self):
        meta=dict(id="R07",target="period",scope="web",version=self.base_rev,check="before-commit")
        receipt=dict(meta,bypassed_by="fixture-person")
        self.put("audit/receipt.json",json.dumps(receipt))
        proof=self.commit()
        src=dict(path="audit/receipt.json",version=self.git("rev-parse","HEAD:audit/receipt.json"),commit=proof)
        with self.assertRaises(LoreactorError):
            self.call("notice",**dict(receipt,bypassed_by="invented"),kind="bypass",proof=src)
        one=self.call("notice",**receipt,kind="bypass",proof=src)
        two=self.call("notice",**dict(meta,scope="mobile"),kind="unknown",proof="no result on file")
        self.flush()
        peer=self.base/"peer"
        self.git("clone","-q","--no-local",str(self.repo),str(peer))
        restored=self.cli("resolution","status","--ref","HEAD",repo=peer)
        self.assertEqual(set(restored["blocking"]),{one["ref"],two["ref"]})
        self.assertEqual(restored["cases"][one["ref"]]["bypassed_by"],"fixture-person")
        self.assertNotIn("bypassed_by",restored["cases"][two["ref"]])
        self.assertFalse(self.gate("web")["accept"])
        self.assertFalse((peer/".loreactor/local/journal.sqlite3").exists())

    def test_T04_late_value_uses_new_identity_and_retains_previous_review(self):
        web=self.prepare()["web"]
        receipt=self.review(web,self.decide(web))
        complete=self.flush()
        self.git("switch","-qc",self.branch_name("late"),self.base_rev)
        late=self.add(self.rule("late","21"))
        self.git("switch","-qc",self.branch_name("receiver"),complete)
        combined=self.merge(late)
        self.register(combined)
        state=self.state()
        self.assertEqual(state["cases"][web["ref"]]["review"],receipt["review"])
        entries=[state["cases"][k] for k in state["blocking"] if state["cases"][k]["scope"]=="web"]
        again,=entries
        self.assertNotEqual(again["version"],web["version"])
        self.assertEqual(set(again["path"]),{receipt["revision"],"late"})
        self.assertEqual(again["last"]["rules"],["30"])
        self.assertFalse(self.gate("web")["implement"])
        with self.assertRaises(LoreactorError):
            self.review(again,web["ref"])

    def test_T01_equal_or_disjoint_changes_keep_both_without_new_vote(self):
        rows=self.prepare(True)
        self.assertFalse(self.state()["blocking"])
        self.assertTrue(self.gate("mobile")["accept"])
        self.assertEqual(set(rows["web"]["path"]), {"a","b"})
        self.assertFalse(rows["web"].get("decision"))
        count=len(self.work.frame()["operations"])
        self.register(self.merged)
        self.assertEqual(len(self.work.frame()["operations"]),count)


if __name__ == "__main__":
    unittest.main(verbosity=2)
