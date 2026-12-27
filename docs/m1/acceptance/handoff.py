"""M1-13. Exercise isolated product handoff. Never write to the supplied Git repository."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil

from isolated import ROOT, git, isolated
from loreactor.baseline import baseline
from loreactor.batches import export
from loreactor.check import check
from loreactor.codec import digest
from loreactor.compare import compare
from loreactor.errors import LoreactorError
from loreactor.journal import Journal
from loreactor.render import render
from loreactor.replay import history_state, replay
from loreactor.restore import inspect_ref, restore_ref
from loreactor.review import begin, evaluate
from loreactor.snapshot import pin


def pages(path):
    return {str(p.relative_to(path)): sha256(p.read_bytes()).hexdigest() for p in path.rglob("*.md")}


def stage(repo, book):
    plan = export(book)
    git(repo, "add", "--", plan["manifest"], *(p["file"] for p in plan["parts"]))
    return plan["manifest"]


def calibration():
    with isolated("aaf05b2") as (repo, commit):
        initial = replay(commit, repo)
        split, = [f for f in initial["facts"] if f["id"] == "R04"]
        assert "不会自动产生子需求" in str(split["value"])
        return {"commit": commit, "source": split["source"], "result": "R04 split boundary found"}


def refresh(report, source, ref):
    current = pin(ref, source)
    report["current"] = current
    report["up_to_date"] = current == report["source"]
    report["increment"] = [p for p in git(source, "diff", "--no-renames", "--name-only", "-z",
                                          report["source"], current).split("\0") if p]
    return report


def evidence(history, end, book, uid):
    changes = compare(history, end)
    result = evaluate(book.all(), uid)
    revisions = [f["source"] for row in book.all() if row["kind"] == "history.document"
                 for f in row["content"]["revisions"] if f["id"] == "R04"]
    facts = end["facts"]
    return {
        "source": end["commit"], "steps": len(history["steps"]), "run": history["run"],
        "rule": history["rule"], "baseline_rule": end["rule"], "review": uid,
        "inputs": changes["inputs"], "covered": [v["path"] for v in end["inputs"]],
        "coverage": [{"path": v["path"], "role": v["role"], "state": v["state"]}
                     for v in end["coverage"]],
        "requirements": [f["id"] for f in facts if f["kind"] == "requirement"],
        "principles": end["approval"], "r04_revisions": revisions,
        "r10": [f for f in facts if f["id"] == "R10"],
        "scenarios": [{"id": f["id"], "source": f["source"], "status": f["status"], **f["value"]}
                      for f in facts if f["kind"] == "scenario"],
        "artifacts": [{"id": f["id"], **f["value"]} for f in facts if f["kind"] == "attachment"],
        "differences": changes["differences"], "evidence_gaps": len(changes["advisories"]),
        "questions": history["questions"], "checks": [], "handed_off": False,
        "remaining": result["unresolved"], "resolved": result["resolved"],
    }


def recover(repo, head, book, history, report, view):
    """A fresh worktree uses only records. No call to replay or baseline extraction."""
    fresh = repo.parent / "fresh"
    git(repo, "worktree", "add", "-q", "--detach", str(fresh), head)
    empty = not (fresh / ".loreactor/local").exists()
    imported = restore_ref(head, fresh)
    rows = Journal(fresh).all()
    state = history_state(rows, report["run"])
    checked = check(fresh, ref=head)
    restored = repo.parent / "restored"
    render(restored, repo=fresh, ref=head, checked=checked)
    approval = evaluate(rows, report["review"])
    original = evaluate(book.all(), report["review"])
    # Restoring the same final fact does not demonstrate that its intermediate edits survived.
    sequence = {step["commit"]: step["index"] for step in state["steps"]}
    restored_edits = [fact["source"] for row in rows if row["kind"] == "history.document"
                      for fact in row["content"]["revisions"] if fact["id"] == "R04"]
    restored_edits.sort(key=lambda source: sequence[source["commit"]])
    if report["r04_revisions"] != restored_edits:
        raise ValueError("R04 history differs from the restored ledger")
    equal = {
        "operations": {r["op_id"]: r for r in rows} == inspect_ref(head, repo)["operations"]
                      == {r["op_id"]: r for r in book.all()},
        "facts": state["facts"] == history["facts"],
        "sources": state["coverage"] == history["coverage"],
        "unresolved": approval["unresolved"] == original["unresolved"],
        "gaps": approval["advisories"] == original["advisories"],
        "review": approval == original, "pages": pages(restored) == pages(view),
        "binding": checked["binding"] == report["binding"],
    }
    assert empty and all(equal.values()) and imported["imported"] == len(rows)
    assert git(fresh, "status", "--porcelain") == ""
    return {"started_empty": empty, "imported": imported["imported"], "equal": equal,
            "files": len(pages(restored)), "pages_digest": digest(pages(restored))}


def run(source, ref, *, notes=None, after_pin=None, repair=None, output=None):
    source = Path(source).resolve()
    tip = pin(ref, source)
    if output is not None:
        output = Path(output).resolve()
        if output.exists() or source in output.parents or output == source:
            raise ValueError("Choose a new output folder outside the source repository")
    if after_pin:
        after_pin()
    with isolated(tip, source) as (repo, commit):
        assert commit == tip and not (repo / ".loreactor").exists()
        frozen = repo.parent / "frozen"
        git(repo, "worktree", "add", "-q", "--detach", str(frozen), commit)
        history = replay(commit, repo, notes=notes)
        end = baseline(commit, frozen)
        assert not (frozen / ".loreactor/local").exists()
        book = Journal(repo)
        uid = begin(book, history, end)
        report = evidence(history, end, book, uid)
        report["batches"] = [stage(repo, book)]
        try:
            staged = check(repo, staged=True)
        except LoreactorError as exc:
            if exc.code != "CHECK_FAILED":
                raise
            report["checks"].append("blocked")
            report["problems"] = exc.details["problems"]
            if not repair:
                return refresh(report, source, ref)
            repair(book, report["remaining"])
            report["batches"].append(stage(repo, book))
            staged = check(repo, staged=True)
        report["checks"].append("passed")
        git(repo, "commit", "-qm", "test-seal isolated intake evidence", "-m",
            "- Preserve verified operations for fresh worktree recovery")
        head = pin("HEAD", repo)
        checked = check(repo, ref=head)
        assert checked["binding"] == staged["binding"]
        view = repo.parent / "view"
        rendered = render(view, repo=repo, ref=head, checked=checked)
        report.update(operations=len(book.all()), binding=checked["binding"], delivery=head,
                      tree=checked["snapshot"]["tree"], render_rule=rendered["rule"],
                      pages=rendered["pages"], remaining=checked["unresolved"], resolved=checked["resolved"])
        report["recovery"] = recover(repo, head, book, history, report, view)
        report["handed_off"] = True
        refresh(report, source, ref)
        if output:
            output.mkdir(parents=True)
            bundle = output / "records.bundle"
            git(repo, "bundle", "create", str(bundle), "HEAD")
            assert git(repo, "bundle", "list-heads", str(bundle)).split()[0] == head
            shutil.copytree(view, output / "view")
            (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                 encoding="utf-8")
        return report


def audit_pages(report, view):
    """Compare the two known samples directly against the source and each rendered page."""
    commit = report["source"]
    raw = git(ROOT, "show", commit + ":docs/requirements.md").splitlines()
    pages_by_id = {k: (view / v).read_text(encoding="utf-8") for k, v in report["pages"].items()}
    headings = {}
    for number, line in enumerate(raw, 1):
        if line.startswith("### R"):
            name, title = line[4:].split(" ", 1)
            assert pages_by_id[name].splitlines()[2] == "# " + name + " " + title
            headings[name] = number
    assert set(headings) == set(report["requirements"])
    assert "不会自动产生子需求" in pages_by_id["R04"]
    assert "父分支已提交的记录" in pages_by_id["R10"]
    mapped = {}
    for case in report["scenarios"]:
        row = case["source"]["start"]
        before = [field.strip() for field in raw[row - 1].strip("|").split("|")]
        assert before == [case["given"], case["expected"], "、".join(case["requirements"])]
        assert row not in mapped
        mapped[row] = case["id"]
        for name, body in pages_by_id.items():
            linked = name in case["requirements"]
            assert body.count("- **待验证**　" + case["given"] + "\n") == int(linked)
            if linked:
                assert "  - 预期　" + case["expected"] + "\n" in body
    assert len(mapped) == 23
    decision = git(ROOT, "show", commit + ":docs/design-principles.md").splitlines()
    index = (view / "index.md").read_text(encoding="utf-8")
    for name, source in report["principles"].items():
        assert "P01–P10" in decision[source["start"] - 1]
        assert "已采纳" in decision[source["start"] - 1]
        assert index.count("### " + name + " ") == 1
    return {"requirement_lines": headings, "scenario_lines": sorted(mapped),
            "page_membership_checks": len(pages_by_id) * len(mapped)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mainline", default="develop")
    args = parser.parse_args()
    initial = pin(args.mainline, ROOT)
    print("calibration", calibration())
    for name, ref in (("fixed", "8f6744c"), ("develop", initial)):
        path = args.output / name
        report = run(ROOT, ref, output=path)
        if name == "develop":
            refresh(report, ROOT, args.mainline)
        print(name, report["source"], report["checks"], report["remaining"])
        assert report["handed_off"] and not report["remaining"]
        assert report["requirements"] == [f"R{i:02}" for i in range(1, 11)]
        if name == "fixed":
            sample = json.loads((ROOT / "docs/m1/evidence/M1-13.json").read_bytes())["samples"][name]
            if report["r04_revisions"] != sample["r04_revisions"]:
                raise ValueError("missing historical R04 revisions")
        assert set(report["principles"]) == {f"P{i:02}" for i in range(1, 11)}
        assert len(report["scenarios"]) == 23 and sum(len(s["requirements"]) for s in report["scenarios"]) == 60
        assert all(s["status"] == "expected" for s in report["scenarios"])
        assert all(ref in report["pages"] for row in report["scenarios"] for ref in row["requirements"])
        assert "父分支已提交的记录" in str(report["r10"])
        assert report["evidence_gaps"] >= 23
        report["audit"] = audit_pages(report, path / "view")
        (path / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                          encoding="utf-8")
        print(report["steps"], "steps", report["operations"], "operations", report["recovery"])


if __name__ == "__main__":
    main()
