"""M2-05 offline behavior checks."""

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
            self.api = importlib.import_module("loreactor.activity")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.activity":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("doc.md", "rule\nsecond\n")
        self.commit()
        self.book = Journal(self.repo)

    def activity(self):
        return self.cli("query","activity","R04")

    def test_T01_partial(self):
        for target in ("split","retire"):
            save(self.book,target,kind="proposal",change_id="evolve",id="R04",target=target,
                 status="proposed")
        save(self.book,"ok",kind="decision",status="adopted",id="R04",target="split",
             change_id="evolve",refs=["split"])
        body = self.activity()
        self.assertEqual([r["op"] for r in body["active"]],["retire"])
        self.assertEqual(body["closed"][0]["by"],["ok"])

    def test_T02_shared(self):
        save(self.book,"rule",id="R04",shared=["config"])
        for target in ("config","other"):
            save(self.book,target,kind="proposal",status="proposed",target=target)
            save(self.book,"task-"+target,kind="task",status="running",target="implement",
                 refs=[target],boundary=["do not rewrite docs"])
        data = self.activity()["active"]
        self.assertEqual([(x["op"],x["reason"]) for x in data],
                         [("config","shared"),("task-config","linked")])
        self.assertEqual(data[-1]["boundary"],["do not rewrite docs"])

    def test_T02_shared_scopes(self):
        for area in ("web", "mobile"):
            save(self.book, "rule-" + area, id="R11", scope=area, target=area + "-policy")
        save(self.book, "other", id="R22", kind="proposal", status="open",
             scope="mobile", target="web-policy")
        frame = snapshot(self.repo)
        for scope in ("web", "mobile", "*", ["web", "mobile"]):
            with self.subTest(scope=scope):
                self.assertEqual(self.api.activity(frame, "R11", scope)["active"], [])

        save(self.book, "policy", id="R22", kind="proposal", status="open",
             scope=["web", "mobile"], target="web-policy")
        save(self.book, "exercise", id="R22", kind="task", status="running",
             scope="project", target="exercise", refs=["policy"])
        for area in ("web", "mobile"):
            save(self.book, "check-" + area, id="R22", kind="task", status="running",
                 scope=area, target="check", refs=["exercise"])
        frame = snapshot(self.repo)
        expected = [("check-web", "web", "linked", []),
                    ("exercise", "web", "linked", []),
                    ("policy", "web", "shared", ["web-policy"])]
        for scope in ("web", "mobile", "*", ["web", "mobile"]):
            with self.subTest(scope=scope):
                page = self.api.activity(frame, "R11", scope)
                self.assertEqual([(r["op"], r["scope"], r["reason"], r["overlap"])
                                  for r in page["active"]], [] if scope == "mobile" else expected)

    def test_T02_shared_work_scopes(self):
        save(self.book, "direct", id="R11", kind="proposal", status="open",
             scope="web", target="feature", shared=["policy"])
        save(self.book, "shared-change", id="R22", kind="proposal", status="open",
             scope="project", target="policy")
        save(self.book, "unrelated", id="R22", kind="task", status="running",
             scope="mobile", target="test", refs=["direct", "shared-change"])
        page = self.api.activity(snapshot(self.repo), "R11")
        self.assertEqual([(r["op"], r["scope"], r["reason"]) for r in page["active"]],
                         [("direct", "web", "direct"), ("shared-change", "web", "shared")])

    def test_T03_same_head(self):
        save(self.book,"v1",id="R04")
        for key in ("a","b"):
            self.book.record(dict(op_id=key,kind="analysis",refs=["v1"],baseline="v1",
                                  content=dict(status="pending",id="R04",scope="web",
                                               target="same",after=key+"1")))
        a,b = self.activity()["active"]
        self.assertEqual(a["head"],b["head"])
        self.assertEqual(a["branch"],self.branch)
        self.assertTrue(a["local"] and b["local"])
        self.assertEqual((a["op"],b["op"],a["baseline"],b["after"]),("a","b","v1","b1"))

    def test_T04_archive(self):
        def row(op,kind,status,**data):
            save(self.book,op,id="R04",change_id="C",target="rule",kind=kind,status=status,**data)
        row("draft","proposal","open")
        row("adopt","revision","confirmed",criteria=["A"])
        row("work","task","awaiting_acceptance")
        row("archive","change","archived")
        x = self.activity()
        self.assertEqual([a["op"] for a in x["active"]],["work"])
        self.assertEqual(x["rules"],["adopt"])
        self.assertEqual(x["evidence_gaps"][0]["missing"],["A"])
        row("unknown","analysis","pending",scope=None)
        self.assertIn("unknown",[q["op"] for q in self.activity()["uncertain"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
