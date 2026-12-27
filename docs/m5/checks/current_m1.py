"""Run one M1-11..13 contract with the current check/3 intake prerequisites.

The old fixture exported immediately after comparison. Supply coverage before its
real export, including the second independent repository in the dangling-owner
test. Neither the product functions nor the historical files are replaced.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
M1 = ROOT / "docs/m1"
sys.path[:0] = [str(ROOT), str(M1 / "tdd"), str(M1 / "acceptance")]

from loreactor import analysis, coverage_gate, coverage_history, semantic
from loreactor.baseline import baseline
from loreactor.batches import export
from loreactor.fragments import inventory
from loreactor.packet import unpack
from loreactor.review import evaluate
from review_fixture import pass_review


def expected_owners(path, n, line):
    """Raw-source expectations for the four tiny fixtures and fixed 8f6744c."""
    if path == "docs/requirements.md":
        if n == 24:
            return ["R10"]  # the unnumbered strict-mode rule
        limits = (55, 71, 87, 95, 115, 123, 134, 144, 150, 166, 182)
        for number, (start, stop) in enumerate(zip(limits, limits[1:]), 1):
            if start <= n < stop:
                return [f"R{number:02}"]
        if 198 <= n <= 204 or 210 <= n <= 218 or 224 <= n <= 230:
            return line.strip("| ").split("|")[-1].strip().split("、")
    if path in ("policy.md", "spec.md") or "/F-01." in path:
        return ["R04"]
    if path == "rules.md" and (n <= 4 or n in (9, 10)):
        return ["R04"]
    if path == "later.md":
        return ["R09"]
    return []


def observe(raw):
    """Freeze source observations before reading the inventory or extracted facts."""
    observations, expected = [], {}
    for source in raw["files"]:
        path = source["path"]
        for n, line in enumerate(source["lines"], 1):
            if not line.strip():
                continue
            owners = expected_owners(path, n, line)
            key = f"{path}#{n}"
            expected[key] = owners
            kind = "constraint" if owners else "context"
            if "/F-01." in path:
                kind = "reference"
            observations.append(dict(id=key, path=path, start=n, end=n, scope="project", kind=kind,
                                     meaning="Check " + (", ".join(owners) or "source context")))
    return semantic.freeze(raw, "fixture-reader", observations), expected


def annotate(repo, raw):
    """Read the committed facts independently of the review's synthetic alternatives."""
    commit = raw["commit"]
    facts = baseline(commit, repo)["facts"]
    sources = {s["path"]: s["lines"] for s in raw["files"]}
    specs = {f["value"]["task"]: f["value"]["requirements"] for f in facts
             if f["kind"] == "attachment" and f["value"]["slot"] == "specs"}
    points, positions, attachments = [], {}, {}

    def add_point(key, source, role, owners):
        path, start, end = source["path"], source["start"], source["end"]
        material = "\n".join(sources[path][start - 1:end])
        points.append(dict(id=key, target=key, claim=material, requirements=owners, role=role,
                           scope="project", conditions="pinned sample", exceptions=[]))
        for line in range(start, end + 1):
            positions[path, line] = key

    for fact in facts:
        key, kind, source = fact["id"], fact["kind"], fact["source"]
        if kind == "requirement":
            add_point(key, source, "rule", [key])
        elif kind == "scenario":
            add_point(key, source, "observation", fact["value"]["requirements"])
        elif kind == "attachment":
            # Task files are intact inputs linked through their SDD. Copying the
            # test body into an independent knowledge claim would publish it.
            attachments[source["path"]] = specs[fact["value"]["task"]]
    for n, line in enumerate(sources.get("docs/requirements.md", []), 1):
        if line.startswith("**工具采用严格模式。**"):
            add_point("strict", dict(path="docs/requirements.md", start=n, end=n), "rule", ["R10"])

    items = []
    for file in inventory(commit, repo)["files"]:
        path = file["path"]
        if path in attachments and [p["kind"] for p in file["fragments"]] != ["whole"]:
            raise AssertionError(("split attachment", path))
        for fragment in file["fragments"]:
            start, end = fragment["start"], fragment["end"]
            keys = sorted({positions[path, n] for n in range(start, end + 1) if (path, n) in positions})
            items.append(dict(fragment=fragment["id"], points=keys,
                              quote="\n".join(sources[path][start - 1:end]),
                              disposition="extract" if keys else "reference",
                              importance="critical" if keys else "reference",
                              reason="located source fact" if keys else "supporting material"))
    return dict(commit=commit, actor="fixture-extractor", knowledge=points, items=items), attachments


