"""Replay SRC-01 and FOLLOW-01. From the source root run python3 -B -S docs/m5/checks/replay_impact.py BOOTSTRAP."""
import argparse
from contextlib import closing
from datetime import date
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from loreactor import ci
from loreactor.codec import digest
from loreactor.context import context
from loreactor.cross import guarded, inspect
from loreactor.impact import impact
from loreactor.recheck import assess, rechecks
from loreactor.staged import inspect_index
from loreactor.team_view import rebuild
from loreactor.workspace import Workspace, resume

NOTE = "814640a5e6de03d88970cc12d9c3b0f8d1124984"
PLAN = "9607cf64d6af27c8d7ad08ceaaa5f6e15a64c61c"
CLEARED = "32aad0490563eb90b79a7aea29f3f38b02b141ac"
MERGED = "c6354a4c8d45ba081b67f0d1dd716a17d7b345a4"
FOLLOW = "61421d4922857ea5aac7f22f5b6b037c79718d2d"
BASE = "400f66a5a02165ab2df2116f5414e7c1db15e1ee"
RECEIPT = "46587fa95b4d276669a5a743835aaa3543fd24bef8bd01b842588564924085fb"
ACTIONS = ("implement", "accept", "publish")


def need(ok, field):
    if not ok:
        raise AssertionError(field)


def log(label, value):
    print(label, json.dumps(value, ensure_ascii=False, sort_keys=True), file=sys.stderr, flush=True)


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, check=True,
                          encoding="utf-8").stdout.strip()


def copy_at(source, target, sha, repository):
    # No local object sharing, working index or remote credentials. Pin the receiving tip too.
    git(target.parent, "clone", "-q", "--no-local", "--no-tags", str(source), str(target))
    if git(target, "rev-parse", "HEAD") != sha:
        git(target, "switch", "-q", "--detach", sha)
    need(git(target, "rev-parse", "HEAD") == sha, "pinned commit")
    need(not (target/".loreactor/local").exists(), "cold checkout")
    parent = f"codex/{date.today():%Y%m%d}-test-real04"
    git(target, "branch", parent, sha)
    root = target/".git/loreactor"
    root.mkdir()
    (root/"checks.json").write_text(json.dumps(dict(schema="cross/1", repository=repository,
                                        parent="refs/heads/"+parent, checks=[])))
    return Workspace(target, defer=True)


def compare(work, owner, allowed, purpose, area="web"):
    frame = work.frame()
    need(not frame["gaps"], "clean replay")
    data = dict(id=owner, scope=area, expect=frame["version"])
    pages = dict(context=context(frame, owner, scope=area, purpose=purpose),
                 eligibility=guarded(frame, owner, area), resume=resume(work, data),
                 cross=inspect(work.repo, owner, area))
    reviews = rechecks(work, data)
    need(pages["cross"]["cross"]["tip"] == frame["commit"], "parent pin")
    need({p["version"] for p in [*pages.values(), reviews]} == {frame["version"]}, "same snapshot")
    log(owner+"-"+area, {k:dict(allowed=v["allowed"], reasons=v["reasons"]) for k,v in pages.items()})
    for key, page in pages.items():
        need(all(page["allowed"][a] is allowed for a in ACTIONS), key+" controlled actions")
        need(all(page["allowed"][a] for a in ("read","supplement","review")), key+" repair")
        if not allowed:
            need(any(r.get("remedy") and "accept" in r["actions"] for r in page["reasons"]), key+" remedy")
    reasons = pages["context"]["reasons"]
    return dict(actions="allowed" if allowed else "restricted", pending=len(reviews["pending"]),
                reviewed=len(reviews["reviewed"]), reasons=sorted({r["code"] for r in reasons}),
                unknown=sum(r.get("problem")=="UNKNOWN_SCOPE" for r in reasons))


def try_outcome(work, request, reason):
    frame = work.frame()
    run = subprocess.run([sys.executable, "-P", "-B", "-S", "-m", "loreactor", "work", "outcome"],
                         cwd=work.repo, input=json.dumps(dict(request, expect=frame["version"])),
                         capture_output=True, text=True)
    reply = json.loads(run.stderr or run.stdout)
    log("work outcome", reply)
    after = work.frame()
    need(run.returncode != 0 and reply.get("code") == "ACTION_RESTRICTED", "write refusal")
    need(any(r["code"] == reason and (reason!="UNREVIEWED_DEPENDENCY" or r["ref"]=="old-note")
             for r in reply["reasons"]), "reason tied to old note")
    need(frame["operations"] == after["operations"] and frame["version"] == after["version"],
         "no accepted outcome or evidence")
    need(work.seal()["state"] == "sealed", "disposable export")
    git(work.repo, "add", "--", ".loreactor/records")
    index = inspect_index(work.repo, ops=frame["local"], watch=["docs"])
    log("inspect-tree --staged", index["tree_check"]["problems"])
    need(index["selection"]["passed"] and not index["passed"] and
         reason in {r["code"] for r in index["tree_check"]["problems"]}, "same staged refusal")
    return dict(outcome=reply["code"], added=0, staged="failed")


