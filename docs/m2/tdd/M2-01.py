"""M2-01 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from query_fixture import save, seal
from loreactor.journal import Journal


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.query_snapshot")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.query_snapshot":
                raise
            self.fail("missing implementation: " + error.name)

    def test_T01_fixed_branch_and_old_manifest(self):
        self.put("doc.md","one")
        old=self.commit()
        book=Journal(self.repo)
        save(book,"a")
        seal(self,book)
        base=self.commit()
        pinned=self.api.snapshot(self.repo,ref=self.branch)
        save(book,"b")
        seal(self,book)
        self.commit()
        self.assertEqual(pinned["commit"],base)
        self.assertEqual(set(pinned["operations"]),{"a"})
        self.assertEqual(self.api.snapshot(self.repo,ref=base)["version"],pinned["version"])
        self.assertEqual(set(self.api.snapshot(self.repo,ref=self.branch)["operations"]),{"a","b"})
        self.cli("query","snapshot","--ref",self.branch,"--expect",pinned["version"],error="SNAPSHOT_CHANGED")

    def test_T02_current_worktree_only(self):
        self.put("source","sample")
        tip=self.commit()
        other=self.base/"other"
        self.git("worktree","add","-q","-b",self.branch_name("other"),str(other))
        book=Journal(self.repo)
        save(book,"confirmed",status="confirmed")
        save(book,"pending",status="candidate")
        info=self.cli("query","snapshot")
        self.assertEqual(info["local"],["confirmed","pending"])
        self.assertEqual(info["states"]["pending"],"candidate")
        self.assertEqual(self.api.snapshot(other)["local"],[])
        self.assertEqual(self.api.snapshot(self.repo,ref=tip)["operations"],{})
        self.git("switch","-qc",self.branch_name("new"))
        self.assertEqual(self.api.snapshot(self.repo)["local"],[])

    def test_T03_same_and_competing_local_identities(self):
        self.put("note","input")
        self.commit()
        book=Journal(self.repo)
        save(book,"one")
        seal(self,book)
        tip=self.commit()
        self.assertEqual(self.api.snapshot(self.repo)["local"],[])
        copy=self.base/"copy"
        self.git("clone","-q","--no-local",str(self.repo),str(copy))
        save(Journal(copy),"one",status="candidate")
        out=self.api.snapshot(copy)
        self.assertEqual(out["gaps"][0]["code"],"OP_ID_CONFLICT")
        self.assertEqual(len(out["conflicts"]["one"]),2)
        self.assertNotIn("one",out["operations"])
        self.assertFalse(out["healthy"])
        self.assertIn("one",self.api.snapshot(copy,ref=tip)["operations"])

    def test_T04_missing_part_and_reconstruction(self):
        self.put("note","input")
        self.commit()
        book=Journal(self.repo)
        save(book,"record")
        manifest=seal(self,book)
        tip=self.commit()
        first=self.api.snapshot(self.repo,ref=tip)
        copy=self.base/"copy"
        self.git("clone","-q","--no-local",str(self.repo),str(copy))
        self.assertEqual(self.api.snapshot(copy,ref=tip),first)
        self.assertFalse((copy/".loreactor/local").exists())
        self.git("rm","-q",manifest["parts"][0]["file"],repo=copy)
        self.git("commit","-qm","test-drop a sealed part",repo=copy)
        missing=self.cli("query","snapshot",repo=copy)
        self.assertEqual(missing["gaps"][0]["batch"],manifest["batch"])
        self.assertEqual(missing["gaps"][0]["scope"],"*")
        self.assertFalse(missing["healthy"])
        self.assertFalse((copy/".loreactor/local").exists())
        self.assertEqual(self.git("status","--porcelain",repo=copy),"")


if __name__ == "__main__":
    unittest.main(verbosity=2)
