"""M3-10 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.workspace import Workspace, event
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.outcomes")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.outcomes":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)

    def rev(self,op="r",rid="R07",criteria=None,parents=None,**extra):
        self.work.append([event(op,"revision",dict(id=rid,target=rid,scope="web",status="confirmed",
            rules=["只读"],criteria=criteria or ["范围","提示"],parents=parents or [],**extra))],
            expect=self.work.frame()["version"])

    def rule(self,key="period",criterion="范围",revision="r",rid="R07",subjective=False):
        return self.api.criterion(self.work,dict(op=key,expect=self.work.frame()["version"],id=rid,
            scope="web",revision=revision,criterion=criterion,actor="owner",basis="审阅后的验收约定",
            at="2026-12-27T16:00:00+08:00",mode="subjective" if subjective else "objective",
            **({} if subjective else {"expected":7})))

    def deliver(self,op="day",rule="period",subjective=False,error=None,**extra):
        data=dict(op=op,expect=self.work.frame()["version"],rule=rule,product="edition-2",
                  environment="固定日期",observed="对照示例",proof="results/"+op,
                  actor="owner" if subjective else "test-runner",role="human" if subjective else "tool",
                  at="2026-12-27T16:03:00+08:00",**({"verdict":"passed"} if subjective else {"actual":7}))
        return self.cli("work","outcome",data={**data,**extra},error=error)

    def overview(self,**extra):
        return self.cli("work","outcomes",data={"scope":"web",**extra})

    def entry(self,key="R07"):
        return self.overview(id=key)["requirements"][key]

    def test_T01_pending_subjective(self):
        self.rev()
        self.rule()
        self.rule("word","提示",subjective=True)
        self.deliver()
        self.deliver("guess","word",True,role="tool",error="REVIEW_REQUIRED")
        item=self.entry()
        self.assertEqual([r["status"] for r in item["conditions"]],["passed","pending"])
        self.assertEqual(item["status"],"pending")
        self.assertEqual(item["conditions"][0]["observations"][0]["proof"],"results/day")

    def test_T02_task_done_not_product_done(self):
        self.rev(criteria=["展示"])
        self.rev("child","R08",["隔离"],parents=["R07"])
        self.work.append([event("done","task",dict(id="R08",target="view",scope="web",status="done"))],
                         expect=self.work.frame()["version"])
        self.rule(criterion="展示")
        self.deliver()
        page=self.overview()
        self.assertEqual(page["status"],"pending")
        self.assertEqual(page["requirements"]["R07"]["children"],["R08"])
        self.assertEqual(page["requirements"]["R07"]["status"],"pending")
        self.assertEqual(page["requirements"]["R08"]["conditions"][0]["criterion"],"隔离")

    def test_T03_supersede_retest(self):
        self.rev(criteria=["范围"])
        self.rule()
        self.deliver()
        self.rev("new",criteria=["范围"],supersedes=["r"])
        self.assertEqual(self.entry()["status"],"pending")
        self.rule("newrule",revision="new")
        self.deliver("stale","newrule",reuse="day#evidence",error="RECHECK_REQUIRED")
        self.deliver("fail","newrule",actual=14)
        self.assertEqual(self.entry()["status"],"failed")
        self.deliver("retry","newrule",prior="fail")
        self.assertEqual(self.entry()["status"],"passed")
        self.deliver("again","newrule",actual=30,prior="retry")
        c=self.entry()["conditions"][0]
        self.assertEqual(c["status"],"failed")
        self.assertEqual(len(c["observations"]),3)
        self.assertEqual(self.cli("query","effective","R07")["effective"][0]["missing"],["范围"])
        self.assertEqual(self.cli("work","get",data={"op":"day"})["content"]["status"],"passed")

    def test_T04_document_only(self):
        self.rev(criteria=["示例清楚"])
        self.rule("doc","示例清楚",subjective=True)
        self.assertEqual(self.entry()["status"],"pending")
        self.deliver("typo","doc",True,actor=" ",error="INVALID_OUTCOME")
        self.deliver("opinion","doc",True,product="glossary-2",proof="terms.md#uses")
        self.assertEqual(self.entry()["status"],"passed")
        self.assertNotIn("task",[r["kind"] for r in self.work.book.all()])

    def test_T03_implicit_reuse_of_one_proof(self):
        self.rev(criteria=["范围"])
        self.rule()
        self.deliver()
        self.rev("new",criteria=["范围"],supersedes=["r"])
        self.rule("v2",revision="new")
        self.deliver("implicit","v2",proof="results/day",error="RECHECK_REQUIRED")
        checks=self.cli("work","assess",data=dict(op="assess",expect=self.work.frame()["version"],
            before="r",after="new",reason="确认区间不变",id="R07",scope="web"))["checks"]
        item=next(c for c in checks if c["subject"]=="day#evidence")
        self.cli("work","resolve",data=dict(op="review",expect=self.work.frame()["version"],check=item["ref"],
            version=item["version"],scope="web",actor="reviewer",proof="已核对同一时间区间",decision="reuse"))
        out=self.deliver("copy","v2",reuse="day#evidence",clearance="review",proof="results/day")
        self.assertEqual(out["status"],"passed")
        self.assertIn("review",self.work.frame()["operations"]["copy"]["refs"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
