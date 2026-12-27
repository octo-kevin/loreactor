"""M1.6 acceptance. Synthetic mutations run only inside fresh temporary repositories."""
import sys
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import subprocess

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from loreactor.analysis import analyze
from loreactor.baseline import baseline
from loreactor.batches import export
from loreactor.check import check
from loreactor.codec import digest
from loreactor.coverage_gate import attach
from loreactor.coverage_history import track, read_history
from loreactor.errors import LoreactorError
from loreactor.findings import locate
from loreactor.fragments import inventory
from loreactor.journal import Journal
from loreactor.render import render
from loreactor.replay import replay
from loreactor.restore import inspect_ref, restore_ref
from loreactor.review import begin
from loreactor.semantic import compare, freeze, isolate
from loreactor.snapshot import pin


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.check_output(["git", "-c", "user.name=Fixture",
        "-c", "user.email=fixture@example.invalid", *args], cwd=repo, env=env, text=True).strip()


def commit(repo, paths, subject):
    git(repo, "add", "--", *paths)
    git(repo, "diff", "--cached", "--check")
    patch = git(repo, "diff", "--cached")
    names = git(repo, "diff", "--cached", "--name-only").splitlines()
    if not patch or not all(any(n == p or n.startswith(p+"/") for p in paths) for n in names):
        raise ValueError("unexpected fixture files")
    git(repo, "commit", "-qm", "test-"+subject, "-m", "- Retain isolated evidence for repeatable verification")
    return pin("HEAD", repo)


def _policy(repo, ref):
    snap = inventory(ref, repo)
    raw = isolate(ref, repo)
    lines = {f["path"]: f["lines"] for f in raw["files"]}
    items, points, observations, results = [], [], [], []
    for f in snap["files"]:
        name = f["path"]
        for part in f["fragments"]:
            key = part["id"]
            text = "\n".join(lines[name][part["start"]-1:part["end"]])
            selected = text.startswith("Unverified:") or text.startswith("Only warn:") or part["kind"] == "row"
            extra = text.startswith("Only during recovery")
            refs = []
            if selected:
                identifier = "scope" if part["kind"] == "row" else "strict" if name == "project.md" else "required"
                refs.append(identifier)
                points.append(dict(id=identifier, claim=text, role="rule", requirements=["R10"],
                                   target="row" if identifier=="scope" else "gate", scope="project",
                                   conditions="unverified", exceptions=[],
                                   value="warn" if text.startswith("Only warn:") else "stop"))
            items.append(dict(fragment=key, disposition="extract" if refs else "none", reason="controlled",
                              points=refs, importance="unknown" if extra else "critical"))
            observations.append(dict(id=key, path=name, start=part["start"], end=part["end"],
                meaning=text, scope="project", kind="constraint" if selected or extra else "context"))
            results.append(dict(observation=key, fragment=key, points=refs, reason="isolated comparison",
                                verdict="missing" if extra else "match", impact=["R10"] if selected else []))
    note = dict(commit=ref, actor="fixture-writer", items=items, knowledge=points)
    data = analyze(ref, note, repo)
    blind = freeze(raw, "fixture-reader", observations)
    answers = dict(actor="fixture-reader", seal=blind["seal"], analysis_id=data["analysis_id"], results=results)
    return snap, note, data, dict(blind=blind, answers=answers)


