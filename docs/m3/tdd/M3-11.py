"""M3-11 offline behavior checks."""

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
            self.api = importlib.import_module("loreactor.issues")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.issues":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)

        self.work.append([event("r","revision",dict(id="R07",scope="web",target="view",status="confirmed",
                          rules=["预览"],criteria=["展示","隔离"]))],expect=self.work.frame()["version"])

    def unit(self,key,criterion="展示",inputs=None,stage="M3",**extra):
        return dict(dict(id=key,stage=stage,goal="完成"+criterion,
                    allow=[key+".py"],keep=["不碰主分支"],outputs=["out-"+key],
                    human=False,inputs=inputs or {},
                    criteria=[dict(id="R07",scope="web",revision="r",criterion=criterion)]),**extra)

    def stage(self,entry,exit,key="M3"):
        return dict(id=key,goal="预览",excludes=["共享配置"],entry=entry,exit=exit,
                    outputs=["out-"+i for i in exit])

    def plan(self,op,tasks,stages=None,error=None,**extra):
        stages=stages or [self.stage([tasks[0]["id"]],[tasks[-1]["id"]])]
        return self.cli("work","plan",data=dict(op=op,batch="B",expect=self.work.frame()["version"],
            tasks=tasks,milestones=stages,**extra),error=error)

    def review(self,p,op="yes",approve=None,rework=None,error=None,**extra):
        return self.cli("work","plan-review",data=dict(
            dict(expect=self.work.frame()["version"],op=op,plan=p["op"],plan_version=p["plan_version"],
                 actor="owner",reply="保留共享配置",at="2026-12-27T15:09:00+08:00",
                 approve=list(p["tasks"]) if approve is None else approve,rework=rework or []),
            **extra),error=error)

    def fork(self):
        return [self.unit("a"),self.unit("b",inputs={"a":["out-a"]}),
                self.unit("c","隔离",{"a":["out-a"]}),
                self.unit("d",inputs={"b":["out-b"],"c":["out-c"]})]

    def accepted(self):
        return self.review(self.plan("p",self.fork()))


    def issue(self,key="I01",op="one",error=None,**extra):
        body=dict(op=op,issue=key,expect=self.work.frame()["version"],at="2026-12-27T17:00:00+08:00",
            actor="reviewer",found="M3",owner="M2",version="commit-01",plan="p",tasks=["b"],id="R07",
            scope="web",severity="defect",breach=True,reproduce="读取旧依据",impact="结果引用旧条件",
            evidence="report#case-1",status="open",frequency="repeated",cost="medium",next="复核检索")
        return self.cli("work","issue",data={**body,**extra},error=error)

    def listing(self):
        return self.cli("work","issues",data={"batch":"B"})["issues"]

    def test_T01_owner_and_discovery(self):
        p=self.accepted()
        r=self.issue(found="M2",owner="M1.6",reproduce="片段标识错配",severity="structural")
        self.assertEqual(r["found"],"M2")
        self.assertEqual(r["owner"],"M1.6")
        self.assertEqual(r["affected"],["b","d"])
        self.assertEqual(p["plan_version"],self.cli("work","plan-status",data={"op":"p"})["plan_version"])

    def test_T02_no_deferral_of_failure(self):
        self.accepted()
        self.issue()
        self.issue(op="hide",prior="one",severity="improvement",breach=False,status="deferred",
                   error="UNRESOLVED_FAILURE")
        self.assertFalse(self.cli("work","resume",data={"id":"R07","scope":"web"})["allowed"]["accept"])
        self.assertEqual(self.listing()[0]["affected"],["b"])
        self.issue(op="early",prior="one",status="resolved",fix="patch",error="INCOMPLETE_REVIEW")
        self.issue(op="fixed",prior="one",status="resolved",fix="patch",reviews={"b":"重新核对"})
        self.assertTrue(self.cli("work","resume",data={"id":"R07","scope":"web"})["allowed"]["accept"])
        self.assertFalse(self.listing()[0]["blocking"])

    def test_T03_defer_without_replan(self):
        self.accepted()
        self.issue(status="deferred",severity="improvement",breach=False,impact="只是附加提示")
        self.assertFalse(self.listing()[0]["blocking"])
        self.assertEqual(len([r for r in self.work.book.all() if r["kind"]=="plan"]),1)
        self.assertTrue(self.cli("work","resume",data={"id":"R07","scope":"web"})["allowed"]["accept"])

    def test_T04_rerank_with_new_evidence(self):
        self.accepted()
        first=self.issue(severity="improvement",breach=False,status="deferred")
        self.issue("I02","local")
        self.assertEqual(self.listing()[0]["issue"],"I02")
        changed=self.issue(op="reassess",prior="one",found="M4",severity="structural",
                           evidence="合并复现",impact="汇合结果已失效",dissent="原判断仅为展示问题")
        top=self.listing()[0]
        self.assertEqual(top["issue"],"I01")
        self.assertLess(top["priority"],first["priority"])
        self.assertEqual(top["affected"],["b","d"])
        self.assertEqual([x["found"] for x in top["history"]],["M3","M4"])
        self.assertEqual(top["history"][1]["dissent"],"原判断仅为展示问题")
        self.assertIn("cost",top["rationale"])
        self.assertTrue(changed["blocking"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
