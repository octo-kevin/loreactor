"""M3-13 offline behavior checks."""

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
            self.api = importlib.import_module("loreactor.preview")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.preview":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)

        version=self.work.frame()["version"]
        self.work.append([event("old","revision",dict(id="R04",target="period",scope="web",
                          status="confirmed",rules=["30 天"],criteria=["周期"]))],expect=version)
        self.text="先看一周，手机别动，也许能导出"
        self.collect("words",self.text)

    def collect(self,key,raw):
        return self.cli("work","collect",data=dict(expect=self.work.frame()["version"],op=key,
            locator="message/"+key,origin="chat",text=raw,at="2026-12-27T15:00:00+08:00",
            purpose="问用户",context="报表"))

    def item(self,key="days",value="7 天",**extra):
        return dict(dict(key=key,id="R04",scope="web",target="period",after={"rules":[value]},
                         keep=["手选不变"],impact="日期筛选",reason="减少页面内容"),**extra)

    def proposal(self,op,items,**extra):
        data=dict(op=op,expect=self.work.frame()["version"],change="change1",sources=["words"],
                  goal="减少首屏范围",summary="当前 30 天比较长",constraints=["手机不变"],
                  questions=[],ideas=[],items=items)
        data.update(extra)
        return self.cli("work","propose",data=data)

    def answer(self,p,op="ok",actions=None,**extra):
        if actions is None:
            actions={i["key"]:"confirm" for i in p["items"]}
        rows=[dict(key=i["key"],version=i["version"],action=actions[i["key"]],exceptions=[])
              for i in p["items"] if i["key"] in actions]
        return dict(dict(expect=self.work.frame()["version"],op=op,proposal=p["op"],
                         proposal_version=p["proposal_version"],choices=rows,kind="requirement",
                         actor="owner",reply="本次按展示的逐项决定执行",
                         at="2026-12-27T15:08:00+08:00"),**extra)

    def decide(self,p,op="ok",actions=None,error=None,**extra):
        return self.cli("work","decide",data=self.answer(p,op,actions,**extra),error=error)

    def pair(self):
        self.work.seal()
        self.commit()
        self.other = self.base / "other"
        self.git("worktree", "add", "-q", "-b", self.branch_name("other"), str(self.other))
        self.decide(self.proposal("one", [self.item()]))
        return self.cli("query", "preview", "R04", "--scope", "web")

    def test_T01_restart_keeps_local_values_isolated(self):
        view = self.pair()
        restarted = self.cli("query", "preview", "R04", "--scope", "web", "--expect", view["version"])
        self.assertEqual(view, restarted)
        self.assertEqual(view["current"][0]["rules"], ["7 天"])
        self.assertTrue(view["current"][0]["uncommitted"])
        self.assertEqual(view["current"][0]["missing"], ["周期"])
        self.assertIn("ok#days", view["local"])
        self.assertEqual(view["branch"], self.branch)
        peer = self.cli("query", "preview", "R04", "--scope", "web", repo=self.other)
        self.assertEqual(peer["current"][0]["rules"], ["30 天"])
        self.assertFalse(peer["current"][0]["uncommitted"])
        self.assertEqual(peer["commit"], view["commit"])
        self.assertFalse((self.other / ".loreactor" / "local").exists())
        self.cli("query", "preview", "R04", "--ref", "HEAD", error="CURRENT_TREE_ONLY")

    def test_T02_pending_has_origin_but_no_authority(self):
        self.pair()
        self.collect("maybe", "是否试试 14 天")
        self.proposal("two", [self.item(value="14 天")], sources=["maybe"], change="adjust")
        view = self.cli("query", "preview", "R04", "--scope", "web")
        self.assertEqual(view["current"][0]["rules"], ["7 天"])
        self.assertEqual([i["op"] for i in view["pending"]], ["two#days"])
        self.assertEqual(view["pending"][0]["after"]["rules"], ["14 天"])
        self.assertEqual(view["pending"][0]["sources"], ["maybe"])
        self.assertIn("14 天", view["reading"])
        self.assertIn("待确认", view["reading"])
        self.assertNotIn("two#days", [i["ref"] for i in view["current"]])

    def test_T03_dispute_lists_common_basis_and_blocked_actions(self):
        self.pair()
        self.work.append([event("nine","revision",dict(id="R04",target="period",scope="web",
                              rules=["9 天"],supersedes=["old"],status="confirmed")),
                           event("limit","task",dict(id="R04",target="page",scope="web",status="planned",
                                 boundary=dict(allow=["首页"],keep=["移动端"])))],
                         expect=self.work.frame()["version"])
        before = (self.git("show-ref"), self.git("status","--porcelain",repo=self.other),
                  self.work.status())
        view = self.cli("query", "preview", "R04", "--scope", "web")
        self.assertEqual(view["current"], [])
        self.assertEqual(view["last_trusted"][0]["rules"], ["30 天"])
        self.assertFalse(view["allowed"]["implement"])
        self.assertIn("DISPUTE", [r["code"] for r in view["reasons"]])
        self.assertIn("30 天",view["reading"])
        self.assertEqual(view["boundaries"][0]["boundary"]["keep"], ["移动端"])
        self.assertEqual(set(view["disputes"][0]["heads"]), {"nine","ok#days"})
        self.assertEqual(before,(self.git("show-ref"), self.git("status","--porcelain",repo=self.other),
                                self.work.status()))

    def test_T04_rehearsal_exposes_each_missing_link(self):
        case = dict(task="P", plan=dict(approve=["P"],plan_version="v"),
                    prepare=dict(task="P",plan_version="v",status="READY",op="prep"),
                    red=dict(preparation="prep",phase="red",revision="first",tests={"T01":"fail"},exit=1),
                    green=dict(preparation="prep",phase="green",revision="next",tests={"T01":"pass"},exit=0),
                    isolation=dict(trees=["left","right"],before="unchanged",after="unchanged",different=True))
        self.assertEqual(self.api.rehearsal(case), [])
        self.assertEqual(self.api.rehearsal(dict(task="P",green=case["green"])),
                         ["plan","prepare","red","isolation"])
        for field in ("plan","prepare","red","green","isolation"):
            with self.subTest(field=field):
                self.assertIn(field,self.api.rehearsal(dict(case,**{field:{}})))
        broken = dict(case, plan={"approve":["Q"]}, red=dict(case["red"],exit=0),
                      isolation=dict(case["isolation"],trees=["right","right"]))
        self.assertTrue({"plan","red","isolation"} <= set(self.api.rehearsal(broken)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