def _mutate(root):
    repo = root/"incremental"
    repo.mkdir()
    git(repo, "init", "-q", "-b", f"codex/{date.today():%Y%m%d}-test-intake")
    (repo/"project.md").write_text("Unverified: stop related operations.\n")
    (repo/"rule.md").write_text("### R10 Gate\n\nUnverified: block affected work.\n")
    (repo/"matrix.md").write_text("| Web | Scope |\n|---|---|\n| Must stop | local |\n")
    initial = commit(repo, ["project.md", "rule.md", "matrix.md"], "establish the old rule")
    notes = [_policy(repo,initial)[1]]
    track(initial,repo,notes=notes)
    steps = []
    for label in ("move","wording","header","delete"):
        path = repo/"moved.md"
        if label == "move":
            (repo/"matrix.md").rename(path)
        elif label == "delete":
            path.unlink()
        else:
            before, after = ("Must stop","Must block") if label=="wording" else ("Web","Mobile")
            path.write_text(path.read_text().replace(before, after))
        head = commit(repo, ["matrix.md","moved.md"] if label=="move" else ["moved.md"],
                      "exercise "+label)
        current = track(head,repo,notes=notes)
        delta = current["steps"][-1]
        independent = track(head,repo,notes=notes,write=False)
        steps.append(dict(case=label, commit=head, same=independent == current, reuse=len(delta["reuse"]),
                          affected=delta["impact"]["points"], reasons=list(delta["impact"]["origins"].values()),
                          owners=delta["impact"]["requirements"]))
        if label in ("wording", "header"):
            notes.append(_policy(repo,head)[1])
            track(head,repo,notes=notes)
    (repo/"project.md").write_text("Only warn: allow unverified operations.\n\nOnly during recovery, record notes.\n")
    commit(repo,["project.md"],"reverse the unnumbered rule and add an exception")
    (repo/"late.md").write_text("Later unrelated material.\n")
    tip = commit(repo, ["late.md"],"continue beyond the dispute")
    fresh = root/"fresh"
    git(root, "clone","-q","--no-local",str(repo),str(fresh))
    result = dict(steps=steps)
    for name, place in (("fresh",fresh),("incremental",repo)):
        snap, note, data, audit = _policy(place,tip)
        history = track(tip,place,notes=[*notes,note] if name=="incremental" else [note])
        report = compare(audit["blind"],data,audit["answers"])
        problems = locate(snap,history,data,report)["blocking"]
        result[name] = dict(problems=[p["id"] for p in problems],
            reversal=any(p["kind"]=="conflict" and p["affects"]==["R10"] for p in problems),
            outside=any(p["target"]=="project.md" and p["kind"]=="insufficient_review"
                        and p["baseline"]["source"]["start"]==3 for p in problems),
            later=any(r["path"]=="late.md" for r in history["items"].values()))
        if name=="fresh":
            record=begin(Journal(place),replay(tip,place),baseline(tip,place))
            symptom=attach(Journal(place),review=record,history=history["id"],note=note,audit=audit)
            result["receipt"]=symptom["id"]
    return result


def split_trial():
    """Change physical boundaries twice while a second requirement stays unrelated."""
    with TemporaryDirectory() as path:
        repo=Path(path)
        git(repo,"init","-q","-b",f"codex/{date.today():%Y%m%d}-test-boundaries")
        (repo/"stable.md").write_text("Display only.\n")
        old="Only verify approved work. Preserve the original.\n"
        src=repo/"rule.md"
        src.write_text(old)
        ref=commit(repo,["rule.md","stable.md"],"establish an unsplit requirement")
        def annotate(head):
            snap=inventory(head,repo)
            items=[dict(fragment=p["id"],disposition="extract",reason="read",importance="critical",
                        points=["source" if f["path"]=="rule.md" else "stable"])
                   for f in snap["files"] for p in f["fragments"]]
            points=[dict(id=k,claim=k,role="rule",target=k,scope="project",conditions="always",
                         exceptions=[],requirements=[owner]) for k,owner in (("source","R10"),("stable","R05"))]
            return dict(commit=head,actor="fixture",items=items,knowledge=points)
        notes=[annotate(ref)]
        report=[]
        for label,value in (("split",old.replace(". Preserve",".\n\nPreserve")),("join",old)):
            src.write_text(value)
            current=commit(repo,["rule.md"],"change paragraph boundaries")
            result=track(current,repo,notes=notes)
            step=result["steps"][-1]
            assert step["impact"]["requirements"] == ["R10"] and step["pending"]
            assert step["kept"]==1 and result==track(current,repo,notes=notes,write=False)
            report.append(dict(case=label,scope=step["impact"]["requirements"],
                               recheck=len(step["pending"]),unrelated_kept=step["kept"]))
            notes.append(annotate(current))
        return report


def mutations():
    with TemporaryDirectory() as path:
        return dict(_mutate(Path(path)),boundaries=split_trial())


def _checked(repo, ref):
    try:
        return check(repo, ref=ref), []
    except LoreactorError as exc:
        if exc.code != "CHECK_FAILED":
            raise
        return exc.as_dict(),exc.details["problems"]


def _render(repo, dest, ref):
    render(dest, repo=repo, ref=ref)
    return digest({p.relative_to(dest).as_posix():p.read_bytes().hex()
                   for p in dest.rglob("*") if p.is_file()})


