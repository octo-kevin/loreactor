"""M1-11. Enforce the same checks on staged bytes and immutable Git trees."""

import json
import shlex
import subprocess
import sys
import unittest

from support import RepoCase
from review_fixture import begin, competing, pass_review
from loreactor.batches import export, plan_batch
from loreactor.codec import canonical
from loreactor.journal import Journal
from loreactor.review import evaluate


class CommitChecks(RepoCase):
    def setUp(self):
        super().setUp()
        self.notes = competing(self.repo, self.git)
        self.book = Journal(self.repo)
        self.uid = begin(self.repo, self.notes)
        self.issues = evaluate(self.book.all(), self.uid)["unresolved"]
        self.initial = export(self.book, max_lines=4)
        self.stage(self.initial)

    def stage(self, plan):
        self.git("add", "--", plan["manifest"], *(p["file"] for p in plan["parts"]))

    def fingerprint(self):
        index = self.repo / ".git/index"
        return (self.git("rev-parse", "HEAD"), index.read_bytes(),
                {str(p.relative_to(self.repo)): p.read_bytes() for p in self.repo.rglob("*")
                 if p.is_file() and ".git" not in p.parts})

    def failed(self, *options):
        before = self.fingerprint()
        body = self.cli("check", "--staged", *options, error="CHECK_FAILED")
        self.assertEqual(self.fingerprint(), before)
        self.assertNotIn("approved", body)
        self.assertTrue(body["snapshot"]["tree"])
        return body["problems"]

    def blocked(self):
        return [p["scope"] for p in self.failed() if p["code"] == "UNRESOLVED"]

    def test_T01_workspace_is_not_the_index(self):
        self.assertCountEqual(self.blocked(), ["web", "app"])
        updates = []
        for item in self.issues:
            pass_review(self.book, item)
            updates.append(export(self.book))
        self.assertCountEqual(self.blocked(), ["web", "app"])
        self.stage(updates[0])
        self.assertEqual(self.blocked(), [self.issues[1]["scope"]])
        self.stage(updates[1])
        self.assertTrue(self.cli("check", "--staged")["approved"])

    def test_T02_fixes_in_current_index_are_not_blocked_by_old_head(self):
        self.git("commit", "-qm", "test-import historical unresolved records")
        old = self.git("rev-parse", "HEAD")
        for item in self.issues:
            pass_review(self.book, item)
        self.stage(export(self.book))
        report = self.cli("check", "--staged")
        self.assertEqual(report["review"], self.uid)
        self.assertEqual(report["rule"], "check/2")
        failure = self.cli("check", "--ref", old, error="CHECK_FAILED")
        self.assertNotIn("approved", failure)
        self.assertEqual([p["code"] for p in failure["problems"]].count("UNRESOLVED"), 2)

    def test_T03_selection_missing_extra_different_and_incomplete_files(self):
        self.git("restore", "--staged", "--", self.initial["parts"][0]["file"])
        self.assertIn("MISSING_PART", [p["code"] for p in self.failed()])
        self.stage(self.initial)
        for item in self.issues:
            pass_review(self.book, item)
        sealed = export(self.book)
        self.assertIn("MISSING_OPERATIONS", [p["code"] for p in self.failed()])
        self.stage(sealed)
        self.assertIn("EXTRA_OPERATIONS", [p["code"] for p in self.failed("--batch", self.initial["batch"])])
        rows = [row for row in self.book.uncommitted() if row["kind"] in ("decision", "recheck")]
        rows[-1]["content"]["evidence"] = "changed"
        different, pieces = plan_batch(rows, sealed["batch"], 1000, 1024*1024)
        self.put(different["manifest"], canonical(different) + b"\n")
        for part, piece in zip(different["parts"], pieces):
            self.put(part["file"], piece)
        self.stage(different)
        self.assertIn("CHANGED_OPERATIONS", [p["code"] for p in self.failed()])

    def test_T04_index_and_commit_share_tree_and_approval_without_sqlite(self):
        for item in self.issues:
            pass_review(self.book, item)
        self.stage(export(self.book))
        before = self.fingerprint()
        index = self.cli("check", "--staged")
        self.assertEqual(self.fingerprint(), before)
        self.git("commit", "-qm", "test-save complete intake")
        head = self.git("rev-parse", "HEAD")
        fresh = self.base / "fresh"
        self.git("worktree", "add", "-q", "--detach", str(fresh), head)
        (fresh / "policy.md").write_text("dirty", encoding="utf-8")
        tree = self.cli("check", "--ref", head, repo=fresh)
        self.assertFalse((fresh / ".loreactor/local").exists())
        self.assertEqual(tree["snapshot"]["commit"], head)
        self.assertEqual(index["snapshot"]["tree"], self.git("rev-parse", "HEAD^{tree}"))
        self.assertEqual(tree["snapshot"]["tree"], index["snapshot"]["tree"])
        self.assertEqual(tree["approved"], index["approved"])
        self.assertEqual(tree["binding"], index["binding"])
        self.put("policy.md", "changed after review")
        self.git("add", "--", "policy.md")
        self.assertIn("SOURCE_CHANGED", [p["code"] for p in self.failed()])

    def test_T04_intent_to_add_is_not_part_of_the_proposed_tree(self):
        for item in self.issues:
            pass_review(self.book, item)
        self.stage(export(self.book))
        before = self.cli("check", "--staged")
        self.put("draft", "untracked text")
        self.git("add", "-N", "draft")
        index = self.fingerprint()
        after = self.cli("check", "--staged")
        self.assertEqual(before, after)
        self.assertEqual(index, self.fingerprint())

    def test_T03_unattached_conflict_does_not_disappear(self):
        for item in self.issues:
            pass_review(self.book, item)
        self.book.append([self.book.operation("stray", "conflict", {"target": "unreviewed"})])
        self.stage(export(self.book))
        self.assertIn("UNBOUND_RECORD", [p["code"] for p in self.failed()])

    def test_T04_unknown_review_is_not_success(self):
        self.cli("check", "--ref", "HEAD", error="CHECK_FAILED")
        self.git("restore", "--staged", "--", ".loreactor/records")
        self.assertIn("REVIEW_REQUIRED", [p["code"] for p in self.failed()])

    def test_T01_A01_real_pre_commit_hook_in_a_temporary_repo(self):
        hooks = self.repo / ".git/hooks"
        hooks.mkdir(exist_ok=True)
        hook = hooks / "pre-commit"
        hook.write_text("#!/bin/sh\nexec " + shlex.quote(sys.executable) +
                        " -B -S -m loreactor check --staged >/dev/null\n", encoding="utf-8")
        hook.chmod(0o755)
        codes = []

        def attempt(count):
            result = subprocess.run(["git", "commit", "-qm", "test-submit intake"],
                                    cwd=self.repo, env=self.env, capture_output=True,
                                    encoding="utf-8", timeout=20)
            codes.append(result.returncode)
            if count:
                self.assertNotEqual(result.returncode, 0)
                body = json.loads(result.stderr)
                self.assertEqual(sum(p["code"] == "UNRESOLVED" for p in body["problems"]), count)
            else:
                self.assertEqual(result.returncode, 0, result.stderr)

        attempt(2)
        batches = []
        for item in self.issues:
            pass_review(self.book, item)
            batches.append(export(self.book))
        attempt(2)
        self.stage(batches[0])
        attempt(1)
        self.stage(batches[1])
        attempt(0)
        report = self.cli("check", "--ref", "HEAD")
        self.assertEqual(report["snapshot"]["tree"], self.git("rev-parse", "HEAD^{tree}"))
        print("A01 hook exit codes", codes, "tree verified")

    def test_T03_identical_bytes_as_a_symlink_are_a_different_input(self):
        for item in self.issues:
            pass_review(self.book, item)
        self.stage(export(self.book))
        blob = self.git("rev-parse", "HEAD:policy.md")
        self.git("update-index", "--add", "--cacheinfo", "120000," + blob + ",policy.md")
        problem, = self.failed()
        self.assertEqual((problem["code"], problem["path"]), ("SOURCE_TYPE_CHANGED", "policy.md"))

    def test_T03_validate_relationships_again_after_partial_decisions(self):
        from loreactor.baseline import baseline
        from loreactor.replay import replay
        from loreactor.review import begin as start_review, decide, recheck
        from review_fixture import approval
        fresh = self.base / "standalone"
        self.git("worktree", "add", "-q", "--detach", str(fresh), "HEAD")
        book = Journal(fresh)
        history, end = replay("HEAD", fresh), baseline("HEAD", fresh)
        ref = end["facts"][0]
        end["facts"].extend([dict(ref, id="R06"), dict(ref, id="case", kind="scenario", status="expected",
            value={"given": "ask", "expected": "allowed", "requirements": ["R06"]})])
        uid = start_review(book, history, end)
        for item in evaluate(book.all(), uid)["unresolved"]:
            choice = "history" if item["target"] == "R06" else "baseline"
            decision = decide(book, **approval(item, choice))
            recheck(book, decision, verdict="passed", reviewer="fixture", evidence="each side separately")
        batch = export(book)
        self.git("add", "--", batch["manifest"], *(p["file"] for p in batch["parts"]), repo=fresh)
        result = self.cli("check", "--staged", repo=fresh, error="CHECK_FAILED")
        dangling, = result["problems"]
        self.assertEqual((dangling["code"], dangling["target"], dangling["missing"]),
                         ("DANGLING_OWNER", "case", ["R06"]))

    def test_T04_added_derived_markdown_is_excluded_but_originals_are_protected(self):
        for item in self.issues:
            pass_review(self.book, item)
        self.stage(export(self.book))
        generated = "<!-- generated by loreactor render/1 -->\n# R66 Example\n"
        self.put("preview/index.md", generated)
        self.git("add", "--", "preview/index.md")
        self.assertTrue(self.cli("check", "--staged")["approved"])
        self.put("policy.md", generated)
        self.git("add", "--", "policy.md")
        problem, = self.failed()
        self.assertEqual((problem["code"], problem["path"]), ("SOURCE_CHANGED", "policy.md"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
