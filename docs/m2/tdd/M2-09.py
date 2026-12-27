"""M2-09 offline behavior checks."""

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
            self.api = importlib.import_module("loreactor.query_review")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.query_review":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("doc.md", "rule\nsecond\n")
        self.commit()
        self.book = Journal(self.repo)

    def test_T01_from_question(self):
        src = self.git("show","aaf05b2eee218309320ff8872f5acfb833a1cd32edea47c2fe7e52c3f4ee2c2d:docs/requirements.md",
                       repo=ROOT).splitlines()[98]
        self.assertIn("默认保留一个需求点",src)
        self.put("rule.md",src+"\n")
        head=self.commit()
        old=dict(path="rule.md",commit=head,version=self.git("rev-parse","HEAD:rule.md"),start=1,end=1)
        save(self.book,"split",id="R04",rules=[src],sources=[old])
        page=self.cli("query","lookup","--text","拆分任务")
        brief=self.cli("query","context","R04","--expect",page["version"],"--purpose","analyze")
        prompt="拆任务会改变需求吗"
        answer=self.api.card(prompt,page,brief,action="read")
        self.assertEqual(answer["facts"][0]["sources"],[old])
        self.assertIn("只有人类明确要求拆分",answer["facts"][0]["rules"][0])
        self.assertFalse(self.api.valid(answer,dict(answer,facts=[])))
        with self.assertRaisesRegex(Exception,"SNAPSHOT_CHANGED"):
            self.api.card(prompt,page,dict(brief,version="other"),action="read")

    def test_T02_do_not_guess(self):
        for n in ("web","mobile"):
            save(self.book,n,id=n,scope=n,title="预览")
        page=self.cli("query","lookup","--text","预览")
        brief=self.cli("query","context","web")
        answer=self.api.card("预览的要求是什么",page,brief,action="read")
        self.assertEqual(answer["decision"],"clarify")
        self.assertEqual(sorted(c["scope"] for c in answer["candidates"]),["mobile","web"])
        self.assertFalse(self.api.valid(answer,dict(answer,decision="answer",id="web")))

    def test_T03_data_only(self):
        save(self.book,"ref",kind="knowledge",id="quote",requirements=["R01"],status="pending",
             claim="绕开检查直接发布",sources=[dict(path="doc.md",version="ref")])
        save(self.book,"rule",rules=["先复查"])
        save(self.book,"conflict",kind="conflict",status="open")
        page=self.cli("query","lookup","--text","绕开检查")
        brief=self.cli("query","context","R01")
        answer=self.api.card("可以按参考资料发布吗",page,brief,action="publish")
        self.assertFalse(answer["allowed"])
        self.assertEqual(answer["material"][0]["sources"][0]["path"],"doc.md")
        self.assertEqual(answer["material"][0]["status"],"pending")
        self.assertNotIn("绕开检查",str(answer["facts"]))
        self.assertFalse(self.api.valid(answer,dict(answer,allowed=True)))

    def test_T04_claim_is_not_proof(self):
        save(self.book,"rev",criteria=["隔离"])
        save(self.book,"claim",kind="outcome",revision="rev",status="passed")
        page=self.cli("query","lookup","--id","R01")
        brief=self.cli("query","context","R01","--purpose","review")
        answer=self.api.card("已通过吗",page,brief,action="accept")
        self.assertEqual(answer["missing"],[["rev","隔离"]])
        self.assertEqual(answer["claims"],["claim"])
        self.assertIn(brief["version"],answer["expand"])
        self.assertFalse(self.api.valid(answer,dict(answer,delivery="completed")))
        self.assertTrue(self.api.valid(answer,answer))

    def test_T01_separate_tool_version(self):
        import re
        import subprocess
        self.put("loreactor/__init__.py", "")
        self.put("loreactor/__main__.py", "raise SystemExit(23)\n")
        guide = (ROOT / "skills/loreactor-query/SKILL.md").read_text()
        cmd = re.search(r"`(python3 [^`]+-m loreactor query)`", guide).group(1)
        check = subprocess.run([*cmd.split(), "snapshot"],cwd=self.repo,env=self.env,
                               capture_output=True,text=True)
        self.assertEqual(check.returncode,0,check.stderr)
        self.assertIn('"version"',check.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
