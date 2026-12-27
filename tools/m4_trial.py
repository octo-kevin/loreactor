"""Build a disposable integration example. All votes belong to this example alone."""
from datetime import date, datetime, timezone
from hashlib import sha256
from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory

from loreactor import ci, cross, legacy, materials, project, resolution, team_view
from loreactor.codec import canonical, digest
from loreactor.merge_candidates import compare
from loreactor.workspace import Workspace, event


def _git(repo, *args):
    return subprocess.check_output(
        ["git", "-c", "user.name=Example", "-c", "user.email=example@example.invalid",
         "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgSign=false", *args],
        cwd=repo, text=True).strip()


def _commit(repo, title, *paths):
    _git(repo, "add", "--", *paths)
    _git(repo, "diff", "--cached", "--check")
    change = _git(repo, "diff", "--cached")
    if not change or ".loreactor/local/" in change:
        raise ValueError("unexpected trial files")
    _git(repo, "commit", "-qm", "test-" + title, "-m", "- Save the isolated handoff example", "--", *paths)
    return _git(repo, "rev-parse", "HEAD")


def _configure(repo, branch):
    path = cross.directory(repo)
    path.mkdir(exist_ok=True)
    (path / "checks.json").write_bytes(canonical(
        dict(schema="cross/1", repository="example/handbook", parent="refs/heads/" + branch, checks=[])))


def _revision(key, scope, days, prior=None, owner="R"):
    # Typed inputs keep this drill about merging and recovery. They are synthetic.
    return event(key, "revision", dict(id=owner, scope=scope, target="period", status="confirmed",
                 rules=[days], criteria=["sample"], supersedes=[prior] if prior else []), baseline=prior)


def _add(work, *rows):
    result = work.append(rows, expect=work.frame()["version"], seal=True)
    if result["state"] != "sealed":
        raise ValueError("unsealed example")


def _call(work, fn, **body):
    return fn(work, dict(body, expect=work.frame()["version"], at=datetime.now(timezone.utc).isoformat()))


def _intake(repo, work, base, old):
    _git(repo, "merge", "-q", "--no-ff", "-m", "test-receive the earlier branch", old)
    receipt = []
    def observe():
        result = legacy.scan(repo, base)
        item, = result["items"]
        receipt.append(dict(commit=result["after"], path=item["new"]["path"], blob=item["new"]["version"],
                            **{k:item[k] for k in ("key", "status", "blocking", "points", "reviews")}))
        return item
    first = observe()
    change = dict(before=base, key=first["key"])
    capture = _call(work, legacy.capture, **change, purpose="check incoming example", requirements=["R"])
    observe()
    part, = first["fragments"]
    _call(work, materials.learn, op="example-read", use=capture["use"], fragment=part["id"],
          position="footnote line one", claim="The date is illustrative", conditions="example only")
    _call(work, legacy.review, **change, actor="example reviewer", mode="retain", decisions=[],
          proof="The footnote gives a date and does not set the period.")
    work.seal()
    _commit(repo, "review the sample footnote", ".loreactor/records")
    observe()
    checks = [ci.check_commit(repo, repository="example/handbook", name="knowledge", base=base,
                              commit=row["commit"], watch=["docs"]) for row in (receipt[0], receipt[-1])]
    return receipt, checks


def _card(report, owner, scope):
    view = report["view"]
    page = view["pages"][view["index"][owner][scope]]
    return dict(status=page["status"], selected=page["selected"], publish=page["allowed"]["publish"],
                reasons=[r["code"] for r in page["reasons"]],
                rules=[rule for f in page["facts"] for rule in f["rules"]],
                missing=[item for f in page["facts"] for item in f["missing"]])


def _managed(repo, work, branch, right):
    _git(repo, "switch", "-qc", right)
    _add(work, _revision("b-web", "web", "8", "base-web"), _revision("b-mobile", "mobile", "14", "base-mobile"))
    _commit(repo, "record the second period", ".loreactor/records")
    _git(repo, "switch", "-q", branch)
    _add(work, _revision("a-web", "web", "7", "base-web"), _revision("a-mobile", "mobile", "21", "base-mobile"),
         _revision("new-other", "web", "40", "other-base", "Other"))
    _commit(repo, "record the independent change and first period", ".loreactor/records")
    _git(repo, "merge", "-q", "--no-ff", "-m", "test-combine two managed branches", right)
    merge = _git(repo, "rev-parse", "HEAD")
    page = compare(repo, merge)
    _call(work, resolution.register, actor="example reviewer", merge=merge,
          version=page["version"], analysis="check both periods separately")
    _configure(repo, branch)
    results = []
    for scope, claim in ((None, None), ("web", "a-web"), ("mobile", "b-mobile")):
        if scope:
            case, = [c for c in cases.values() if c["scope"] == scope and c["type"] == "conflict"]
            target = dict(actor="example reviewer", scope=scope, version=case["version"], ref=case["ref"])
            vote = _call(work, resolution.decide, **target, role="human", choices={"rules":claim},
                         reply="Example vote for " + claim, evidence="fixture only")
            _call(work, resolution.review, **target, decision=vote["decision"], proof="compared both examples")
        work.seal()
        name = "review " + scope if scope else "preserve competing periods"
        head = _commit(repo, name, ".loreactor/records")
        cases = resolution.status(work.frame())["cases"]
        view = team_view.rebuild(repo, publish=True)
        results.append(dict(commit=head, published=view["published"], digest=view["digest"],
                            publication=_publication(view),
                            blocking=sorted(c["scope"] for c in cases.values() if c["missing"]),
                            web=_card(view, "R", "web"), mobile=_card(view, "R", "mobile"),
                            other=_card(view, "Other", "web")))
    return results, view


