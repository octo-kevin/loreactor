"""M3-06 offline behavior checks."""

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
            self.api = importlib.import_module("loreactor.planning")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.planning":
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

    def test_T01_review_is_versioned(self):
        task=self.unit("a")
        first=self.plan("one",[task])
        self.assertFalse(first["tasks"]["a"]["ready"])
        self.review(first,"refused",[],["a"])
        self.review(first,error="NEEDS_REVISION")
        task["keep"].append("共享配置")
        second=self.plan("two",[task],prior="one")
        self.review(second,error="VERSION_MISMATCH",plan_version=first["plan_version"])
        result=self.review(second)
        self.assertTrue(result["tasks"]["a"]["ready"])
        self.assertNotIn("mandate",[r["kind"] for r in self.work.book.all()])

    def test_T02_one_requirement(self):
        out=self.accepted()
        self.assertEqual(len(out["tasks"]),4)
        self.assertEqual(out["uncovered"],[])
        self.assertEqual({c["revision"] for t in out["tasks"].values() for c in t["criteria"]},{"r"})
        self.assertEqual(len([r for r in self.work.book.all() if r["kind"]=="revision"]),1)
        self.assertTrue((ROOT/"skills/loreactor-plan/SKILL.md").is_file())
        invalid=self.unit("x",criterion="合并")
        self.plan("other",[invalid],prior="p",error="UNKNOWN_CRITERION")

    def test_T03_paths_and_resources(self):
        a,b=self.unit("a"),self.unit("b",inputs={"a":["bad"]})
        self.plan("missing",[a,b],error="MISSING_OUTPUT")
        b["inputs"]={"absent":["o"]}
        self.plan("absent",[a,b],error="UNKNOWN_TASK")
        b["inputs"]={"a":["out-a"]}
        a["inputs"]={"b":["out-b"]}
        self.plan("cycle",[a,b],error="PLAN_CYCLE")
        a["inputs"]={}
        c=self.unit("c",inputs={"a":["out-a"]},stage="M4")
        stages=[self.stage(["a"],["b"]),self.stage(["c"],["c"],"M4")]
        self.plan("skip",[a,b,c],stages,error="INVALID_HANDOFF")
        c["inputs"]={"b":["out-b"]}
        self.assertEqual(self.plan("linked",[a,b,c],stages)["order"],["a","b","c"])

    def test_T04_inherit_only_unchanged(self):
        first=self.accepted()
        rows=self.fork()
        rows[1]["allow"].append("another.py")
        revised=self.plan("changed",rows,prior="p")
        self.assertEqual({k for k,v in revised["tasks"].items() if v["ready"]},{"a","c"})
        self.assertNotEqual(first["tasks"]["d"]["task_version"],revised["tasks"]["d"]["task_version"])
        self.assertEqual(revised["tasks"]["c"]["review"],"yes")
        self.review(first,"mistake",error="PLAN_REPLACED")
        self.assertTrue(all(x["ready"] for x in self.review(revised,"two",["b","d"])["tasks"].values()))
        self.work.append([event("new","revision",dict(id="R07",scope="web",target="view",
            status="confirmed",supersedes=["r"]))],expect=self.work.frame()["version"])
        old=self.cli("work","plan-status",data={"op":"changed"})
        self.assertFalse(any(x["ready"] for x in old["tasks"].values()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
