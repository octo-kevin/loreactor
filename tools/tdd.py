"""Run the repository's TDD scripts in isolated, credential-free copies of one Git revision."""
import argparse
import ast
from collections import Counter
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
M1 = "3e1a87fe47c95d7f25758a8982a07a2175d51c947bf3ac80175680bb27ddd1cd"
M3 = "dc1231c8f75ed3bc0b1ef245a470c4513e550db1ea3be70b5df7cd3fa76ea7d1"
ARCHIVE = {"M1-11":M1, "M1-12":M1, "M1-13":M1, "M3-10":M3}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def environment(home):
    return dict(PATH=os.environ["PATH"], HOME=str(home), TMPDIR=str(home), LANG="C.UTF-8",
                PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", GIT_CONFIG_NOSYSTEM="1",
                GIT_TERMINAL_PROMPT="0", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="file",
                GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
                GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid")


def git(root, *args):
    cmd = ["git","--no-replace-objects","-c","core.hooksPath=/dev/null",*args]
    return subprocess.check_output(cmd, cwd=root, env=environment(root)).decode().strip()


def seed(folder, revision):
    """No remote, tags or checkout credentials. Include all first-parent commits and objects."""
    need(git(ROOT, "rev-parse","--is-shallow-repository")=="false","full Git history required")
    algorithm = git(ROOT,"rev-parse","--show-object-format")
    branch = "codex/"+date.today().strftime("%Y%m%d")+"-test-verify"
    folder.mkdir()
    git(folder,"init","-q","--object-format="+algorithm,"-b",branch+"-init")
    git(folder,"fetch","-q","--no-tags",str(ROOT),revision+":refs/heads/"+branch)
    git(folder,"checkout","-q","--detach",revision)
    need(not git(folder,"remote") and not git(folder,"status","--porcelain")
         and git(folder,"rev-parse","HEAD")==revision,"isolated checkout")


def source(task):
    return Path("docs",task.split("-")[0].lower(),"tdd",task+".py")


def plan():
    """Follow the SDD inventory. Only the currently unstarted tail of M5 may be absent in development."""
    scripts = {p.stem for p in (ROOT/"docs").glob("m[1-5]/tdd/M?-??.py")}
    specs = {p.stem for p in (ROOT/"docs").glob("m[1-5]/specs/M?-??.md")}
    need(specs==scripts or (specs-scripts=={"M5-08"} and scripts<=specs
                            and not (ROOT/"docs/m5/reports/M5-08.json").exists()),
         "missing or unexpected TDD scripts: "+str(sorted(specs ^ scripts)))
    need(ARCHIVE.keys()<=scripts,"historical contracts missing")
    for key in sorted(scripts):
        command = [str(source(key))]
        if key in ARCHIVE:
            yield dict(task=key,lane="historical",runtime=ARCHIVE[key],command=command)
            command = (["docs/m5/checks/current_m1.py",key] if key.startswith("M1-") else
                       ["docs/m5/checks/current_m3.py"])
        yield dict(task=key,lane="current",runtime="HEAD",command=command)


def declared(raw):
    return Counter(node.name for node in ast.walk(ast.parse(raw))
                   if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef))
                   and node.name.startswith("test_"))


def expected(repo, key):
    script = repo/source(key)
    tests = declared(script.read_bytes())
    spec = (script.parents[1]/"specs"/(key+".md")).read_text()
    groups = set(re.findall(r"^\| (T\d+) \|",spec,re.M))
    need(tests and groups and groups=={name.split("_")[1] for name in tests},key+" TDD groups")
    return tests


def verdict(stdout, required):
    """An empty, partial, skipped or malformed run cannot count as a successful script."""
    output = stdout.decode(errors="replace")
    passed = Counter(re.findall(r"^(test_\w+) \(.+?\) \.\.\. ok\s*$",output,re.M))
    count = re.findall(r"^Ran (\d+) tests? in ",output,re.M)
    return (bool(required) and passed==required and count==[str(sum(required.values()))]
            and output.strip().endswith("\nOK") and not re.search(r"^(FAIL|ERROR): ",output,re.M))


