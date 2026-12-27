"""M2-08 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.journal import Journal
from loreactor.query_snapshot import snapshot
from query_fixture import save


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.context")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.context":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("doc.md", "rule\nsecond\n")
        self.commit()
        self.book = Journal(self.repo)

        save(self.book,"r7",id="R07",title="分支预览",scope="web",rules=["网页7天"],
             exceptions=["手选不变"],forbidden=["不得发布到团队"],criteria=["隔离"],
             sources=[dict(path="doc.md",version="abc",start=1,end=2)])
        save(self.book,"r30",id="R07",title="分支预览",scope="mobile",rules=["移动30天"])
        save(self.book,"boundary",id="R07",kind="task",status="running",scope="web",
             refs=["r7"],target="preview",boundary=["只写本树"])

    def get(self, *options):
        return self.cli("query","context","R07",*options)

    def test_T01_four_purposes(self):
        plans=[self.get("--purpose",p) for p in ("plan","analyze","develop","review")]
        self.assertEqual(len(set(p["reading"] for p in plans)),4)
        for page in plans:
            self.assertEqual(page["facts"],plans[0]["facts"])
            self.assertIn("网页7天",page["reading"])
            self.assertIn("手选不变",page["reading"])
        for data,term in zip(plans,("风险","doc.md","只写本树","隔离")):
            self.assertIn(term,data["reading"])

    def test_T02_budget(self):
        page = self.get("--budget","1")
        self.assertTrue(page["over_budget"])
        self.assertEqual(page["chars"],len(page["reading"]))
        for needed in ("移动30天","手选不变","不得发布到团队","隔离","只写本树"):
            self.assertIn(needed,page["reading"])
        self.assertIn("r7",page["expand"]["refs"])
        self.assertEqual(page["version"],page["expand"]["version"])

    def test_T03_noise(self):
        a=self.get()
        rows=[self.book.operation("old"+str(i),"revision",
                                  dict(id="R07",scope="web",status="superseded",rules=["旧网页"]))
              for i in range(250)]
        self.book.append(rows)
        b=self.get()
        self.assertEqual(a["chars"],b["chars"])
        self.assertEqual(a["facts"],b["facts"])
        self.assertNotIn("旧网页",str(b))
        save(self.book,"check",id="R07",kind="test",refs=["r7"],scope="web",status="active")
        self.assertIn("check",[i["ref"] for i in self.get()["dependencies"]])

    def test_T04_pin_expansion(self):
        page=self.get()
        args=["query","trace","r7","--expect",page["expand"]["version"]]
        self.assertEqual(self.cli(*args)["version"],page["version"])
        save(self.book,"new",id="R07",scope="web",rules=["14天"],supersedes=["r7"])
        self.cli(*args,error="SNAPSHOT_CHANGED")
        new=self.get("--scope","web")
        self.assertIn("14天",new["reading"])
        self.assertIn("boundary",[x["ref"] for x in new["review"]])
        self.assertFalse(new["allowed"]["implement"])

    def test_T04_cross_channel_preview(self):
        save(self.book,"both",id="R04",scope=["web","mobile"],rules=["30"])
        save(self.book,"override",id="R04",scope="web",rules=["7"],supersedes=["both"])
        for area in ("web","mobile"):
            save(self.book,"check-"+area,id="R04",kind="test",target="test",status="open",
                 scope=area,refs=["both"])
        frame = snapshot(self.repo)
        page = self.api.context(frame,"R04")
        self.assertEqual([row["ref"] for row in page["review"]],["check-web"])
        self.assertEqual([row["ref"] for row in page["dependencies"]],["check-mobile"])
        self.assertFalse(page["allowed"]["implement"])
        mobile = self.api.context(frame,"R04",scope="mobile")
        self.assertFalse(mobile["review"])
        self.assertTrue(mobile["allowed"]["implement"])
        self.assertNotIn("check-web",str(mobile))
        web = self.api.context(frame,"R04",scope="web")
        self.assertEqual([row["ref"] for row in web["review"]],["check-web"])
        self.assertNotIn("check-mobile",str(web))

    def test_T03_candidate_budget(self):
        rows=[self.book.operation("k"+str(i),"knowledge",dict(id=str(i),status="pending",
                                 requirements=["R07"],claim="reference only")) for i in range(180)]
        self.book.append(rows)
        frame=snapshot(self.repo)
        page=self.api.context(frame,"R07",budget=400)
        self.assertLessEqual(len(page["pending"]),4)
        self.assertLessEqual(len(page["expand"]["refs"]),7)
        self.assertEqual(page["pending_total"],180)
        args=["query","effective","R07","--expect",page["version"]]
        self.assertEqual(len(self.cli(*args)["pending"]),180)


if __name__ == "__main__":
    unittest.main(verbosity=2)
