"""Audit this development batch against its pinned M3 tool. Never issue approvals."""
import argparse
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import zipfile


FROZEN = "dc1231c8f75ed3bc0b1ef245a470c4513e550db1ea3be70b5df7cd3fa76ea7d1"
ENTRY = "f92864a09807b3b169d718393a7b1a12c4f959177e0bef7b6b5fc33a8617c3fc"
VERSION = "9cabb3f097880553dad1929aef71f3ed202f5450f8590c97275f621017277a87"
PARTS = ("loreactor","skills","docs/m3/release.json","docs/m3/practice.json","docs/m3/work.md",
         "docs/m3/handoff.md","docs/m2/query.md","docs/m1/cli.md","docs/m1/README.md")
KEYS = ("M4-input","M4-plan","M4-plan-approval","M4-delegation","M4-01-prepare")
TASKS = [f"M4-{n:02d}" for n in range(1,14)]
ACTIONS = {"implement","test","technical_review"}


def _git(repo, *args):
    return subprocess.check_output(["git","--no-replace-objects",*args],cwd=repo)


def _bundle(repo):
    _git(repo, "merge-base","--is-ancestor",ENTRY,"HEAD")
    raw = _git(repo, "archive","--format=zip", FROZEN, *PARTS)
    with zipfile.ZipFile(BytesIO(raw)) as archive:
        return {k: archive.read(k) for k in archive.namelist() if not k.endswith("/")}


def install(repo, tool):
    """Install only the approved files, into a new directory."""
    files = _bundle(repo)
    tool = Path(tool)
    tool.mkdir(mode=0o700)
    for name, raw in files.items():
        path = tool / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            output.write(raw)
    return dict(tool=FROZEN, files=len(files))


def verify(repo, tool):
    root = Path(tool).absolute()
    expected = _bundle(repo)
    if root.resolve() != root or not root.is_dir():
        raise ValueError("MANAGER_DRIFT")
    actual = set()
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise ValueError("MANAGER_DRIFT "+name)
        if path.is_dir():
            continue
        if name not in expected or not path.is_file() or path.read_bytes() != expected[name]:
            raise ValueError("MANAGER_DRIFT "+name)
        actual.add(name)
    if actual != expected.keys():
        raise ValueError("MANAGER_DRIFT")
    return root


def _invoke(repo, tool, script, data):
    root = verify(repo, tool)
    proc = subprocess.run([sys.executable,"-I","-B","-S","-c",
                           "import sys,json;sys.path.insert(0,sys.argv[1]);"+script,str(root)],
                          cwd=repo,input=json.dumps(data),text=True,capture_output=True)
    if proc.returncode:
        raise ValueError(proc.stderr.strip() or "MANAGER_UNAVAILABLE")
    return json.loads(proc.stdout)


def records(repo, tool):
    return _invoke(repo,tool,
        "from loreactor.query_snapshot import snapshot;"
        "q=json.load(sys.stdin);f=snapshot(ref=q['entry']);"
        "print(json.dumps({k:f['operations'][k]['content'] for k in q['keys'] "
        "if k in f['operations'] and not f['gaps']}))",dict(entry=ENTRY,keys=KEYS))


def _instant(stamp):
    result = datetime.fromisoformat(stamp)
    if result.tzinfo is None:
        raise ValueError("timezone required")
    return result


def assess(rows, task, *, at=None):
    """Review the archived entry only. A real action still needs a live mandate check."""
    gaps = [k for k in KEYS if not isinstance(rows.get(k),dict) or not rows[k]]
    start,plan,review,grant,prep = (rows.get(k) or {} for k in KEYS)
    tasks = plan.get("tasks",{})
    version = hashlib.sha256(json.dumps({k:v for k,v in plan.items() if k!="plan_version"},
                                       sort_keys=True,separators=(",",":")).encode()).hexdigest()
    if start.get("tool") != FROZEN or prep.get("commit") != FROZEN:
        gaps.append("manager")
    if (VERSION != version or any(r.get("plan_version") != VERSION for r in (plan,review,grant,prep))
            or any(r.get("plan") != "M4-plan" for r in (review,grant,prep))
            or set(review.get("approve",[])) != set(TASKS) or review.get("rework")
            or prep.get("task") != TASKS[0] or prep.get("status") != "READY"):
        gaps.append("plan")
    if (grant.get("op") != "M4-delegation" or grant.get("status") != "granted" or not grant.get("quote")
            or grant.get("batch") != "M4-execution" or set(grant.get("actions",[])) != ACTIONS
            or task in grant.get("exclude",[]) or task not in TASKS):
        gaps.append("grant")
    try:
        timeline = [_instant(row["at"]) for row in (start,review,grant,prep)]
        if timeline != sorted(timeline):
            gaps.append("order")
        when = _instant(at) if at is not None else timeline[-1]
        if not max(_instant(grant["start"]),timeline[2]) <= when < _instant(grant["end"]):
            gaps.append("expired")
    except (KeyError,ValueError,TypeError):
        gaps.append("order")
    for name in TASKS:
        item = tasks.get(name,{})
        pin = grant.get("tasks",{}).get(name,{})
        if (not item.get("allow") or not item.get("keep") or not item.get("criteria")
                or item.get("task_version") != pin.get("task_version") or not pin.get("spec")):
            gaps.append(name)
    return dict(eligible=not gaps, gaps=gaps, tasks=sorted(tasks), plan=VERSION, tool=FROZEN,
                paths=["human","pending_mandate"] if gaps else ["human","check_current_mandate"],
                final="pending_user")


def check(repo, tool, task, action):
    rows = records(repo,tool)
    at = datetime.now(timezone.utc).isoformat()
    report = assess(rows,task,at=at)
    if not report["eligible"] or action not in ACTIONS:
        raise ValueError("NO_DELEGATION "+str(report["gaps"]))
    grant = rows["M4-delegation"]
    pin = grant["tasks"][task]
    path = Path(repo) / pin["path"]
    if not path.is_file() or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != pin["spec"]:
        raise ValueError("WORKING_SPEC_CHANGED")
    request = dict(mandate=grant["op"], plan=grant["plan"], plan_version=VERSION, batch=grant["batch"],
                   task=task, task_version=pin["task_version"], spec=pin["spec"], action=action,
                   actor=grant["delegate"], role="delegated_agent", at=at)
    proof = _invoke(repo,tool,
        "from loreactor.work_cli import ACTIONS, Workspace;"
        "w=Workspace();q=json.load(sys.stdin);q['expect']=w.frame()['version'];"
        "print(json.dumps(ACTIONS['mandate-check'](w,q)))",request)
    return dict(proof,task=task,tool=FROZEN,action=action,at=at,final="pending_user")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode",choices=["install","entry","check"])
    cli.add_argument("tool",type=Path)
    cli.add_argument("--task",choices=TASKS,default=TASKS[0])
    cli.add_argument("--action",choices=sorted(ACTIONS),default="technical_review")
    args = cli.parse_args()
    try:
        if args.mode=="install":
            result = install(".",args.tool)
        elif args.mode=="entry":
            result = assess(records(".",args.tool),args.task)
        else:
            result = check(".",args.tool,args.task,args.action)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        cli.exit(1, str(error)+"\n")
    print(json.dumps(result))
    return int(result.get("eligible",result.get("valid",True)) is not True)


if __name__ == "__main__":
    sys.exit(main())
