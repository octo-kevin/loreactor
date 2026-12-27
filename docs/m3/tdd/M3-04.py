"""M3-04 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.workspace import Workspace, event
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError
from unittest.mock import patch


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.revision")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.revision":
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

    def test_T01_pin_and_except(self):
        p=self.proposal("first",[self.item()])
        self.decide(p,"parsed",kind="interpretation")
        self.assertEqual(self.cli("query","effective","R04")["effective"][0]["ref"],"old")
        page=self.proposal("second",[self.item(value="14 天"),self.item("notice",target="label")],
                           prior="first")
        self.decide(p,error="PROPOSAL_REPLACED")
        self.decide(page,error="VERSION_MISMATCH",proposal_version=p["proposal_version"])
        data=self.answer(page,actions={"days":"confirm","notice":"reject"},reply="除提示文字外都采纳")
        data["choices"][1]["exceptions"]=["不要加提示"]
        data["choices"][0]["version"]=p["items"][0]["version"]
        self.cli("work","decide",data=data,error="VERSION_MISMATCH")
        data["choices"][0]["version"]=page["items"][0]["version"]
        answer=self.cli("work","decide",data=data)
        self.assertEqual(set(answer["revisions"]),{"days"})
        self.assertEqual(self.cli("work","get",data={"op":answer["decisions"]["notice"]})
                         ["content"]["exceptions"],["不要加提示"])
        self.decide(page,"again",error="ALREADY_DECIDED")

    def test_T02_correct_retire(self):
        latest="old"
        for op,value,action in [("a","7 天","confirm"),("b","30 天","correct"),("c","30 天","retire")]:
            p=self.proposal(op,[self.item(value=value)])
            receipt=self.decide(p,op+"ok",{"days":action})
            rev=receipt["revisions"]["days"]
            row=self.cli("work","get",data={"op":rev})
            self.assertEqual(row["content"]["supersedes"],[latest])
            self.assertIn(receipt["decisions"]["days"],row["refs"])
            latest=rev
        state=self.cli("query","effective","R04")
        self.assertFalse(state["effective"])
        self.assertEqual({r["ref"] for r in state["inactive"]},{"old","aok#days","bok#days","cok#days"})
        self.assertEqual(self.cli("work","get",data={"op":"bok#days"})["content"]["rules"],["30 天"])

    def test_T03_structural_review(self):
        p=self.proposal("ask",[self.item()],questions=["隔离范围？"])
        self.collect("clarified","请拆分并保留隔离条件")
        self.cli("work","clarify",data=dict(expect=self.work.frame()["version"],op="scope",
                 proposal="ask",source="clarified",key="days",reason="要求拆分"))
        children=[self.item("parent",group="all"),
                  self.item("child",id="R20",target="R20",group="all",
                            after=dict(parents=["R04"],criteria=["周期"]))]
        q=self.proposal("silent",children)
        self.decide(q,error="STRUCTURE_REQUIRED")
        shape=dict(kind="split",trigger="requested",clarification="scope",origins=["parent"],
                   destinations=["child"],routes={"parent":{}})
        def offer(key):
            return self.proposal(key,children,structure=shape,sources=["words","clarified"])
        self.decide(offer("missing"),error="UNROUTED_CONDITION",approve_structure=True)
        shape["routes"]["parent"]={"周期":["child"]}
        children[0]["after"]["parents"]=["R20"]
        self.decide(offer("cycle"),error="CONTAINMENT_CYCLE",approve_structure=True)
        del children[0]["after"]["parents"]
        valid=offer("split")
        self.decide(valid,error="STRUCTURE_REVIEW_REQUIRED")
        self.assertFalse(self.cli("query","effective","R20")["effective"])
        self.decide(valid,approve_structure=True)
        self.assertEqual(self.cli("query","effective","R20")["effective"][0]["parents"],["R04"])

    def test_T04_atomic_and_stale(self):
        p=self.proposal("both",[self.item(group="pair"),self.item("label",target="label",group="pair"),
                                self.item("free",target="free")])
        self.decide(p,actions={"days":"confirm"},error="PARTIAL_GROUP")
        self.decide(p,"freeok",{"free":"confirm"})
        data=self.answer(p,actions={"days":"confirm","label":"confirm"})
        before=self.work.frame()["version"]
        from loreactor.workspace import insert
        written=[]
        def sometimes(db,row):
            if written:
                raise OSError("disk")
            written.append(row["op_id"])
            return insert(db,row)
        with patch("loreactor.workspace.insert",side_effect=sometimes),self.assertRaises(OSError):
            self.api.decide(self.work,data)
        self.assertEqual(before,self.work.frame()["version"])
        self.decide(self.proposal("other",[self.item(value="60 天")]),"new")
        self.decide(p,actions={"days":"confirm","label":"confirm"},error="BASE_CHANGED")
        self.assertNotIn("ok#label",self.work.frame()["operations"])
        self.assertIn("freeok#free",self.work.frame()["operations"])

    def test_T04_whole_group_cannot_overlap(self):
        items=[self.item("all",id="R11",scope="project",group="g"),
               self.item("some",id="R11",group="g")]
        self.decide(self.proposal("group",items),error="MULTIPLE_VALUES")
        self.assertFalse(self.cli("query","effective","R11")["effective"])

    def test_T04_partial_basis(self):
        self.decide(self.proposal("all",[self.item(scope="project")]),error="SPLIT_SCOPES")

    def test_T04_unknown_scope(self):
        self.decide(self.proposal("unsure",[self.item(scope="待确认")]),error="UNKNOWN_SCOPE")

    def test_T02_retirement_is_a_version(self):
        stale=self.proposal("earlier",[self.item(id="R11")])
        self.decide(self.proposal("new",[self.item(id="R11")]),"choose")
        self.decide(self.proposal("retire",[self.item(id="R11")]),"drop",{"days":"retire"})
        self.decide(stale,"stale",error="BASE_CHANGED")
        page=self.proposal("restore",[self.item(id="R11")])
        self.assertEqual(page["items"][0]["base"],"drop#days")
        self.decide(page,"restored",{"days":"correct"})
        self.assertEqual(self.cli("query","effective","R11")["effective"][0]["ref"],"restored#days")

    def test_T03_split_cannot_borrow_another_scope(self):
        self.proposal("ask",[self.item(scope="ios")])
        self.cli("work","clarify",data=dict(expect=self.work.frame()["version"],op="mobile",
                 proposal="ask",source="words",key="days",reason="拆手机端"))
        proposal=self.proposal("structure",[self.item(),self.item("c",id="C",
            after=dict(parents=["R04"],criteria=["周期"]))],structure=dict(kind="split",
            trigger="requested",clarification="mobile",origins=["days"],destinations=["c"],
            routes={"days":{"周期":["c"]}}))
        self.decide(proposal,error="CLARIFICATION_REQUIRED",approve_structure=True)

    def test_T03_child_still_points_to_parent(self):
        self.work.append([event("child","revision",dict(id="C",status="confirmed",scope="web",
                          target="C",parents=["R04"],rules=["继承"]))],expect=self.work.frame()["version"])
        self.decide(self.proposal("drop",[self.item()]),actions={"days":"retire"},error="LIVE_CHILD")


if __name__ == "__main__":
    unittest.main(verbosity=2)
