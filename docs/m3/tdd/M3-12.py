"""M3-12 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.workspace import Workspace, event
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError
from loreactor.activity import activity


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.retention")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.retention":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)

    def append(self,key,kind="note",refs=(),**extra):
        body=dict(dict(body="sample",id="R07",status="draft",scope="web",target="view"),**extra)
        self.work.append([event(key,kind,body,refs=refs)],expect=self.work.frame()["version"])

    def check(self):
        return self.cli("work","retention",data={})

    def clean(self,table,selection,error=None):
        return self.cli("work","cleanup",data=dict(op="clean",expect=table["version"],selection=selection,
            actor="owner",reason="仅清理已选孤立草稿",at="2026-12-27T16:31:00+08:00"),error=error)

    def test_T01_indirect_and_historical(self):
        self.append("draft")
        self.append("unused")
        self.append("reason","analysis",["draft"])
        self.append("old","revision",["reason"],status="confirmed")
        self.append("new","revision",status="confirmed",supersedes=["old"])
        table=self.check()
        self.assertEqual(table["candidates"],["unused"])
        self.assertEqual(table["protected"]["draft"]["path"],["old","reason","draft"])
        self.clean(table,["draft"],error="PROTECTED_RECORD")

    def test_T02_whole_file_and_old_analysis(self):
        self.append("notes","analysis")
        self.append("suite","attachment")
        self.append("report","task.report",["suite","notes"],status="rejected")
        table=self.check()
        self.assertFalse(table["candidates"])
        self.assertIn("notes",table["protected"])
        self.clean(table,["suite"],error="PROTECTED_RECORD")

    def test_T03_race_and_missing_data(self):
        self.append("candidate","analysis")
        table=self.check()
        self.append("decision","decision",["candidate"],status="confirmed")
        self.clean(table,["candidate"],error="SNAPSHOT_CHANGED")
        self.work.seal()
        self.commit()
        packet=next((self.repo/".loreactor/records").rglob("*.jsonl"))
        self.git("rm","--",str(packet))
        self.commit()
        now=self.check()
        self.assertTrue(any(g["code"]=="MISSING_PART" for g in now["gaps"]))
        self.clean(now,["candidate"],error="HISTORY_INCOMPLETE")

    def test_T04_no_requirement_deletion(self):
        self.append("doc","revision",status="retired")
        self.append("unused","analysis")
        self.append("second")
        table=self.check()
        self.clean(table,["doc","unused"],error="PROTECTED_RECORD")
        self.assertEqual(table,self.check())
        self.clean(table,["unused"])
        result=self.check()
        self.assertEqual(result["cleaned"],["unused"])
        self.assertEqual(result["candidates"],["second"])
        self.assertNotIn("unused",[r["op"] for r in activity(self.work.frame(),"R07")["active"]])
        self.assertEqual(self.cli("work","get",data={"op":"doc"})["content"]["status"],"retired")
        with self.assertRaises(LoreactorError):
            self.append("new","revision",["unused"],status="confirmed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
