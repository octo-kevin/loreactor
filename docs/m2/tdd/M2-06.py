"""M2-06 offline behavior checks."""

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
            self.api = importlib.import_module("loreactor.impact")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.impact":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("doc.md", "rule\nsecond\n")
        self.commit()
        self.book = Journal(self.repo)

    def test_T01_relocated(self):
        for key, line in [("old",1),("new",2)]:
            save(self.book,key,kind="source",title="paper",page=line)
        save(self.book,"claim",kind="knowledge",refs=["old"])
        save(self.book,"task",kind="task",refs=["claim"])
        self.assertFalse(self.cli("query","impact","old","new")["certain"])
        save(self.book,"ok",kind="equivalence",before="old",after="new",status="verified",
             reason="same text; different page")
        page = self.cli("query","impact","old","new")
        self.assertEqual(page["review"],[])
        self.assertEqual([r["ref"] for r in page["relocate"]],["claim"])
        self.assertEqual(page["relocate"][0]["path"],["old","claim"])
        self.assertEqual(page["equivalent"],"ok")

    def test_T02_deep_evidence(self):
        save(self.book,"v1",kind="source",conditions=["one"])
        save(self.book,"v2",kind="source",conditions=["two"])
        path = ["v1","knowledge","revision","task","test","evidence"]
        for parent,child in zip(path,path[1:]):
            save(self.book,child,kind=child,refs=[parent],scope="web")
        save(self.book,"archive",kind="analysis",historical=["v1"])
        page = self.cli("query","impact","v1","v2")
        items = {x["ref"]:x for x in page["review"]}
        self.assertEqual(set(items),set(path[1:]))
        self.assertEqual(items["evidence"]["path"],path)
        self.assertEqual(items["evidence"]["state"],"stale")
        self.assertIn("historical",[x["reason"] for x in page["stops"]])

    def test_T03_unrecorded_shared_dependency(self):
        save(self.book,"policy",shared=["path"],scope="web")
        save(self.book,"external",id="R02",kind="task",target="path",scope=None)
        save(self.book,"other",id="R02",kind="task",target="path",scope="mobile")
        data = self.cli("query","impact","policy","--scope","web")
        self.assertFalse(data["certain"])
        self.assertEqual([x["ref"] for x in data["possible"]],["external"])
        self.assertEqual(data["possible"][0]["overlap"],["path"])

    def test_T04_diamond(self):
        save(self.book,"source",kind="source")
        save(self.book,"a",kind="knowledge",refs=["source","join"])
        save(self.book,"b",kind="knowledge",refs=["source"])
        save(self.book,"join",kind="analysis",refs=["a","b"])
        save(self.book,"view",kind="render",display=["join"])
        save(self.book,"end",kind="task",refs=["view"])
        data = self.cli("query","impact","source")
        self.assertEqual(sorted(x["ref"] for x in data["review"]),["a","b","join"])
        self.assertEqual(len(next(x for x in data["review"] if x["ref"]=="join")["reasons"]),2)
        self.assertEqual([x["ref"] for x in data["redraw"]],["view"])
        self.assertEqual(data["visited"],4)

    def test_T04_named_sections_must_not_resurrect_stopped_paths(self):
        save(self.book,"base",target="policy",scope="web")
        for rel in ("display","historical"):
            save(self.book,rel,kind="task",target="policy",scope="web",
                 status="open",**{rel:["base"]})
        save(self.book,"actual",kind="task",target="task",scope="web",
             status="open",depends=["base"],display=["base"])
        save(self.book,"indirect",kind="test",target="test",scope="web",refs=["actual"])
        page=self.cli("query","impact","base","--scope","web")
        self.assertEqual([r["ref"] for r in page["review"]],["actual","indirect"])
        self.assertEqual([r["ref"] for r in page["redraw"]],["display"])
        self.assertEqual(page["possible"],[])
        save(self.book,"maybe",kind="task",target="policy",scope=["mobile","pad","desktop","web"])
        save(self.book,"global",scope="project",target="policy")
        page=self.cli("query","impact","global")
        self.assertEqual([r["scope"] for r in page["possible"] if r["ref"]=="maybe"],
                         ["desktop","mobile","pad","web"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
