"""M4-02 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase



class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.project")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.project":
                raise
            self.fail("missing implementation: " + error.name)

        self.branch2=self.branch_name("feature")

    def project(self, action="open", **kwargs):
        return self.cli("project",action,**kwargs)

    def collect(self, op="idea"):
        version=self.cli("work","resume")["version"]
        return self.cli("work","collect",data=dict(expect=version,origin="chat",locator="chat/1",
            at="2026-12-27T15:00:00+08:00",op=op,purpose="记录",context="新项目",text="先收一份材料"))

    def test_T01_unborn_head_has_no_fake_fact(self):
        state=self.project("init")
        self.assertIsNone(state["commit"])
        self.assertEqual(state["state"],"empty")
        self.assertTrue(state["project"])
        self.assertFalse(self.git("ls-files"))
        receipt=self.collect()
        self.assertTrue(receipt["original"])
        self.assertFalse(self.cli("query","effective","R01")["effective"])
        self.assertEqual(self.cli("work","seal")["state"],"sealed")
        self.assertEqual(self.git("branch","--list"),"")
        self.commit()
        self.assertEqual(self.project()["project"],state["project"])
        self.assertEqual(self.cli("work","get",data={"op":"idea"})["content"]["status"],"captured")

    def test_T02_first_use_and_repeat_are_distinct(self):
        self.put("guide.md","历史原件")
        for _ in range(2):
            self.assertEqual(self.project("init")["state"],"intake_required")
            self.assertEqual((self.repo/"guide.md").read_text(),"历史原件")
        self.assertFalse((self.repo/".loreactor/project.json").exists())
        self.commit()
        self.assertEqual(self.project("init")["state"],"intake_required")
        blank=self.base/"blank"
        blank.mkdir()
        self.git("init","-q","-b",self.branch,repo=blank)
        first=self.project("init",repo=blank)
        self.assertEqual(first["project"],self.project("init",repo=blank)["project"])
        (blank/"notes.md").write_text("added later")
        self.project("init",repo=blank)
        self.assertEqual((blank/"notes.md").read_text(),"added later")

    def test_T03_only_selected_history_and_valid_rules(self):
        self.project("init")
        self.collect("initial")
        self.cli("work","seal")
        self.commit()
        peer=self.base/"peer"
        self.git("worktree","add","-q","-b",self.branch2,str(peer))
        self.assertEqual(self.project(repo=peer)["imported"],2)
        self.assertEqual(self.project(repo=peer)["imported"],0)
        self.collect("later")
        self.assertNotIn("later",self.project(repo=peer)["visible"])
        self.assertIn("later",self.project()["visible"])
        self.assertNotEqual(self.project()["worktree"],self.project(repo=peer)["worktree"])
        self.assertEqual(self.project()["project"],self.project(repo=peer)["project"])
        self.put(".loreactor/project.json",'{"schema":"future"}')
        self.commit()
        self.project(error="INCOMPATIBLE_PROJECT")

    def test_T04_hold_pending_across_switch_or_index_damage(self):
        self.project("init")
        self.commit()
        self.collect()
        self.assertFalse(self.project("before-switch")["safe"])
        self.git("checkout","-qb",self.branch2)
        view=self.project()
        self.assertNotIn("idea",view["visible"])
        self.assertEqual(view["held"]["idea"]["branch"],self.branch)
        self.git("checkout","-q",self.branch)
        self.assertIn("idea",self.project()["visible"])
        self.cli("work","seal")
        self.assertFalse(self.project("before-switch")["safe"])
        db=self.repo/".loreactor/local/journal.sqlite3"
        original=db.read_bytes()
        db.write_bytes(b"broken")
        self.project(error="INDEX_UNREADABLE")
        self.assertEqual(db.read_bytes(),b"broken")
        db.write_bytes(original)
        self.assertIn("idea",self.project()["visible"])
        self.commit()
        self.assertTrue(self.project("before-switch")["safe"])
        part=next((self.repo/".loreactor/records").rglob("*.jsonl"))
        part.unlink()
        self.commit()
        self.project(error="MISSING_PART")

    def test_T04_reused_name_cannot_reclaim_pending_operations(self):
        self.project("init")
        self.commit()
        self.collect()
        self.git("branch","-m",self.branch2)
        self.git("checkout","-qb",self.branch)
        self.assertNotIn("idea",self.project()["visible"])
        self.assertNotIn("idea",self.cli("work","resume")["local"])
        self.assertFalse(self.project("before-switch")["safe"])
        self.git("checkout","-q",self.branch2)
        self.git("branch","-d",self.branch)
        self.git("branch","-m",self.branch)
        self.assertIn("idea",self.project()["visible"])

    def test_T04_another_project_marker_is_not_a_local_identity(self):
        self.project("init")
        self.commit()
        self.collect()
        self.cli("work","seal")
        marker=self.repo/".loreactor/project.json"
        old=marker.read_text()
        import json
        marker.write_text(json.dumps(dict(json.loads(old),id="1"*32)))
        self.git("add","--",".loreactor/project.json")
        self.git("commit","-qm","test-change only project marker")
        state=self.project()
        self.assertNotIn("idea",state["local"])
        self.assertFalse(state["safe"])
        self.assertNotIn("idea",self.cli("work","resume")["local"])

    def test_T04_missing_index_with_unsealed_rows_is_not_clean(self):
        self.project("init")
        self.commit()
        self.collect()
        db=self.repo/".loreactor/local/journal.sqlite3"
        backup=db.with_suffix(".saved")
        db.rename(backup)
        self.project("before-switch",error="LOCAL_INDEX_MISSING")
        self.project(error="LOCAL_INDEX_MISSING")
        self.cli("work","resume",error="LOCAL_INDEX_MISSING")
        self.assertFalse(db.exists())
        db.write_bytes(backup.read_bytes())
        self.assertIn("idea",self.project()["visible"])

    def test_T02_preserve_explicit_ignore_rules_and_reject_exposed_index(self):
        self.put(".loreactor/local/.gitignore","original\n")
        self.project("init",error="LOCAL_NOT_IGNORED")
        self.assertEqual((self.repo/".loreactor/local/.gitignore").read_text(),"original\n")
        self.assertFalse((self.repo/".loreactor/local/journal.sqlite3").exists())

    def test_T04_readable_old_backup_does_not_erase_later_pending_rows(self):
        self.project("init")
        self.commit()
        db=self.repo/".loreactor/local/journal.sqlite3"
        early=db.read_bytes()
        self.collect()
        latest=db.read_bytes()
        db.write_bytes(early)
        self.project("before-switch",error="LOCAL_INDEX_INCOMPLETE")
        self.project(error="LOCAL_INDEX_INCOMPLETE")
        self.assertEqual(db.read_bytes(),early)
        db.write_bytes(latest)
        self.assertIn("idea",self.project()["visible"])

    def test_T04_unborn_missing_store_also_blocks(self):
        self.project("init")
        self.collect()
        db=self.repo/".loreactor/local/journal.sqlite3"
        db.rename(db.with_suffix(".saved"))
        self.project("before-switch",error="LOCAL_INDEX_MISSING")
        self.assertFalse(db.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
