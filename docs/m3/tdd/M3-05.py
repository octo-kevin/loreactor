"""M3-05 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.workspace import Workspace, event
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError
from loreactor.context import context


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.recheck")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.recheck":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)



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

    def add(self,op,kind,refs=(),**fields):
        self.work.append([event(op,kind,fields,refs=refs)],expect=self.work.frame()["version"])

    def assess(self,before,after,op="scan",error=None,**extra):
        return self.cli("work","assess",error=error,data=dict(
            dict(op=op,id="R04",scope="web",expect=self.work.frame()["version"],
                 before=before,after=after,reason="核对实际适用范围"),**extra))

    def clear(self,r,op,action="reuse",error=None,**extra):
        return self.cli("work","resolve",error=error,data=dict(
            dict(op=op,check=r["ref"],version=r["version"],scope=r["scope"],expect=self.work.frame()["version"],
                 actor="reviewer",proof="原件和新条件逐条核对",decision=action),**extra))

    def test_T01_relocate_and_propagate(self):
        for key,pos,cond in [("k1",3,"含周末"),("k2",7,"含周末"),("k3",7,"只算工作日")]:
            self.add(key,"knowledge",position=pos,claim="一周",scope="web",conditions=cond)
        self.add("basis","analysis",["k1"],id="R04",scope="web")
        self.add("job","task",["basis"],id="R04",scope="web",target="total")
        self.add("proof","evidence",["job"],id="R04",scope="web",criterion="天数")
        self.add("unrelated","task",["k1"],id="R05",scope="mobile")
        moved=self.assess("k1","k2",mode="relocate",location="第 7 行")
        self.assertEqual(moved["checks"],[])
        self.assertEqual(moved["relocated"],["basis"])
        self.assess("k1","k3","unsafe",mode="relocate",location="7",error="VALUE_CHANGED")
        second=self.assess("k1","k3","review")
        self.assertEqual({x["subject"] for x in second["checks"]},{"basis","job","proof"})
        self.assertIn(["k1","basis","job","proof"],[x["path"] for x in second["checks"]])
        chained=self.assess("k2","k3","from-new-position")
        self.assertIn(["k2","k1","basis","job","proof"],[x["path"] for x in chained["checks"]])

    def test_T02_implementation_pinned(self):
        self.add("v7","revision",id="R07",target="days",scope="web",status="confirmed",rules=["7"],criteria=["跨度"])
        self.add("run","task",["v7"],id="R07",scope="web",status="started",target="days",revision="v7")
        self.add("old-result","evidence",["run","v7"],id="R07",scope="web",criterion="跨度",
                 status="verified",proof="7 days",revision="v7")
        self.add("v14","revision",id="R07",target="days",scope="web",status="confirmed",rules=["14"],
                 criteria=["跨度"],supersedes=["v7"])
        r=self.assess("v7","v14",id="R07")
        self.assertTrue(r["followup"])
        self.assertEqual(self.work.frame()["operations"]["run"]["content"]["revision"],"v7")
        for i,check in enumerate(r["checks"]):
            self.clear(check,"check"+str(i),"invalidate")
        current=context(self.work.frame(),"R07",scope="web")
        self.assertEqual(current["facts"][0]["missing"],["跨度"])
        self.assertTrue(current["allowed"]["implement"],current["reasons"])
        self.assertNotIn("recheck",[x["kind"] for x in current["active"]])
        self.assertIn("followup",[x["kind"] for x in current["active"]])
        self.assertEqual(self.work.frame()["operations"]["old-result"]["content"]["revision"],"v7")

    def test_T03_exact_clearance(self):
        self.add("before","knowledge",scope="web",claim="N")
        self.add("after","knowledge",scope="web",claim="N+1")
        self.add("report","artifact",["before"],uses=[
            dict(id="R04",scope="web",criterion="周期"),dict(id="R04",scope="web",criterion="首日"),
            dict(id="R08",scope="ios",criterion="布局")])
        rows=self.assess("before","after")["checks"]
        self.assertEqual({r["criterion"] for r in rows},{"周期","首日"})
        self.clear(rows[0],"wrong",version="bad",error="VERSION_MISMATCH")
        self.clear(rows[0],"wrong",scope="ios",error="VERSION_MISMATCH")
        self.clear(rows[0],"clear")
        self.clear(rows[0],"duplicate",error="ALREADY_REVIEWED")
        result=self.cli("work","rechecks",data={"id":"R04"})
        self.assertEqual([r["ref"] for r in result["pending"]],[rows[1]["ref"]])
        self.assertEqual(self.cli("work","rechecks",data={"id":"R08"})["pending"],[])

    def test_T04_new_skill_is_not_a_decision(self):
        self.add("old-rule","knowledge",claim="甲",rule="1",scope="web")
        self.add("new-rule","knowledge",claim="乙",status="parsed",rule="2",scope="web")
        self.add("adopted","revision",["old-rule"],id="R04",target="period",status="confirmed",scope="web",rules=["甲"])
        r=self.assess("old-rule","new-rule")
        self.assertEqual(r["basis"]["old"]["rule"],"1")
        self.assertIn("claim",r["fields"])
        c=r["checks"][0]
        self.clear(c,"unsafe","change",error="DECISION_REQUIRED")
        self.assertFalse(context(self.work.frame(),"R04",scope="web")["allowed"]["implement"])
        self.assertEqual(self.cli("query","effective","R04")["effective"][0]["rules"],["甲"])
        p=self.proposal("p",[self.item(value="乙")],sources=["new-rule"])
        decision=self.decide(p)["revisions"]["days"]
        self.clear(c,"approved","change",revision=decision)
        self.assertEqual(self.cli("work","rechecks",data={"id":"R04"})["pending"],[])
        self.assertEqual(self.cli("query","effective","R04")["effective"][0]["rules"],["乙"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
