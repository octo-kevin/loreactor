"""M3-01 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.workspace")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.workspace":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = self.api.Workspace(self.repo)

        self.v = self.work.frame()["version"]
        self.draft=dict(expect=self.v,op="entry",id="R04",scope="web",target="rule",body="30 days")

    def test_T01_retry(self):
        a=self.cli("work","save",data=self.draft)
        b=self.cli("work","save",data=self.draft)
        self.assertEqual((a["written"],b["written"]),(1,0))
        self.assertEqual(a["version"],b["version"])
        err=self.cli("work","save",data=dict(self.draft,body="7 days"),error="OP_ID_CONFLICT")
        self.assertIn("content",err["changed"])
        self.assertEqual(err["op_id"],"entry")
        row=self.work.frame()["operations"]["entry"]
        self.assertEqual(row["baseline"],self.v)
        self.assertEqual(row["branch"],self.branch)
        self.assertEqual(row["head"],self.git("rev-parse","HEAD"))

    def test_T02_reserved_batch(self):
        from unittest.mock import patch
        with patch("loreactor.batches.publish",side_effect=OSError("disk full")):
            result=self.api.save(self.work,dict(self.draft,seal=True))
        self.assertEqual(result["state"],"pending_export")
        self.assertFalse(result["committed"])
        self.assertEqual(self.cli("work","resume",data={})["pending"],["entry"])
        b=self.cli("work","seal",data={})
        self.assertEqual(b["batches"],[result["retry"]])
        self.assertEqual(b["state"],"sealed")
        self.assertEqual(self.cli("work","seal",data={})["batches"],[])
        self.assertEqual(self.git("diff","--cached","--name-only"),"")
        self.commit()
        self.assertEqual(self.cli("work","resume",data={})["local"],[])
        self.assertEqual(len(snapshot(self.repo,ref="HEAD")["operations"]),1)

    def test_T03_local(self):
        self.cli("work","save",data=self.draft)
        peer=self.base/"sibling"
        self.git("worktree","add","-qb",self.branch_name("sibling"),str(peer))
        self.assertEqual(self.cli("work","resume",data={})["local"],["entry"])
        self.assertFalse(self.cli("work","resume",data={},repo=peer)["local"])
        self.assertEqual(self.cli("work","get",data={"op":"entry"})["content"]["body"],"30 days")

    def test_T04_stale_or_unknown(self):
        self.cli("work","save",data=self.draft)
        self.cli("work","save",data=dict(self.draft,op="later"),error="SNAPSHOT_CHANGED")
        v=snapshot(self.repo)["version"]
        policy={"required":{"ci":"g1"},"results":[]}
        blocked=self.cli("work","resume",data={"id":"R04","expect":self.v,"policy":policy})
        self.assertFalse(blocked["allowed"]["implement"])
        self.assertTrue(blocked["allowed"]["supplement"])
        self.assertIn("SNAPSHOT_CHANGED",[r["code"] for r in blocked["reasons"]])
        self.assertIn("CHECK_NOT_PASSED",[r["code"] for r in blocked["reasons"]])
        self.assertEqual(self.cli("work","save",data=dict(self.draft,op="correction",expect=v))["written"],1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
