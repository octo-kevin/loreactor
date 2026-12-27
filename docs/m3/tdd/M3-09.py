"""M3-09 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.workspace import Workspace, event
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError
from loreactor.specification import spec, parse_spec


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.gate")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.gate":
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

    def graph(self):
        rows=self.fork()
        rows[1]["inputs"]={}
        rows[2]["inputs"]={"a":["out-a"]}
        self.review(self.plan("p",rows,[self.stage(["a","b"],["d"])]))
        for task in rows:
            key=task["id"]
            payload=dict(plan="p",task=key,red_green=[dict(id="T01",red="wrong result",green="exact")],
                         acceptance=[dict(id="A01",condition="verify")],outputs={"out-"+key:"resource"},
                         links={p:p+".md" for p in task["inputs"]})
            self.put(f"specs/{key}.md",spec(self.work,payload)["markdown"])
        self.put("tests/a.py","raise AssertionError('never execute this attachment')")
        self.head=self.commit()

    def prepare(self,key,op=None,error=None):
        payload=dict(plan="p",task=key,path=f"specs/{key}.md",op=op or "prep-"+key,
                     expect=self.work.frame()["version"],at="2026-12-27T16:01:00+08:00")
        return self.cli("work","prepare",data=payload,error=error)

    def light(self,prep,stage,op=None):
        code=0 if stage=="green" else 1
        return self.api.observe(self.work,dict(expect=self.work.frame()["version"],op=op or stage+prep["op"],
            preparation=prep["op"],revision=self.head,phase=stage,command="fixture "+prep["task"],
            exit=code,observed="runtime failure" if code else "all good",
            tests={} if stage=="environment" else {"T01":"fail" if code else "pass"},
            at="2026-12-27T16:02:00+08:00" if code else "2026-12-27T16:03:00+08:00"))

    def report(self,p):
        return dict(task=p["task"],spec=p["spec"],inputs=p["inputs"],command="fixture "+p["task"],
            revision=self.head,tdd={"T01":dict(status="green",evidence="successful observation")},
            acceptance={"A01":dict(status="passed",evidence="isolated")},
            reviewer_type="tool",reviewer="suite",verdict="accepted",
            handoff=dict(result="ok",outputs={"out-"+p["task"]:"resource"},limits=["offline"]))

    def submit(self,prep,report,op,observation=None,error=None):
        return self.cli("work","report",data=dict(op=op,preparation=prep["op"],
            observation=observation or "green"+prep["op"],expect=self.work.frame()["version"],
            report=report,at="2026-12-27T16:04:00+08:00"),error=error)

    def pass_task(self,key,tag=""):
        p=self.prepare(key,"prep"+tag+key)
        self.light(p,"red")
        self.light(p,"green")
        self.assertEqual(self.submit(p,self.report(p),"pass"+tag+key)["status"],"DONE")
        return p

    def status(self,key):
        return self.cli("work","gate",data=dict(plan="p",task=key))

    def test_T01_fork_blocks_without_handoff(self):
        self.graph()
        self.pass_task("a")
        self.pass_task("c")
        p=self.prepare("b")
        self.light(p,"red")
        self.light(p,"green")
        report=self.report(p)
        report["acceptance"]["A01"]=dict(status="pending",evidence="")
        report["verdict"]="pending"
        self.assertEqual(self.submit(p,report,"pending")["status"],"GREEN")
        blocked=self.prepare("d",error="TASK_BLOCKED")
        self.assertNotIn("upstream",blocked)
        self.assertEqual(self.submit(p,self.report(p),"release")["status"],"DONE")
        ready=self.prepare("d")
        self.assertEqual(set(ready["upstream"]),{"b","c"})
        self.assertEqual(ready["upstream"]["b"]["outputs"],{"out-b":"resource"})
        self.assertEqual(ready["upstream"]["c"]["limits"],["offline"])

    def test_T02_optimistic_report(self):
        self.graph()
        p=self.prepare("a")
        self.assertEqual(self.light(p,"environment")["status"],"ENVIRONMENT")
        self.assertEqual(self.light(p,"red")["status"],"RED")
        self.light(p,"green")
        from loreactor.delivery import evaluate
        decl=parse_spec((self.repo/"specs/a.md").read_bytes(),"a")
        for k,v in [("status","skipped"),("status","pending"),("status","red"),("evidence","")]:
            report=self.report(p)
            report["tdd"]["T01"][k]=v
            check=evaluate(decl,{},report)
            self.assertNotEqual(check["status"],"DONE")
            self.assertIn("T01",str(check["reasons"]))
        report=self.report(p)
        report["handoff"]["outputs"]["out-a"]=""
        check=self.submit(p,report,"invalid")
        self.assertNotEqual(check["status"],"DONE")
        self.assertIn("out-a",str(check["reasons"]))
        report=self.report(p)
        report["acceptance"]["A01"]["status"]="failed"
        self.assertEqual(self.submit(p,report,"failure")["status"],"REJECTED")

    def test_T03_review_and_input_version(self):
        self.graph()
        p=self.prepare("a")
        from loreactor.delivery import evaluate
        decl=parse_spec((self.repo/"specs/a.md").read_bytes(),"a")
        report=self.report(p)
        self.assertEqual(evaluate(decl,{},report)["status"],"DONE")
        subjective=dict(decl,human=True)
        for role in ("tool","delegated_agent"):
            report["reviewer_type"]=role
            self.assertNotEqual(evaluate(subjective,{},report)["status"],"DONE")
        report["reviewer_type"]="human"
        self.assertNotEqual(evaluate(decl,{},dict(report,inputs={"x":"wrong"}))["status"],"DONE")
        self.assertEqual(evaluate(subjective,{},report)["status"],"DONE")

    def test_T04_only_descendants_change(self):
        self.graph()
        first=self.pass_task("a")
        self.pass_task("b")
        self.pass_task("c")
        self.pass_task("d")
        new=self.report(first)
        new["handoff"]["result"]="rechecked"
        self.submit(first,new,"replacement")
        self.assertEqual(self.status("b")["status"],"DONE")
        for k in ("c","d"):
            self.assertEqual(self.status(k)["status"],"STALE")
        self.pass_task("c","new")
        self.pass_task("d","new")
        self.assertEqual(self.status("d")["status"],"DONE")
        self.put("specs/a.md",(self.repo/"specs/a.md").read_text()+"\n")
        self.commit()
        self.assertEqual(self.status("b")["status"],"DONE")
        self.assertEqual(self.status("d")["status"],"STALE")
        self.assertIn("passa",self.work.frame()["operations"])

    def test_T05_real_observation_required(self):
        self.graph()
        p=self.pass_task("a")
        q=self.prepare("c")
        self.submit(q,self.report(q),"borrowed","green"+p["op"],error="OBSERVATION_MISMATCH")
        self.light(q,"red")
        self.light(q,"green")
        report=self.report(q)
        report["revision"]="other"
        self.assertNotEqual(self.submit(q,report,"wrong")["status"],"DONE")
        self.assertEqual(self.submit(q,self.report(q),"actual")["status"],"DONE")
        self.assertFalse((self.repo/"tests/__pycache__").exists())

    def test_T03_mismatched_role_must_not_bypass_review(self):
        self.graph()
        p=self.prepare("a")
        self.light(p,"red")
        self.light(p,"green")
        check=self.api.submit(self.work,dict(expect=self.work.frame()["version"],op="downgrade",
            preparation=p["op"],observation="green"+p["op"],report=self.report(p),
            review="yes",at="2026-12-27T16:05:00+08:00"))
        self.assertNotEqual(check["status"],"DONE")

    def test_T04_external_review_is_a_required_input(self):
        import hashlib
        import json
        upstream=ROOT/"docs/m3"
        report=(upstream/"reports/M3-06.json").read_bytes()
        digest=hashlib.sha256(report).hexdigest()
        grant=json.loads(report)["mandate"]
        for name in ("specs/M3-06.md","reports/M3-06.json","reviews/M3-06.json",
                     "mandates/"+grant+".json"):
            self.put("m3/"+name,(upstream/name).read_bytes())
        self.review(self.plan("p",[self.unit("a",inputs={"M3-06":["plan"]})],
                    external={"M3-06":dict(outputs=["plan"],report=digest)}))
        payload=dict(plan="p",task="a",red_green=[dict(id="T01",red="wrong result",green="exact")],
                     acceptance=[dict(id="A01",condition="verify")],outputs={"out-a":"resource"},
                     links={"M3-06":"../m3/specs/M3-06.md"})
        self.put("specs/a.md",spec(self.work,payload)["markdown"])
        self.head=self.commit()
        self.pass_task("a")
        self.put("m3/reviews/M3-06.json","{}\n")
        self.commit()
        self.assertEqual(self.status("a")["status"],"STALE")


if __name__ == "__main__":
    unittest.main(verbosity=2)