def coverage_inputs(repo, commit):
    raw = semantic.isolate(commit, repo)
    blind, expected = observe(raw)
    note, attachments = annotate(repo, raw)
    result = analysis.analyze(commit, note, repo)
    locations = {}
    for key, entry in result["items"].items():
        for n in range(entry["start"], entry["end"] + 1):
            locations[entry["path"], n] = key
    answers = []
    for obs in blind["observations"]:
        key = locations[obs["path"], obs["start"]]
        refs = result["items"][key]["points"]
        owners = sorted({owner for ref in refs for owner in result["knowledge"][ref]["requirements"]})
        if obs["kind"] == "reference":
            if refs:
                raise AssertionError(("attachment promoted to knowledge", obs["path"]))
            owners = attachments[obs["path"]]
        if owners != expected[obs["id"]]:
            raise AssertionError((obs["id"], expected[obs["id"]], owners))
        answers.append(dict(observation=obs["id"], fragment=key, points=refs, impact=owners,
                            verdict="match" if refs else "reference", reason="source and owners checked"))
    review = dict(actor=blind["actor"], seal=blind["seal"], analysis_id=result["analysis_id"],
                  results=answers)
    checked = semantic.compare(blind, result, review)
    if (not answers or not note["knowledge"] or checked["gaps"] or checked["unobserved"]
            or checked["findings"] or set(checked["checked"]) != result["items"].keys()):
        raise AssertionError("incomplete source comparison")
    history = coverage_history.track(commit, repo, notes=[note])
    return dict(history=history["id"], note=note, audit=dict(blind=blind, answers=review))


def covered_export(book, **options):
    """The only extra fixture step is to attach coverage before sealing records."""
    rows = {r["op_id"]: r for r in book.all()}
    uid, = [key for key, row in rows.items() if row["kind"] == "review"]
    prior = coverage_gate.active(rows)
    if prior is None:
        data = coverage_inputs(book.repo, rows[uid]["content"]["commit"])
    else:
        # Resolving R04 restores an approved owner. Re-evaluate the same frozen
        # evidence and preserve the superseded receipt and both decisions.
        saved = unpack(rows, prior, coverage_gate.KIND)
        data = {k: saved[k] for k in ("history", "note", "audit")}
    receipt = coverage_gate.attach(book, review=uid, supersedes=prior, **data)
    unresolved = evaluate(list(rows.values()), uid)["unresolved"]
    blocked = {owner for issue in unresolved for owner in issue["affects"]}
    for finding in receipt["findings"]["blocking"]:
        # Pending claims may name a disputed owner. The real check must still
        # reject this receipt until review and a new coverage assessment.
        affected = set(finding["affects"])
        if finding["kind"] != "unknown_owner" or not affected or not affected <= blocked:
            raise AssertionError(finding)
    return export(book, **options)


def current_contract(task):
    spec = importlib.util.spec_from_file_location("original", M1 / "tdd" / (task + ".py"))
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    if task == "M1-13":
        import handoff

        class Handoff(original.Handoff):
            def test_T01_transfer_clean_sample_and_recover_without_original_state(self):
                super().test_T01_transfer_clean_sample_and_recover_without_original_state()
                delivery = self.base / "delivery"
                result = json.loads((delivery / "report.json").read_bytes())
                sample = json.loads((M1 / "evidence/M1-13.json").read_bytes())["samples"]["fixed"]
                self.assertEqual(result["source"], sample["source"])
                self.assertEqual(result["r04_revisions"], sample["r04_revisions"])
                adoption = sample["principles"]
                self.assertEqual(result["principles"], dict.fromkeys(adoption["ids"], adoption["adoption"]))
                audit = handoff.audit_pages(result, delivery / "view")
                self.assertEqual(audit["page_membership_checks"], sample["membership_checks"])

        return handoff, Handoff
    if task == "M1-12":
        return original, original.Views

    class CommitChecks(original.CommitChecks):
        def test_T02_fixes_in_current_index_are_not_blocked_by_old_head(self):
            # Original T02 names check/2 literally. Keep every business assertion.
            self.git("commit", "-qm", "test-import historical unresolved records")
            old = self.git("rev-parse", "HEAD")
            for item in self.issues:
                pass_review(self.book, item)
            self.stage(covered_export(self.book))
            report = self.cli("check", "--staged")
            self.assertEqual(report["review"], self.uid)
            self.assertEqual(report["rule"], "check/3")
            self.assertTrue(report["coverage"]["review"])
            failure = self.cli("check", "--ref", old, error="CHECK_FAILED")
            self.assertNotIn("approved", failure)
            self.assertEqual([p["code"] for p in failure["problems"]].count("UNRESOLVED"), 2)

    return original, CommitChecks


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["M1-11", "M1-12", "M1-13"])
    fixture, contract = current_contract(parser.parse_args().task)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(contract)
    # Scope the extra prerequisite to the test module's imported name.
    # CLI checks, the actual export and the isolated Git hook run unchanged.
    with patch.object(fixture, "export", new=covered_export):
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.testsRun and result.wasSuccessful() and not result.skipped else 1)
