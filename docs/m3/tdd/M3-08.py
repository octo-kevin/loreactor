"""M3-08 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.workspace import Workspace, event
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError
import hashlib


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.specification")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.specification":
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

    def draft(self,key="d",error=None,**extra):
        data=dict(plan="p",task=key,red_green=[dict(id="T01",red="切换工作树后读到未提交变动",
                  green="第二树仅见提交前的 30 天")],acceptance=[dict(id="A01",condition="记录两个树的结果")],
                  outputs={"out-"+key:"预览原件"},links={"b":"../m2/b.md","c":"c.md"} if key=="d" else {})
        return self.cli("work","spec",data={**data,**extra},error=error)

    def use(self,key="a",rid="R07",rev="r",condition="展示"):
        return dict(plan="p",task=key,revision=rev,id=rid,scope="web",criterion=condition)

    def bind(self,op,commit,path="suite.py",role="test",uses=None,error=None,**extra):
        return self.cli("work","attach",data=dict(op=op,commit=commit,path=path,purpose=role,
            uses=uses or [self.use()],expect=self.work.frame()["version"],**extra),error=error)

    def test_T01_shape(self):
        self.accepted()
        generated=self.draft()
        source=generated["markdown"]
        self.assertIn("../m2/b.md",source)
        self.assertIn("不碰主分支",source)
        self.assertIn("out-b",source)
        def lint(raw,error):
            self.cli("work","lint-spec",data=dict(plan="p",task="d",markdown=raw),error=error)
        lint(source+"\n# b 另一个任务\n","SPEC_TASK")
        lint(source.replace("out-d","other"),"SPEC_OUTPUT")
        lint(source.replace("../m2/b.md","../m2/c.md"),"SPEC_INPUT")
        self.draft(error="SPEC_INPUT",links={"c":"c.md"})
        swapped=source.replace("out-b","TEMP").replace("out-c","out-b").replace("TEMP","out-c")
        lint(swapped,"SPEC_INPUT")

    def test_T01_unresolved_upstream_path(self):
        self.accepted()
        md=self.draft()["markdown"]
        self.put("specs/d.md",md)
        self.bind("bad-spec",self.commit(),"specs/d.md","sdd",[self.use("d")],error="SPEC_INPUT")

    def test_T02_red_and_green(self):
        self.accepted()
        row={"id":"T01","red":"失败输入","green":"观察结果"}
        for rows in [[row,row],[dict(row,red="")],[dict(row,green="")],[]]:
            self.draft(red_green=rows,error="SPEC_TDD")
        doc=self.draft()
        self.assertEqual(doc["state"],"pending")
        self.assertFalse(any(x["kind"]=="report" for x in self.work.book.all()))
        self.assertTrue((ROOT/"skills/loreactor-sdd/SKILL.md").is_file())

    def test_T03_same_path_revisions(self):
        self.accepted()
        self.put("suite.py","raise SystemExit(13)\n")
        one=self.commit()
        old=self.bind("test1",one)
        self.put("suite.py","raise SystemExit(15)\n")
        two=self.commit()
        newer=self.bind("test2",two)
        self.assertNotEqual(old["artifact"],newer["artifact"])
        docs=self.cli("work","artifacts",data={"task":"a"})
        self.assertEqual({x["commit"] for x in docs["links"]},{one,two})
        self.bind("stale",two,version=old["version_id"],error="ARTIFACT_CHANGED")
        self.assertEqual(self.git("show",one+":suite.py"),"raise SystemExit(13)")
        md=self.draft("a")["markdown"]
        self.put("other/a.md",md)
        bound=self.bind("sdd",self.commit(),"other/a.md","sdd")
        self.assertEqual(bound["sha256"],hashlib.sha256(md.encode()).hexdigest())

    def test_T04_shared_material(self):
        self.work.append([event("r2","revision",dict(id="R10",scope="web",status="confirmed",
                          criteria=["原树不变"]))],expect=self.work.frame()["version"])
        rows=self.fork()
        b=self.use("b","R10","r2","原树不变")
        rows[1]["criteria"].append({k:v for k,v in b.items() if k not in ("plan","task")})
        self.review(self.plan("p",rows))
        first=self.bind("audit","HEAD","spec.md","review",[self.use(),b])
        page=self.cli("work","artifacts",data={"id":"R10"})
        self.assertEqual(len(page["links"]),1)
        self.assertEqual(page["links"][0]["uses"],[b])
        self.assertEqual(first["artifact"],page["links"][0]["artifact"])
        self.assertEqual(len([r for r in self.work.book.all() if r["kind"]=="artifact"]),1)
        self.bind("bad","HEAD","spec.md","review",[dict(b,revision="r")],error="INVALID_USE")
        self.assertEqual(len([r for r in self.work.book.all() if r["kind"]=="revision"]),2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