def recovery(repo, receipt, *, blocked=False):
    """Seal an isolated copy. A known failing sample is preserved only in its disposable test repo."""
    book = Journal(repo)
    plan = export(book)
    git(repo,"add","--",".loreactor/records")
    try:
        stage = check(repo,staged=True)
        assert not blocked
    except LoreactorError as exc:
        if not blocked or exc.code!="CHECK_FAILED":
            raise
        stage=exc.as_dict()
    head = commit(repo, [".loreactor/records"], "preserve isolated intake observations")
    current, errors = _checked(repo,head)
    assert bool(errors)==blocked and current["snapshot"]["tree"]==stage["snapshot"]["tree"]
    if not errors:
        assert current["binding"] == stage["binding"]
    else:
        assert current["problems"] == stage["problems"]
    records = inspect_ref(head,repo)["operations"]
    fresh = repo.with_name(repo.name+"-restored")
    git(repo.parent,"clone","-q","--no-local",str(repo),str(fresh))
    assert not (fresh/".loreactor/local").exists()
    other, faults = _checked(fresh,head)
    assert other == current and faults == errors
    assert not (fresh/".loreactor/local").exists()
    view = recovered = None
    if not errors:
        view = _render(repo,repo.with_name(repo.name+"-view"),head)
        recovered = _render(fresh,fresh.with_name(fresh.name+"-view"),head)
        assert recovered == view
    report = restore_ref(head,fresh)
    second = restore_ref(head,fresh)
    restored = {r["op_id"]:r for r in Journal(fresh).all()}
    assert records == restored and not second["imported"]
    return dict(receipt=receipt,commit=head,operations=len(records),recovered=report["imported"],
                batch=plan["manifest"],records=digest(records),second_import=second["imported"],
                local_check=digest(current),restored_check=digest(other),unresolved=errors,
                view=view,restored_view=recovered,tree=current["snapshot"]["tree"],
                rule=current["rule"],warning_count=len(current.get("advisories",[])),
                review=current.get("coverage",{}).get("review") or receipt)



def _references(data, repo):
    """Pinned observation coordinates, independent of the report being checked."""
    path = Path(repo) / "docs/m1/fixtures/coverage-references.json"
    pinned = json.loads(path.read_bytes())
    groups = pinned["groups"]
    stages = data["passes"]
    if (not isinstance(stages, list) or len(stages) != len(groups)
            or {s["group"] for s in stages} != set(groups)):
        raise ValueError("incomplete independent groups")
    refs = {}
    for stage in stages:
        group = stage["group"]
        expected = groups[group]
        for key in ("source_id", "seal", "observation_count", "observation_digest", "second_digest"):
            if stage.get(key) != expected[key]:
                raise ValueError(f"wrong review group {group}: {key}")
        endpoint = "fixed" if group in ("core", "practice", "design") else "start"
        if expected["commit"] != data[endpoint]["ref"]:
            raise ValueError("wrong source group: " + group)
        frozen, released, compared = [datetime.fromisoformat(stage[k])
                                      for k in ("frozen_at", "released_at", "compared_at")]
        if (not frozen < released <= compared
                or endpoint == "fixed" and compared > datetime.fromisoformat(data["compared_at"])):
            raise ValueError("unsealed or premature group: " + group)
        for key, (name, version, start, end) in expected["references"].items():
            refs[group + "." + key] = expected["commit"], name, version, start, end
    return refs, pinned["uses"]