def capture(cmd, repo, home):
    """The unittest runner is on stderr. Fixture output on stdout is evidence only."""
    try:
        proc = subprocess.run(cmd,cwd=repo,env=environment(home),stdin=subprocess.DEVNULL,
                              capture_output=True,timeout=600)
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as error:
        return 124, error.stdout or b"", (error.stderr or b"")+b"\nTIMEOUT\n"


def execute(repo, home, row, revision, output):
    task = row["task"]
    required = expected(repo,task)
    script = repo/row["command"][0]
    need(script.is_file() and script.resolve()==script, task+" missing current fixture")
    inputs = [sha256((repo/source(task)).read_bytes()).hexdigest(),sha256(script.read_bytes()).hexdigest()]
    cmd = [sys.executable,"-B","-S",*row["command"]]
    status, messages, raw = capture(cmd, repo, home)
    ok = (status==0 and verdict(raw,required) and git(repo,"rev-parse","HEAD")==revision
          and not git(repo,"status","--porcelain","--untracked-files=no"))
    if output:
        (output/(row["lane"]+"-"+task+".log")).write_bytes(raw)
        (output/(row["lane"]+"-"+task+".stdout")).write_bytes(messages)
    if not ok:
        print(raw.decode(errors="replace")[-2800:],file=sys.stderr,flush=True)
    return dict(row,revision=revision,exit=status,passed=ok,expected_methods=sum(required.values()),
                source_sha256=inputs[0],script_sha256=inputs[1],log_sha256=sha256(raw).hexdigest(),
                stdout_sha256=sha256(messages).hexdigest())


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--list",action="store_true")
    cli.add_argument("--output",type=Path,help="new log directory outside of the checkout")
    cli.add_argument("--task",action="append")
    cli.add_argument("--lane",choices=("current","historical"))
    cli.add_argument("--milestone",action="append",choices=["M"+str(n) for n in range(1,6)])
    args = cli.parse_args()
    rows = [r for r in plan() if (not args.task or r["task"] in args.task)
            and (not args.lane or r["lane"]==args.lane)
            and (not args.milestone or r["task"].split("-")[0] in args.milestone)]
    need(rows and set(args.task or [])<={r["task"] for r in rows},"empty or incomplete selection")
    if args.list:
        print(json.dumps(dict(runs=rows)))
        return 0
    output = args.output.resolve() if args.output else None
    if output:
        need(not output.is_relative_to(ROOT),"choose a new output folder outside of the source")
        output.mkdir(parents=True,exist_ok=False)
    tip = git(ROOT,"rev-parse","HEAD")
    need(not git(ROOT,"status","--porcelain","--","tools","loreactor","skills","docs",".loreactor/records"),
         "commit all test inputs or use an isolated copy")
    result = []
    with TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        for row in rows:
            key = row["task"]
            revision = tip if row["lane"]=="current" else row["runtime"]
            base = scratch/revision
            if not base.exists():
                seed(base,revision)
            with TemporaryDirectory(dir=scratch) as home:
                repo = Path(home)/"project"
                shutil.copytree(base,repo,symlinks=True)
                receipt = execute(repo,home,row,revision,output)
            result.append(receipt)
            print(row["lane"],key,"PASS" if receipt["passed"] else "FAIL",
                  receipt["expected_methods"],revision[:12],flush=True)
            if output:
                (output/"runs.json").write_text(json.dumps(dict(commit=tip,runs=result),indent=2)+"\n")
    need(git(ROOT,"rev-parse","HEAD")==tip,"source moved during verification")
    for lane in ("current","historical"):
        group = [r for r in result if r["lane"]==lane]
        if group:
            print(lane, sum(r["passed"] for r in group),"/",len(group),"scripts,",
                  sum(r["expected_methods"] for r in group if r["passed"]),"methods in successful scripts")
    return int(not all(r["passed"] for r in result))


if __name__ == "__main__":
    raise SystemExit(main())
