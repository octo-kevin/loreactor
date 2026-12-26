"""Offline experiments for Loreactor's domain model, not a product parser or CLI."""

import json
import os
import re
import subprocess
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[2]
# Pin the four versions of docs/requirements.md by Git blob, independent of HEAD.
SNAPSHOTS = ("98f85bf42123", "b829419ee1bc", "0385996594e3", "d4a0733066b8")


def git(directory, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    command = ["git", "-c", "user.name=Model experiment", "-c", "user.email=test@example.invalid"]
    return subprocess.check_output([*command, *args], cwd=directory, env=env, encoding="utf-8").strip()


def snapshot(blob):
    return git(ROOT, "cat-file", "blob", blob)


def read_sections(text):
    # Only the headings and acceptance tables in the four pinned documents.
    sections = re.findall(r"^### (R\d+) (.*?)(?=^##|\Z)", text, re.M | re.S)
    cases = re.findall(r"^\| ([^|\n]+) \| ([^|\n]+) \| (R\d+(?:、R\d+)*) \|$",
                       text.split("### 验收场景")[1], re.M)
    links = {}
    for given, expected, refs in cases:
        for ref in refs.split("、"):
            links.setdefault(ref, set()).add((given, expected))
    if len(dict(sections)) != len(sections):
        raise ValueError("Duplicate requirement ID")
    return dict(sections), cases, links


def competing(edits):
    """Compare explicitly aligned rules from one base, ignoring order and file names."""
    values = {}
    for requirement, rule, scope, value in edits:
        values.setdefault((requirement, rule, scope), set()).add(value)
    return {key for key, choices in values.items() if len(choices) > 1}


def parent_results(tree, branch, revision):
    """Read results for one input revision without switching the caller's checkout."""
    parent = git(tree, "rev-parse", "--verify", f"refs/heads/{branch}")
    path = f"checks/{revision}.json"
    if not git(tree, "ls-tree", "--name-only", parent, "--", path):
        return {}
    return json.loads(git(tree, "show", f"{parent}:{path}"))


def can_start(results, scope):
    return results.get(scope) == "passed"


def split_obligations(required, proposed, trigger, approved):
    """A human can request a split or flag ambiguity. Both need a reviewed plan."""
    if trigger not in {"request", "unclear"} or not approved:
        return {"R07": required}
    if set().union(*proposed.values()) != required:
        raise ValueError("The split changed the acceptance scope")
    return proposed


class ModelExperiments(unittest.TestCase):
    def test_history_and_scenario_links(self):
        previous, prior_links = {}, {}
        changes = []
        for blob in SNAPSHOTS:
            current, cases, links = read_sections(snapshot(blob))
            self.assertEqual(set(current), set(links))
            self.assertEqual(len(cases), len(set(cases)))
            added = sorted(current.keys() - previous.keys())
            edited = sorted(r for r in previous if previous[r] != current[r])
            missed = sorted(r for r in previous if r not in edited and links[r] != prior_links[r])
            changes.append((len(current), len(cases), missed))
            print(
                f"\n{blob}: {len(current)} requirements, {len(cases)} cases, "
                f"new={added}, edited={edited}, unchanged with changed cases={missed}"
            )
            previous, prior_links = current, links
        self.assertEqual(sum(map(len, prior_links.values())), 60)
        self.assertEqual(changes, [
            (8, 6, []), (9, 11, ["R04", "R08"]), (10, 21, ["R02", "R06"]),
            (10, 23, ["R02", "R03", "R05"]),
        ])

    def test_batch_decision_scope(self):
        # "The rest as proposed" refers to the reviewed list, minus the split exception.
        options = ("split", "knowledge", "rule", "change", "decision", "boundary", "conflict", "view")
        reviewed = dict.fromkeys(options, 1)
        approved = set(reviewed.items()) - {("split", 1)}
        approved.add(("split", 2))
        revised = dict(reviewed, split=2, boundary=2, storage=1)
        self.assertNotIn(("split", 1), approved)
        self.assertEqual(set(revised.items()) - approved, {("boundary", 2), ("storage", 1)})

    def test_split_and_evidence(self):
        criteria = {"display", "isolation"}
        proposal = {"preview": {"display"}, "protection": {"isolation"}}
        for trigger, approved in [("two-tasks", True), ("unclear", False), ("request", False)]:
            self.assertEqual(
                split_obligations(criteria, proposal, trigger, approved), {"R07": criteria}
            )
        with self.assertRaises(ValueError):
            split_obligations(criteria, {"preview": {"display"}}, "request", True)
        children = split_obligations(criteria, proposal, "request", True)
        self.assertEqual(children, split_obligations(criteria, proposal, "unclear", True))
        evidence = {("preview", 1, "build-A"): {"display"}}

        def missing(revision, build):
            gaps = set()
            for child, required in children.items():
                gaps.update(required - evidence.get((child, revision, build), set()))
            return gaps

        self.assertEqual(missing(1, "build-A"), {"isolation"})
        self.assertEqual(missing(1, "build-B"), criteria)
        self.assertEqual(missing(2, "build-A"), criteria)

    def test_correction_and_retirement(self):
        # Simulated R07 history. Reinstating an earlier value must preserve revisions.
        history = ["same-tree", "all-trees", "same-tree", None]
        by_value = {value: rev for rev, value in enumerate(history, 1)}
        self.assertEqual(by_value[history[0]], 3)  # would misattribute the first run
        task_revision = 1
        self.assertEqual(history[task_revision - 1], "same-tree")
        self.assertNotEqual(task_revision, by_value["same-tree"])
        self.assertIsNone(history[-1])

    def test_rule_scope_and_order(self):
        web = ("report", "default", "web", 7)
        mobile = ("report", "default", "mobile", 14)
        other_web = ("report", "default", "web", 14)
        for a, b in [(web, mobile), (mobile, web), (web, web)]:
            self.assertFalse(competing([a, b]))
        for a, b in [(web, other_web), (other_web, web)]:
            self.assertEqual(competing([a, b]), {web[:3]})
        # Equality of scope misses an overlapping rule, even with matching fact IDs.
        both = ("report", "default", "all", 30)
        self.assertFalse(competing([web, both]))
        expanded = [("report", "default", s, 30) for s in ("web", "mobile")]
        self.assertEqual(competing([web, *expanded]), {web[:3]})

    def test_real_git_merge_and_early_checkout(self):
        # The real R04 clarification versus a fictional proposal in a separate file.
        with TemporaryDirectory() as tmp:
            repo, left, right, early = [Path(tmp, name) for name in ("repo", "a", "b", "early")]
            repo.mkdir()
            branch = f"codex/{date.today():%Y%m%d}-test-domain"
            git(repo, "init", "-q", "-b", branch)
            requirement = "requirements.md"
            before, after = map(snapshot, SNAPSHOTS[-2:])
            (repo / requirement).write_text(before, encoding="utf-8")
            git(repo, "add", "--", requirement)
            git(repo, "commit", "-qm", "docs-record the baseline")
            for tree in (left, right):
                git(repo, "worktree", "add", "-q", "-b", f"{branch}-{tree.name}", str(tree), "HEAD")
            (left / requirement).write_text(after, encoding="utf-8")
            self.assertIn("默认保留一个需求点", (left / requirement).read_text(encoding="utf-8"))
            self.assertEqual((right / requirement).read_text(encoding="utf-8"), before)

            key = ("R04", "split", "requirements")
            for tree, choice in [(left, "ask-human"), (right, "auto-by-test")]:
                name = tree.name + ".json"
                (tree / name).write_text(json.dumps([*key, choice]), encoding="utf-8")
                git(tree, "add", "--", requirement, name)
                git(tree, "commit", "-qm", f"docs-record the {choice} rule")
                git(repo, "merge", "-q", "--no-edit", f"{branch}-{tree.name}")

            self.assertEqual(git(repo, "status", "--porcelain"), "")
            self.assertEqual(len(git(repo, "show", "-s", "--format=%P").split()), 2)
            merged = git(repo, "rev-parse", "HEAD")
            git(repo, "worktree", "add", "-q", "--detach", str(early), merged)
            scope = ".".join(key)
            self.assertFalse(can_start(parent_results(early, branch, merged), scope))
            edits = [json.loads(p.read_text(encoding="utf-8")) for p in early.glob("*.json")]
            self.assertEqual(competing(edits), {key})

            marker = f"checks/{merged}.json"
            (repo / "checks").mkdir()
            results = {scope: "conflict", "unrelated": "passed"}
            (repo / marker).write_text(json.dumps(results), encoding="utf-8")
            # An uncommitted result in the parent's worktree is not in its Git ref.
            self.assertEqual(parent_results(early, branch, merged), {})
            git(repo, "add", "--", marker)
            git(repo, "commit", "-qm", "docs-record the conflict after checkout")
            self.assertTrue((repo / marker).is_file())
            self.assertFalse((early / marker).exists())
            observed = parent_results(early, branch, merged)
            self.assertEqual(observed, results)
            self.assertTrue(can_start(observed, "unrelated"))
            self.assertFalse(can_start(observed, scope))

            # A passing result for the correction does not clear the earlier conflict.
            (repo / "resolution").write_text("ask-human", encoding="utf-8")
            git(repo, "add", "--", "resolution")
            git(repo, "commit", "-qm", "docs-append the resolution")
            corrected = git(repo, "rev-parse", "HEAD")
            passed = f"checks/{corrected}.json"
            (repo / passed).write_text(json.dumps({scope: "passed"}), encoding="utf-8")
            git(repo, "add", "--", passed)
            git(repo, "commit", "-qm", "docs-record the verified correction")
            self.assertTrue(can_start(parent_results(early, branch, corrected), scope))
            self.assertEqual(parent_results(early, branch, merged)[scope], "conflict")
            self.assertEqual(git(early, "rev-parse", "HEAD"), merged)
            self.assertEqual(git(early, "status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