def note(source, scratch):
    def raw(name):
        return json.loads((source/"raw"/name).read_bytes())

    work = copy_at(source/"single-note", scratch/"note", NOTE, "offline/sc16")
    snapshot = raw("0054-criterion-objective.json")["stdout"]
    recorded = raw("0060-outcome-sample-result.json")
    request = recorded["stdin"]
    need(snapshot["version"] == request["expect"] == RECEIPT and request["product"] == NOTE
         and recorded["stdout"]["status"] == "passed" and request["actual"] == 7
         and digest(request) == "e9f08dffdbacf30ed9e3824b11203278af6d762aa9e1de637e8707f01e65692b",
         "original sample result")
    db = shutil.copyfile(source/"single-note/.loreactor/local/journal.sqlite3", scratch/"archive.db")
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True)) as conn:
        rows = {key:json.loads(raw) for key,raw in conn.execute("SELECT op_id,raw FROM operations")
                if key in snapshot["local"]}
    key = digest(rows)
    need(len(rows) == 8 and key == "7328914399e6384fa275e66eefcba0e64999e54d1db846e18b50a41acfd70c04",
         "exact pre-outcome records")
    # Preserve the original decisions byte-for-byte. The absolute clone path changes only the
    # optimistic version supplied to today's work command.
    work.book.append(list(rows.values()))
    frame = work.frame()
    need(snapshot["local"] == frame["local"] and all(frame["operations"][k] == v for k,v in rows.items()),
         "local operations")
    result = dict(commit=NOTE, original=RECEIPT, local_records=key, prior_outcome="passed")
    for phase, reason in (("unregistered","UNREVIEWED_DEPENDENCY"), ("pending","REVIEW_REQUIRED")):
        if phase=="pending":
            data = raw("0061-assess-review-web.json")["stdin"]
            need(digest(data)=="c4b8f1ccb0cc5aefc9312a8b723ae78e9a5c3b9d3794c9fae97ac862ff322fad",
                 "assessment request")
            checks = assess(work, dict(data, expect=work.frame()["version"]))["checks"]
            need(any(item["subject"]=="old-note" for item in checks), "registered old note")
        state = compare(work, "R42", False, "review")
        need(bool(state["pending"]) == (phase=="pending"), "pending stage")
        result[phase] = dict(state, **try_outcome(work, request, reason))
    return result


def frozen(source, scratch, tag, sha, count, allowed, owner):
    follow = owner == "R412"
    repository = "lab/ferry" if follow else "offline/sc16"
    work = copy_at(source, scratch/tag, sha, repository)
    state = compare(work, owner, allowed, "develop" if follow else "review")
    need(state["reviewed"] == count and state["pending"] == state["unknown"] == 0, "review scope")
    check = ci.check_commit(work.repo, repository=repository, name="knowledge", commit=sha,
                            base=BASE if follow else None, watch=["docs"])
    log(tag+" ci", dict(status=check["status"], problems=check["problems"]))
    need(ci.valid(check) and check["status"] == ("passed" if allowed else "failed"), "CI status")
    if not allowed:
        need(any(p["code"] == "UNREVIEWED_DEPENDENCY" for p in check["problems"]), "CI reason")
    record = dict(commit=sha, **state, ci=check["status"])
    if follow:
        compare(work, owner, True, "develop", "mobile")
        record["mobile"] = "allowed"
        if allowed:
            frame = work.frame()
            after = next(row["content"]["after"] for row in frame["operations"].values()
                         if row["kind"]=="assessment" and row["content"]["before"]=="yes-web#web")
            page = impact(frame, "yes-web#web", after, scope="web", repo=work.repo)
            need(not page["gaps"], "known plan bindings")
            history = {r["ref"] for row in frame["operations"].values() if row["kind"]=="assessment"
                       for r in row["content"].get("gaps",[]) if r["code"]=="UNKNOWN_SCOPE"}
            need(history == {"plan-web","plan-approved"}, "historical warnings retained")
            view = rebuild(work.repo, identifiers=[owner], scope="web", publish=False)["view"]["pages"][0]
            need(view["status"]=="current" and view["selected"]==sha, "current team view")
            record.update(archived_unknown=sorted(history), team=view["status"])
    need(not (work.repo/".loreactor/local").exists(), "no local state on cold reads")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bootstrap", type=Path)
    top = parser.parse_args().bootstrap.resolve()
    for key in list(os.environ):
        if key.startswith("GIT_"):
            del os.environ[key]
    os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="file",
                      GIT_TERMINAL_PROMPT="0", PYTHONPATH=str(ROOT))
    src, cross = top/"sources/runs/sc16-follow", top/"cross/user-impact"
    with TemporaryDirectory(dir=ROOT) as tmp:
        scratch = Path(tmp)
        result = dict(rule=ci.TREE_RULE, checks=[], watch=["docs"], follow_base=BASE,
                      compared=["context","eligibility","resume","cross"], actions=ACTIONS,
                      **{"SRC-01":note(src, scratch)})
        for phase, sha, count, allowed in (("before",PLAN,0,False),("after",CLEARED,7,True)):
            result["plan_"+phase] = frozen(src/"clearance", scratch, phase, sha, count, allowed, "R42")
        for stage, source, sha, count, allowed in (("merged","copy",MERGED,11,False),
                                                   ("copy","copy",FOLLOW,40,True),
                                                   ("cold","cold",FOLLOW,40,True)):
            result["FOLLOW-01_"+stage] = frozen(cross/source, scratch, stage, sha, count, allowed, "R412")
        need(result["FOLLOW-01_copy"] == result["FOLLOW-01_cold"], "repeatable cold replay")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except AssertionError as failure:
        raise SystemExit("Replay mismatch in " + str(failure)) from None
    except Exception as failure:
        # Environment failures can otherwise reveal Git command arguments or local paths.
        raise SystemExit("Replay unavailable (" + type(failure).__name__ + ")") from None
