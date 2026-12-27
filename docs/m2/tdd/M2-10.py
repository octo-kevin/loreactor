"""M2-10 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.journal import Journal
from loreactor.query_snapshot import snapshot
from query_fixture import save
from query_fixture import seal
from loreactor.codec import loads


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.query_handoff")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.query_handoff":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("doc.md", "rule\nsecond\n")
        self.commit()
        self.book = Journal(self.repo)

    def baseline(self):
        rev="aaf05b2eee218309320ff8872f5acfb833a1cd32edea47c2fe7e52c3f4ee2c2d"
        text=self.git("show",rev+":docs/requirements.md",repo=ROOT)
        self.put("requirements.md",text)
        head=self.commit()
        src=dict(path="requirements.md",version=self.git("rev-parse","HEAD:requirements.md"),
                 commit=head,start=99,end=99)
        save(self.book,"old",id="R04",rules=["always split"])
        save(self.book,"rule",id="R04",rules=[text.splitlines()[98]],supersedes=["old"],sources=[src])
        save(self.book,"preview",id="R07",rules=["show branch only"])
        save(self.book,"draft",id="R07",rules=["all branches"],status="proposed")
        seal(self,self.book)
        self.commit()
        target=self.base/"restored"
        self.git("clone","-q","--no-local",str(self.repo),str(target))
        return target

    def test_T01_rebuild(self):
        target=self.baseline()
        self.assertFalse((target/".loreactor/local").exists())
        page=self.api.sample(target)
        self.assertEqual(page["restored"],4)
        self.assertEqual(page["second_import"],0)
        self.assertIn("不会自动产生子需求",page["original"])
        self.assertEqual(page["preview_candidates"],1)
        self.assertEqual(page["preview_rules"],[["show branch only"]])

    def test_T02_noise_and_dependency(self):
        target=self.baseline()
        original=self.api.sample(target)
        book=Journal(target)
        save(book,"noise",id="R04",status="superseded",rules=["old"])
        noise=self.api.sample(target)
        self.assertEqual(original["facts"],noise["facts"])
        self.assertEqual(noise["review"],[])
        save(book,"dep",id="R04",kind="test",status="active",depends=["old"])
        changed=self.api.sample(target)
        self.assertEqual(changed["review"],[["old","dep"]])
        self.assertFalse(changed["allowed"]["implement"])

    def test_T03_missing_results(self):
        target=self.baseline()
        good=self.api.sample(target)
        bad=self.api.sample(target,policy=dict(required={"ci":"sample/1"},results=[]))
        self.assertTrue(good["allowed"]["implement"])
        for key in ("accept","implement","publish"):
            self.assertFalse(bad["allowed"][key])
        self.assertTrue(bad["allowed"]["review"])
        self.assertEqual(bad["reasons"][0]["check"],"ci")

    def test_T04_handoff_contract(self):
        packet=loads((ROOT/"docs/m2/query-handoff.json").read_bytes())
        self.api.verify(packet,ROOT)
        for key in ("snapshot_rule","examples","check_rule","skill","reports","commands","commit"):
            with self.subTest(key=key):
                with self.assertRaisesRegex(Exception,"INVALID_HANDOFF"):
                    self.api.verify({**packet,key:None},ROOT)
        for key in ("allowed","blocked"):
            partial=dict(packet)
            partial["examples"]={key:packet["examples"][key]}
            with self.assertRaisesRegex(Exception,"INVALID_HANDOFF"):
                self.api.verify(partial,ROOT)


if __name__ == "__main__":
    unittest.main(verbosity=2)
