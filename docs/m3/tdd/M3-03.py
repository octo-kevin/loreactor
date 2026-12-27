"""M3-03 offline behavior checks."""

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
            self.api = importlib.import_module("loreactor.proposal")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.proposal":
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

    def test_T01_quoted_changes(self):
        self.collect("message","sample\n")
        self.cli("work","collect",data=dict(op="file",expect=self.work.frame()["version"],origin="repo",
            locator="spec.md",purpose="变更",at="2026-12-27T15:00:00+08:00",context="报表"))
        page=self.proposal("v1",[self.item()],sources=["message","file"])
        self.assertEqual(page["items"][0]["before"]["rules"],["30 天"])
        self.assertEqual(page["items"][0]["after"]["rules"],["7 天"])
        self.assertEqual(page["items"][0]["after"]["criteria"],["周期"])
        self.assertEqual([r["origin"] for r in page["origins"]],["chat","repo"])
        self.assertEqual(self.cli("query","effective","R04")["effective"][0]["ref"],"old")

    def test_T02_keep_ambiguous(self):
        item=self.item(value="一周待定",options=["最近七天","自然周"])
        page=self.proposal("v1",[item],questions=["一周是哪一种？"],ideas=["导出"])
        self.assertTrue(page["questions"])
        self.assertEqual(page["ideas"],["导出"])
        self.assertEqual(page["constraints"],["手机不变"])
        self.assertNotIn("task",[r["kind"] for r in self.work.book.all()])
        self.assertEqual(page["origins"][0]["text"],self.text)

    def test_T03_group(self):
        page=self.proposal("v1",[self.item(group="G"),
            self.item("report",target="caption",group="G",after={"rules":["显示单位"],"criteria":["单位"]})])
        self.assertEqual(page["groups"],{"G":["days","report"]})
        self.assertEqual(len({r["version"] for r in page["items"]}),2)
        self.assertTrue(all(i["keep"] for i in page["items"]))

    def test_T04_reopen(self):
        page=self.proposal("v1",[self.item(options=["自然周","七天"])],questions=["含今天？"])
        self.collect("reply","不要自然周")
        self.cli("work","clarify",data=dict(expect=self.work.frame()["version"],op="supplement",
                 proposal="v1",source="reply",key="days",rejected="自然周",reason="应滚动七天"))
        again=self.cli("work","change",data={"op":"v1"})
        self.assertEqual(page["proposal_version"],again["proposal_version"])
        self.assertEqual(again["questions"],["含今天？"])
        self.assertEqual(again["clarifications"][0]["reason"],"应滚动七天")
        self.assertEqual(again["origins"][0]["text"],self.text)
        self.assertTrue((ROOT/"skills/loreactor-propose/SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
