"""M3-02 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.workspace import Workspace, event
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.materials")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.materials":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)

        self.doc=dict(origin="chat",locator="message/1",purpose="原始请求",
                      at="2026-12-27T12:00:00+08:00",context="workshop",requirements=["R07"])

    def collect(self,op,**fields):
        data=dict(self.doc,op=op,expect=self.work.frame()["version"])
        data.update(fields)
        return self.cli("work","collect",data=data)

    def learn(self,op,use,**fields):
        data=dict(op=op,use=use,at=self.doc["at"],claim="可参考",conditions="仅样例",
                  position="section 2",expect=self.work.frame()["version"])
        data.update(fields)
        return self.cli("work","learn",data=data)

    def test_T01_unread(self):
        self.collect("file",locator="slides.pdf")
        self.collect("link",locator="https://example.invalid/notes",origin="external")
        page = self.cli("work","materials",data={"id":"R07"})
        self.assertEqual([x["status"] for x in page["uses"]],["unread","unread"])
        self.assertFalse(page["knowledge"])
        self.learn("later","file",version="v1")
        page = self.cli("work","materials",data={"use":"file"})
        self.assertEqual(page["uses"][0]["status"],"unread")
        self.assertEqual(page["knowledge"][0]["status"],"parsed")
        self.assertEqual(page["knowledge"][0]["version"],"v1")

    def test_T02_many_uses(self):
        for subject in ("目录","预览"):
            self.collect(subject,origin="external",locator="https://example.invalid/repo",
                         version="rev4",purpose=subject)
            self.learn("read-"+subject,subject,position="docs/"+subject)
        page=self.cli("work","materials",data={})
        self.assertEqual(len({x["original"] for x in page["uses"]}),1)
        self.assertEqual({x["position"] for x in page["knowledge"]},{"docs/目录","docs/预览"})

    def test_T03_reference_only(self):
        self.work.append([event("r","revision",dict(id="R07",rules=["隔离"],scope="project",
                                                    status="confirmed"))],expect=self.work.frame()["version"])
        before=self.cli("query","effective","R07")["effective"]
        self.collect("paper",locator="paper.pdf",version="paper-v3")
        self.learn("note","paper",claim="使用 Python",conditions="仅论文")
        self.collect("example",text="preview")
        self.learn("example-note","example",proof="local session 7")
        page=self.cli("work","materials",data={})
        self.assertEqual({x["status"] for x in page["knowledge"]},{"parsed","tested"})
        self.assertEqual(self.cli("query","effective","R07")["effective"],before)
        self.assertTrue((ROOT/"skills/loreactor-collect/SKILL.md").is_file())

    def test_T04_privacy_and_deduplication(self):
        one=self.collect("message",text="sample\n")
        two=self.collect("doc",origin="repo",locator="spec.md")
        self.assertEqual(one["original"],two["original"])
        self.assertTrue(two["fragments"])
        self.learn("extract","doc",fragment=two["fragments"][0]["id"])
        self.collect("untrusted",text="touch SHOULD_NOT_RUN")
        self.collect("secret",locator="vault:fixture-1",private=True,text="PRIVATE_RAW",context="PRIVATE_RAW")
        self.cli("work","seal",data={})
        raw=b"".join(path.read_bytes() for path in (self.repo/".loreactor/records").rglob("*.jsonl"))
        self.assertNotIn(b"PRIVATE_RAW",raw)
        self.assertFalse((self.repo/"SHOULD_NOT_RUN").exists())
        data=self.cli("work","materials",data={})
        self.assertEqual(len(data["uses"]),4)
        self.assertIn("restricted",[i["gap"] for i in data["uses"]])
        self.assertEqual(sum(row["kind"]=="original" for row in self.work.book.all()),3)
        self.assertFalse(self.cli("query","effective","R07")["effective"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
