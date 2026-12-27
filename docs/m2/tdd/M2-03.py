"""M2-03 offline behavior checks."""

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
            self.api = importlib.import_module("loreactor.effective")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.effective":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("doc.md", "rule\nsecond\n")
        self.commit()
        self.book = Journal(self.repo)

    def current(self, scope):
        return self.cli("query", "effective", "R01", "--scope", scope)

    def initial(self):
        save(self.book, "original", target="default", scope=["web", "mobile"], rules=["30"],
             sources=[dict(path="doc.md", version="v1")])
        save(self.book, "manual", target="manual", scope="project", exceptions=["keep user choice"])
        save(self.book, "seven", target="default", scope="web", supersedes=["original"],
             rules=["7"], sources=[dict(path="doc.md", version="v2")])

    def test_T01_partial_override(self):
        self.initial()
        for scope, n, version in [("web","7","v2"), ("mobile","30","v1")]:
            x, y = self.current(scope)["effective"]
            self.assertEqual((x["rules"], x["sources"][0]["version"]), ([n],version))
            self.assertEqual(y["exceptions"], ["keep user choice"])
        self.assertEqual(len(self.current("*")["effective"]),4)

    def test_T02_proposal(self):
        self.initial()
        save(self.book,"later",target="default",scope="web",status="proposed",rules=["14"])
        save(self.book,"archive",kind="change",status="archived",refs=["seven"])
        state = self.current("web")
        self.assertEqual(state["effective"][0]["ref"],"seven")
        self.assertEqual([x["ref"] for x in state["pending"]],["later"])

    def test_T03_retire_or_compete(self):
        self.initial()
        for op in ("a","z"):
            save(self.book,op,target="default",scope="web",supersedes=["seven"],rules=[op])
        page = self.current("web")
        self.assertEqual(page["disputes"][0]["heads"], ["a","z"])
        self.assertEqual(page["disputes"][0]["last"]["ref"],"seven")
        self.assertEqual([x["ref"] for x in page["effective"]],["manual"])
        save(self.book,"withdraw",status="retired",target="default",scope="mobile",
             supersedes=["original"])
        mobile = self.current("mobile")
        self.assertEqual([x["ref"] for x in mobile["effective"]],["manual"])
        self.assertIn("withdraw",[x["ref"] for x in mobile["inactive"]])
        self.assert_mobile_gap(mobile)

    def assert_mobile_gap(self, page):
        self.assertTrue(any(g.get("scope") == "mobile" and
                            g["code"] in ("NO_EFFECTIVE_VALUE", "INCOMPLETE_SCOPE")
                            for g in page["gaps"]), page["gaps"])

    def test_T03_partial_retirement(self):
        both = ["web", "mobile"]
        save(self.book, "before", scope=both, rules=["30"])
        save(self.book, "new-web", scope="web", rules=["7"], supersedes=["before"])
        before = self.api.effective(snapshot(self.repo), "R01", both)
        self.assertEqual({r["area"]: r["rules"] for r in before["effective"]},
                         {"web": ["7"], "mobile": ["30"]})
        self.assertEqual(before["gaps"], [])
        save(self.book, "ret-mobile", scope="mobile", status="retired", supersedes=["before"])
        for shared in (False, True):
            if shared:
                save(self.book, "manual", target="manual", scope="project",
                     exceptions=["keep user choice"])
            frame = snapshot(self.repo)
            self.assertEqual(self.api.effective(frame, "R01", "web")["gaps"], [])
            for scope in (both, "*"):
                with self.subTest(shared=shared, scope=scope):
                    page = self.api.effective(frame, "R01", scope)
                    values = {(r["area"], r["ref"]) for r in page["effective"]}
                    self.assertIn(("web", "new-web"), values)
                    self.assertNotIn(("mobile", "before"), values)
                    if shared:
                        self.assertIn(("mobile", "manual"), values)
                    self.assert_mobile_gap(page)

    def test_T03_uncovered_area(self):
        save(self.book, "only-web", scope="web", rules=["7"])
        both = ["web", "mobile"]
        with self.subTest(scope=both):
            self.assert_mobile_gap(self.api.effective(snapshot(self.repo), "R01", both))
        save(self.book, "maybe-mobile", scope="mobile", status="proposed", rules=["14"])
        page = self.current("*")
        self.assertEqual([r["ref"] for r in page["pending"]], ["maybe-mobile"])
        self.assert_mobile_gap(page)

    def test_T04_no_pass_by_assertion(self):
        save(self.book,"rule",criteria=["A","B"],rules=["visible"])
        save(self.book,"pass",kind="outcome",revision="rule",status="passed")
        save(self.book,"one",kind="evidence",criterion="A",revision="rule",status="verified",
             proof="report@1")
        save(self.book,"stale",kind="evidence",criterion="B",revision="old",status="verified",
             proof="report@0")
        item = self.current("project")["effective"][0]
        self.assertEqual(item["claims"],["pass"])
        self.assertEqual(item["evidence"],{"A":[{"ref":"one","proof":"report@1"}],"B":[]})
        self.assertEqual(item["missing"],["B"])

    def test_T04_web_proof_does_not_cover_project(self):
        save(self.book, "general", scope="project", rules=["30"], criteria=["period"])
        save(self.book, "web-only", kind="evidence", scope="web", criterion="period",
             revision="general", status="verified", proof="run-web/7")
        web = self.current("web")["effective"][0]
        self.assertEqual(web["missing"], [])
        self.assertEqual(web["evidence"]["period"], [{"ref": "web-only", "proof": "run-web/7"}])
        for scope, area in (("mobile", "mobile"), ("*", "project"), ("project", "project")):
            with self.subTest(scope=scope):
                rows = {r["area"]: r for r in self.current(scope)["effective"]}
                self.assertEqual(rows[area]["missing"], ["period"])
                self.assertEqual(rows[area]["evidence"]["period"], [])
        save(self.book, "all-proof", kind="evidence", scope="project", criterion="period",
             revision="general", status="verified", proof="run-all/8")
        self.assertTrue(all(r["missing"] == [] for r in self.current("*")["effective"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
