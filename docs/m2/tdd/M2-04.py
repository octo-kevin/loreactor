"""M2-04 offline behavior checks."""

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
            self.api = importlib.import_module("loreactor.trace")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.trace":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("doc.md", "rule\nsecond\n")
        self.commit()
        self.book = Journal(self.repo)

    def source(self, path="doc.md", line=1):
        return dict(path=path, commit=self.git("rev-parse","HEAD"),
                    version=self.git("rev-parse","HEAD:"+path),start=line,end=line)

    def test_T01_reused_path(self):
        old = self.source(line=2)
        save(self.book, "v1", sources=[old])
        self.git("mv","doc.md","new.md")
        self.put("doc.md","wrong\ntext\n")
        self.commit()
        src = self.cli("query","trace","v1")["nodes"]["v1"]["originals"][0]
        self.assertEqual(src["text"],"second")
        self.assertEqual(src["current_paths"],["new.md"])
        self.assertEqual(src["source"],old)

    def test_T02_three_differences(self):
        self.put("doc.md","30\n")
        self.commit()
        save(self.book,"before",sources=[self.source()],days=30,rule="extract/1")
        save(self.book,"task",kind="task",refs=["before"],rule="script/1")
        self.put("doc.md","7\n")
        self.commit()
        save(self.book,"after",sources=[self.source()],days=7,rule="extract/2",supersedes=["before"])
        result = self.cli("query","diff","before","after")
        self.assertEqual(result["fields"]["days"],{"old":30,"new":7})
        self.assertEqual(result["files"][0]["lines"][-2:],["-30","+7"])
        self.assertEqual(result["basis"]["old"]["rule"],"extract/1")
        self.assertEqual(result["basis"]["users"][0]["ref"],"task")
        self.assertEqual(result["basis"]["users"][0]["uses"],"before")

    def test_T03_merge_split(self):
        for n in (1,2):
            save(self.book,f"p{n}",kind="knowledge",sources=[self.source(line=n)],conditions=[str(n)])
        save(self.book,"joined",refs=["p1","p2"],kind="analysis")
        save(self.book,"split",id="R02",supersedes=["joined"])
        page = self.cli("query","trace","split")
        self.assertEqual(set(page["nodes"]),{"split","joined","p1","p2"})
        self.assertEqual(page["nodes"]["p2"]["content"]["conditions"],["2"])
        self.assertEqual(len(page["edges"]),3)

        save(self.book,"p3",kind="knowledge")
        save(self.book,"work",kind="task",refs=["p2","p3"],
             depends=["p1"],display=["p1","p2"],historical=["p3"])
        frame = snapshot(self.repo)
        links = self.api.catalog(frame)["work"]["links"]
        self.assertEqual(links,{"p1":"depends","p2":"display","p3":"historical"})
        page = self.api.trace(frame,"work")
        self.assertCountEqual(page["edges"],[
            dict(ref="work",target="p1",relation="depends"),
            dict(ref="work",target="p1",relation="display"),
            dict(ref="work",target="p2",relation="display"),
            dict(ref="work",target="p3",relation="historical"),
        ])
        self.assertEqual(page["revisited"],[])

    def test_T04_branch_failure(self):
        save(self.book,"good",sources=[self.source()])
        save(self.book,"bad",sources=[dict(self.source(),version="0"*40)])
        self.book.append([self.book.operation("loop","analysis",{},refs=["loop","good","bad"])])
        page = self.cli("query","trace","loop")
        self.assertEqual(page["nodes"]["good"]["originals"][0]["text"],"rule")
        self.assertEqual(page["breaks"][0]["ref"],"bad")
        self.assertIn(["loop","loop"],page["revisited"])
        self.assertNotIn("text",page["nodes"]["bad"]["originals"][0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
