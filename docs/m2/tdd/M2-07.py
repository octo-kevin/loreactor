"""M2-07 offline behavior checks."""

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
            self.api = importlib.import_module("loreactor.eligibility")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.eligibility":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("doc.md", "rule\nsecond\n")
        self.commit()
        self.book = Journal(self.repo)

        save(self.book,"base",rules=["rule"])
        self.frame = snapshot(self.repo)
        self.pass_row = dict(name="ci",version=self.frame["version"],rule="v1",
                             repository=self.frame["repository"],scope="project",status="passed")

    def decide(self, status=None, scope="web", blocks=(), **kwargs):
        checks = [] if not status else [dict(self.pass_row,status=status,**kwargs)]
        policy = dict(required={"ci":"v1"},results=checks,blocks=list(blocks))
        return self.api.eligibility(self.frame,"R01",scope,policy=policy)

    def test_T01_required_unknown(self):
        for status in ("pending","unreadable",None):
            page = self.decide(status)
            for k in ("implement","accept","publish"):
                self.assertFalse(page["allowed"][k])
            for k in ("read","supplement","review"):
                self.assertTrue(page["allowed"][k])
            self.assertEqual(page["reasons"][0]["check"],"ci")
            self.assertTrue(page["reasons"][0]["remedy"])

    def test_T02_stale_or_unreviewed(self):
        for change in (dict(version="other"),dict(rule="new"),dict(repository="remote")):
            self.assertFalse(self.decide("passed",**change)["allowed"]["accept"])
        conflict = dict(id="R01",scope="web",ref="block",status="decided",version="d")
        self.assertFalse(self.decide("passed",blocks=[conflict])["allowed"]["implement"])
        fix = dict(conflict,status="reviewed",proof="check",decision="yes",reviewed_version="d")
        self.assertTrue(self.decide("passed",blocks=[fix])["allowed"]["implement"])
        fix["reviewed_version"]="older"
        self.assertFalse(self.decide("passed",blocks=[fix])["allowed"]["implement"])

    def test_T03_scope(self):
        issue = dict(id="R01",scope="web",path=["root","task"],ref="risk",status="open")
        self.assertTrue(self.decide("passed","mobile",[issue])["allowed"]["publish"])
        issue["scope"]=None
        page=self.decide("passed","mobile",[issue])
        self.assertFalse(page["allowed"]["publish"])
        self.assertEqual(page["reasons"][0]["path"],["root","task"])
        impact=dict(version=self.frame["version"],scope="web",review=[issue],possible=[],gaps=[])
        self.assertFalse(self.api.eligibility(self.frame,"R01","web",impacts=[impact])["allowed"]["accept"])

    def test_T04_local_only(self):
        page=self.cli("query","eligibility","R01")
        self.assertTrue(all(page["allowed"].values()))
        self.assertEqual(list(page["required"]),["snapshot"])
        self.assertEqual(page["version"],self.frame["version"])
        self.assertFalse(self.cli("query","eligibility","absent")["allowed"]["implement"])
        save(self.book,"conflict",kind="conflict",status="open",target="rule",scope="web")
        self.assertFalse(self.cli("query","eligibility","R01")["allowed"]["publish"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