def _publication(result):
    """Observe the actual output before another publication can overwrite it."""
    expected = canonical({k:result[k] for k in ("view", "digest", "reading")}) + b"\n"
    path = Path(result["path"])
    saved = path.read_bytes() if path.is_file() and not path.is_symlink() else None
    return dict(matches=saved == expected and digest(result["view"]) == result["digest"],
                sha256=sha256(saved).hexdigest() if saved is not None else None)


def _receipt(result, prior):
    return dict(commit=result["view"]["commit"], digest=result["digest"], index_before=prior,
                publication=_publication(result), published=result["published"])


def trial():
    """Never write to, check out or merge a branch of the caller's project."""
    if any(k in os.environ for k in ("GIT_DIR","GIT_COMMON_DIR","GIT_WORK_TREE","GIT_INDEX_FILE",
                                     "GIT_OBJECT_DIRECTORY","GIT_ALTERNATE_OBJECT_DIRECTORIES")):
        raise ValueError("run the example outside a Git hook")
    with TemporaryDirectory() as scratch:
        repo = Path(scratch)/"sample"
        repo.mkdir()
        prefix = "codex/" + date.today().strftime("%Y%m%d") + "-test-"
        branch, old, right = (prefix+n for n in ("receiver", "legacy", "alternative"))
        _git(repo, "init", "-q", "-b", branch)
        _git(repo, "commit", "-qm", "test-start a disposable sample", "--allow-empty")
        _git(repo, "switch", "-qc", old)
        (repo/"docs").mkdir()
        (repo/"docs/footnote.md").write_text("The example date is illustrative.\n", encoding="utf-8")
        _commit(repo, "add a footnote before intake", "docs/footnote.md")
        _git(repo, "switch", "-q", branch)
        project.open_project(repo, action="init")
        work = Workspace(repo)
        _add(work, _revision("base-web", "web", "30"), _revision("base-mobile", "mobile", "30"),
             _revision("other-base", "web", "35", owner="Other"))
        base = _commit(repo, "adopt the sample", ".loreactor/project.json", ".loreactor/records")
        intake, reports = _intake(repo, work, base, old)
        stages, published = _managed(repo, work, branch, right)
        fresh = Path(scratch)/"recovered"
        _git(repo, "clone", "-q", "--no-local", str(repo), str(fresh))
        _configure(fresh, branch)
        indexed = (fresh/".loreactor/local/journal.sqlite3").exists()
        restored = team_view.rebuild(fresh, publish=True)
        return dict(legacy=intake, base=base, ci=reports, managed=stages,
                    recovery=[_receipt(published, (repo/".loreactor/local/journal.sqlite3").is_file()),
                              _receipt(restored, indexed)])


def differences(data):
    """Compare actual observations. A screenshot or one final state is insufficient."""
    gaps = []
    try:
        first, captured, reviewed = data["legacy"]
        if (not first["key"] or first["key"] != captured["key"] or captured["key"] != reviewed["key"]
                or any(p["path"] != "docs/footnote.md" or p["blob"] != first["blob"] for p in data["legacy"])
                or captured["commit"] != first["commit"] or reviewed["commit"] == first["commit"]
                or [p["status"] for p in data["legacy"]] != ["untracked", "collected", "reviewed"]
                or [p["blocking"] for p in data["legacy"]] != [True, True, False]
                or not reviewed["points"] or not reviewed["reviews"]):
            gaps.append("legacy")
        failed, passed = data["ci"]
        if (not ci.valid(failed) or not ci.valid(passed) or failed["status"] != "failed"
                or passed["status"] != "passed" or failed["commit"] != first["commit"]
                or passed["commit"] != reviewed["commit"] or failed["rule"] != passed["rule"]
                or failed["project"] != passed["project"]
                or any(r["repository"] != "example/handbook" or r["name"] != "knowledge"
                       or r["policy"] != ci.policy(base=data["base"], watch=["docs"]) for r in data["ci"])
                or not any(p["code"] == "UNREVIEWED_MATERIAL" and p["key"] == first["key"]
                           and p["path"] == first["path"]
                           for p in failed["problems"])):
            gaps.append("legacy.check")
        stages = data["managed"]
        if len({step["commit"] for step in stages}) != 3:
            gaps.append("merge.history")
        for step, blocked, days in zip(stages, (["mobile", "web"], ["mobile"], []),
                                       (("30", "30"), ("7", "30"), ("7", "14")), strict=True):
            if step["blocking"] != blocked or not step["published"]:
                gaps.append("merge." + step["commit"])
            if not step["publication"]["matches"] or not step["publication"]["sha256"]:
                gaps.append("publication." + step["commit"])
            for area, value in zip(("web", "mobile", "other"), (*days, "40")):
                card = step[area]
                limited = area in blocked
                selected = reviewed["commit"] if limited else step["commit"]
                if (card["status"] != ("held" if limited else "current") or card["rules"] != [value]
                        or card["selected"] != selected or card["publish"] is not (not limited)
                        or card["missing"] != ["sample"] or limited and "DISPUTE" not in card["reasons"]):
                    gaps.append("merge." + area)
        original, restored = data["recovery"]
        if (original["commit"] != stages[-1]["commit"] or not original["digest"]
                or original["digest"] != stages[-1]["digest"] or not original["published"]
                or not original["index_before"] or not original["publication"]["matches"]
                or original["publication"] != stages[-1]["publication"]
                or dict(original, index_before=False) != restored):
            gaps.append("recovery")
    except (KeyError, IndexError, TypeError, ValueError) as error:
        gaps.append("incomplete drill " + str(error))
    return gaps
