"""M2-02 offline behavior checks."""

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
            self.api = importlib.import_module("loreactor.lookup")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.lookup":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("doc.md", "rule\nsecond\n")
        self.commit()
        self.book = Journal(self.repo)

    def test_T01_exact(self):
        for op, rid, status in [("short", "R04", "confirmed"), ("long", "R040", "confirmed"),
                                ("original", "R04", "superseded")]:
            save(self.book, op, id=rid, status=status)
        page = self.cli("query", "lookup", "--id", "R04")
        self.assertEqual([x["ref"] for x in page["current"]], ["short"])
        self.assertEqual([x["ref"] for x in page["history"]], ["original"])
        self.assertEqual(page["current"][0]["matched"], ["id"])

    def test_T02_no_winner(self):
        src = dict(path="doc.md", version="v1", start=1, end=2)
        save(self.book, "one", rules=["重放 Alpha"], sources=[src])
        save(self.book, "two", id="R02", aliases=["重放 ALPHA"])
        save(self.book, "old", title="重放 alpha", status="retired", sources=[src])
        page = self.cli("query", "lookup", "--text", "重放 alpha")
        self.assertEqual([x["matched"] for x in page["current"]], [["rules"], ["aliases"]])
        self.assertEqual(page["history"][0]["sources"], [src])
        self.assertEqual(page["history"][0]["status"], "retired")
        self.assertTrue(page["ambiguous"])

    def test_T03_intersection(self):
        for n in (1, 2):
            save(self.book, str(n), id=f"R0{n}", tags=["UI", str(n)],
                 sources=[dict(path="doc.md", version="a", fragment=str(n), start=n, end=n)])
        def find(*args):
            return [x["id"] for x in self.cli("query", "lookup", "--source", "doc.md",
                                              "--tag", "UI", *args)["current"]]
        self.assertEqual(find(), ["R01", "R02"])
        self.assertEqual(find("--fragment", "2"), ["R02"])
        self.assertEqual(find("--line", "1", "--tag", "1"), ["R01"])
        self.assertEqual(find("--fragment", "2", "--tag", "1"), [])

    def test_T04_diagnostics(self):
        url = "https://example.invalid/orphan"
        save(self.book, "intake", kind="source", id="S1", url=url)
        self.assertEqual(self.cli("query","lookup","--source",url)["status"], "unlinked")
        self.assertEqual(self.cli("query","lookup","--text","missing")["status"], "no_match")
        for op in ("a", "b"):
            save(self.book, op, id=op, title="same")
        argv = ["query","lookup","--text","same","--limit","1"]
        first = self.cli(*argv)
        self.assertEqual(first, self.cli(*argv))
        cursor = first["next"]
        self.assertEqual(self.cli(*argv,"--cursor",cursor)["current"][0]["ref"], "b")
        self.cli(*argv,"--cursor",cursor,"--tag","other",error="STALE_CURSOR")
        save(self.book,"c",title="same")
        self.cli(*argv,"--cursor",cursor,error="STALE_CURSOR")

    def test_T01_replaced_revision_moves_to_history(self):
        save(self.book,"old",rules=["obsolete"],scope=["web","mobile"])
        save(self.book,"web",rules=["current"],scope="web",supersedes=["old"])
        page = self.cli("query","lookup","--text","obsolete")
        self.assertEqual([x["scope"] for x in page["current"]],[["mobile"]])
        self.assertEqual([x["scope"] for x in page["history"]],[["web"]])
        save(self.book,"mobile",scope="mobile",supersedes=["old"])
        page = self.cli("query","lookup","--text","obsolete")
        self.assertEqual(page["current"],[])
        self.assertEqual(page["history"][0]["ref"],"old")


if __name__ == "__main__":
    unittest.main(verbosity=2)