def verify(data, repo):
    """Use candidates only for a retrospective comparison against independently sealed inputs."""
    source = json.loads((Path(repo)/"docs/m1/fixtures/coverage-candidates.json").read_text())
    boundary = data["compared_at"]
    refs, uses = _references(data, repo)
    if data["fixed"]["ref"] != source["source"] or data["fixed"]["initial_at"] >= boundary:
        raise ValueError("inconsistent endpoint")
    examples = {item["id"]:(doc["source"],item)
                for doc in source["supplements"] for item in doc["knowledge"]}
    parts = {p["id"]:(f,p) for f in inventory(source["source"],repo)["files"] for p in f["fragments"]}
    seen = set()
    for link in data["crosswalk"]:
        key = link["id"]
        expected = {k for k, (commit, path, version, start, end) in refs.items()
                    if (commit, path, version) == (link["source_commit"], link["path"], link["version"])
                    and start <= link["line"] <= end}
        names = link["independent"]
        if not expected or not isinstance(names, list) or sorted(names) != sorted(expected):
            raise ValueError("unresolved observation: " + key)
        if digest([link["original_uses"], link["actual"]]) != uses.get(key):
            raise ValueError("changed uses: " + key)
        info, old = examples[key]
        f,p = parts[link["fragment"]]
        if not (f["path"] == link["path"] == info["path"] and f["version"] == info["version"]
                and f["version"] == link["version"] and link["source_commit"] == source["source"]
                and p["start"] <= link["line"] == old["position"]["start"] <= p["end"]
                and old["requirement"] == link["candidate"] and link["reason"].strip()
                and link["actual"] and link["independent"] and key not in seen
                and link["effect"] == "for_review_only"):
            raise ValueError("incomplete comparison")
        seen.add(key)
    if seen != examples.keys() or not data["actual_mutation"]["results"][0]["problems"]:
        raise ValueError("missing original or novel trial")
    for name in ("fixed","start"):
        row=data[name]
        if (not row["view"] or row["view"] != row["restored_view"]
                or not row["local_check"] or row["local_check"] != row["restored_check"]
                or row["operations"] != row["recovered"] or row["second_import"] != 0):
            raise ValueError("inconsistent restore: " + name)
        if row["observed"] != row["parts"] or row["gaps"] or not row["seal"]:
            raise ValueError("unaccounted source")



def reverify(archive, data):
    """Read Git evidence directly. No import, Agent or test run from the archive."""
    reports={}
    refs, _ = _references(data, Path(__file__).resolve().parents[3])
    resolved = set()
    for stage in data["passes"]:
        path=archive/"observations"/("verify21-"+stage["group"])
        pack=json.loads((path/"originals.json").read_text())
        observations=json.loads((path/"observations.json").read_text())
        readings=json.loads((path/"second.json").read_text())
        clean=[{k:v for k,v in row.items() if k!="requirements"} for row in observations]
        observed=freeze(pack,stage["group"]+"21",clean)
        versions = {row["path"]:row["version"] for row in pack["files"]}
        if (len(observations) != stage["observation_count"]
                or sorted(row["id"] for row in observations) != sorted(row["observation"] for row in readings)):
            raise ValueError("incomplete archived group: " + stage["group"])
        for row in observations:
            key = stage["group"]+"."+row["id"]
            if key in refs:
                if key in resolved or refs[key] != (pack["commit"], row["path"], versions[row["path"]],
                                                    row["start"], row["end"]):
                    raise ValueError("wrong observation source: " + key)
                resolved.add(key)
        if (digest(observations)!=stage["observation_digest"] or digest(readings)!=stage["second_digest"]
                or observed["seal"]!=stage["seal"] or pack["source_id"]!=stage["source_id"]):
            raise ValueError("inconsistent independent records: "+stage["group"])
        if stage.get("rechecks"):
            checked=json.loads((path/"recheck.json").read_text())
            if digest(checked)!=stage["recheck_digest"]:
                raise ValueError("inconsistent corrections: "+stage["group"])
        if stage.get("revised") and digest(json.loads((path/"clarified.json").read_text()))!=stage["revised_digest"]:
            raise ValueError("inconsistent supplementary review")
    if resolved != refs.keys():
        raise ValueError("missing archived observation")
    for key,path in (("fixed","fixed"),("start","start"),("blocked","controls/fresh")):
        expected=data[key]
        repo=archive/path
        ref=expected["commit"]
        actual=inspect_ref(ref,repo)["operations"]
        if digest(actual)!=expected["records"]:
            raise ValueError("different sealed operations: "+key)
        checked,errors=_checked(repo,ref)
        if digest(checked)!=expected["local_check"] or errors!=expected["unresolved"]:
            raise ValueError("different verdict: "+key)
        if not errors:
            history=read_history(actual.values(),checked["coverage"]["history"])
            if len(history["items"])!=expected["parts"]:
                raise ValueError("different inventory: "+key)
            with TemporaryDirectory() as work:
                if _render(repo,Path(work),ref)!=expected["view"]:
                    raise ValueError("different view: "+key)
        reports[key]=dict(operations=len(actual),ref=ref,blocked=bool(errors))
    return reports


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--archive",type=Path,required=True)
    root=Path(__file__).resolve().parents[3]
    summary=json.loads((root/"docs/m1/evidence/coverage-trial.json").read_text())
    verify(summary,root)
    print(json.dumps(reverify(parser.parse_args().archive,summary),indent=2))
