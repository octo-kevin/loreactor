"""The reviewed contract must survive the transition from a plan to work."""
import unittest
from pathlib import Path
from types import SimpleNamespace

from task_fixture import TaskCase
from support import ROOT
from loreactor.errors import LoreactorError
from loreactor.gate import prepare
from loreactor.query_snapshot import snapshot
from loreactor.specification import attach, lint_spec


class Approved(TaskCase):
    def setUp(self):
        super().setUp()
        self.approved()
        self.original = self.declared()

    def lint(self, source):
        return lint_spec(self.work, dict(plan="p", task="a", markdown=source))

    def test_T01_disallowed_scope_at_every_entry(self):
        replacement = self.original.replace("可改 web.json", "可改 shared.json")
        self.put("specs/a.md", replacement)
        bad = self.commit()
        prior = self.version()
        call = dict(op="attach", purpose="sdd", path="specs/a.md", commit=bad,
                    uses=[dict(plan="p", task="a", id="R01", scope="web", revision="r", criterion="period")])
        for name, action in [("lint", lambda: self.lint(replacement)),
                             ("attach", lambda: attach(self.work, dict(call, expect=self.version()))),
                             ("prepare", lambda: prepare(self.work, self.request()))]:
            with self.subTest(entry=name):
                with self.assertRaisesRegex(LoreactorError, "SPEC_BOUNDARY") as problem:
                    action()
                self.assertIn("web.json", str(problem.exception.details["expected"]))
                self.assertIn("shared.json", str(problem.exception.details["actual"]))
                self.assertEqual(prior, self.version())
        with self.subTest(entry="restored"):
            self.put("specs/a.md", self.original)
            self.commit()
            self.assertEqual(prepare(self.work, self.request(op="restored"))["status"], "READY")

    def test_T02_change_one_term_at_a_time(self):
        self.assertEqual(self.lint(self.original)["task"], "a")
        for before, after in [("Set the period", "Delete billing"), ("- 保持 shared.json unchanged", ""),
                              ("[web]", "[mobile]"), ("`r`", "`other`"), ("R01 [web]", "R02 [web]"),
                              ("[web] `r` period", "[web] `r` price"),
                              ("- 可改 web.json", "- 可改 web.json\n- 可改 global")]:
            with self.subTest(change=before):
                source = self.original.replace(before, after)
                self.assertNotEqual(source, self.original)
                with self.assertRaisesRegex(LoreactorError, "SPEC_BOUNDARY"):
                    self.lint(source)

    def test_T03_plain_text_is_not_an_approval(self):
        altered = self.original.split("## 任务边界")[0] + "## 任务边界\n\n- web.json\n\n## TDD" + self.original.split("## TDD")[1]
        with self.assertRaisesRegex(LoreactorError, "SPEC_BOUNDARY"):
            self.lint(altered)

    def test_T03_real_prior_handwritten_attachment_and_an_unapproved_edit(self):
        version = snapshot(ROOT, ref="74386bd")
        frozen = SimpleNamespace(frame=lambda _: version)
        path = Path("docs/m4/specs/M4-13.md")
        body = (ROOT / path).read_text(encoding="utf-8")
        args = dict(plan="M4-plan", task="M4-13", markdown=body)
        result = lint_spec(frozen, args)
        self.assertEqual(result["task"], "M4-13")
        self.assertEqual(result["version"], version["operations"]["M4-13-prepare"]["content"]["spec"])
        with self.assertRaisesRegex(LoreactorError, "SPEC_BOUNDARY"):
            lint_spec(frozen, dict(args, markdown=body.replace("在副本", "在生产库")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
