"""Run from the source root. Supply the ignored m5/inputs directory and an empty output path."""
import argparse
import collections
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from loreactor import coverage_gate
from loreactor.codec import digest
from loreactor.restore import inspect_ref

ORIGINAL = "685a13b30ddf35155aaf6e8dda57cd0ae8886418951b021026bce6d1f5654159"
BUNDLE = "29cd542eaf9f3de1d208dd8a4347a812a9fdbc30b8429a58e5cd933caa355b10"


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def run(inputs, output):
    bundle = inputs / "initial.bundle"
    need(sha256(bundle.read_bytes()).hexdigest() == BUNDLE, "original bundle")
    config = json.loads((inputs/"policy.json").read_bytes())
    need(config == dict(schema="cross/1", parent="refs/heads/codex/20261227-test-technical-views",
                        repository="offline/intake-control", checks=[]), "offline receiver")
    output.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ, PYTHONPATH=str(ROOT), GIT_ALLOW_PROTOCOL="file",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
    trace = []
    def git(*args):
        return subprocess.check_output(["git", *args], env=env, cwd=repo).decode().strip()

    def call(label, *args, data=None):
        label = phase+"-"+label
        proc = subprocess.run([sys.executable, "-B", "-S", "-P", "-m", "loreactor", *args],
                              cwd=repo, env=env, capture_output=True,
                              input=json.dumps(data).encode() if data else b"")
        raw = proc.stderr or proc.stdout
        (output/(label+".json")).write_bytes(raw)
        trace.append(dict(label=label, args=list(args), stdin=data, exit=proc.returncode,
                          sha256=sha256(raw).hexdigest()))
        (output/"trace.json").write_text(json.dumps(trace, indent=2)+"\n")
        print(label, proc.returncode, len(raw), flush=True)
        need(not proc.returncode and not proc.stderr, (label, raw[:300]))
        return json.loads(raw)

    results = dict(commit=ORIGINAL, initial=BUNDLE, tasks={}, audits={}, views=[])
    for phase in ("first", "cold"):
        with TemporaryDirectory() as folder:
            repo = Path(folder)
            git("clone", "-q", "--no-local", "-b", config["parent"].split("/",2)[-1], str(bundle), ".")
            git("remote", "remove", "origin")
            need(git("rev-parse","HEAD")==ORIGINAL and not (repo/".loreactor/local").exists(), "cold input")
            rows = inspect_ref(ORIGINAL, repo)["operations"]
            before = digest(rows)
            if phase == "first":
                reg = coverage_gate._load(rows, coverage_gate.active(rows))
                intake = rows[reg["review"]]["content"]
                counts = [len(intake["baseline"]["coverage"]),len(reg["note"]["items"]),len(rows)]
                need(counts == [409,1633,2268], counts)
                results.update(inventory=counts, operations=before)
                checked = call("check", "check","--ref",ORIGINAL)
                need(checked["channel"]=="checked" and not checked["unresolved"]
                     and len(checked["resolved"])==1 and not checked["coverage"]["grants"], "old receipt")
                results["binding"] = checked["binding"]
                for key in ("M3-plan","M4-plan"):
                    page = call(key, "work", "plan-status", data=dict(op=key))
                    original = rows[key]["content"]
                    need(page["plan_version"] == original["plan_version"]
                         and set(page["tasks"]) == set(original["tasks"]), key)
                    for name, task in page["tasks"].items():
                        need(task["ready"] and task["status"]=="approved" and not task["gaps"]
                             and task["task_version"]==original["tasks"][name]["task_version"]
                             and name in rows[task["review"]]["content"]["approve"], name)
                        results["tasks"][name] = task["task_version"]
                need(len(results["tasks"])==15, "all plans")
            else:
                need(results["operations"]==before, "same ledger")
                restored = call("restore", "restore", "--ref", ORIGINAL)
                need(restored["total"]==restored["imported"]==len(rows), "cold restore")
                results["restored"] = restored["total"]
            audit = call("audit", "work", "audit", data=dict(plan="M4-plan",task="M4-13"))
            need(audit["status"]=="DONE" and not audit["gaps"] and audit["final"]=="pending_user"
                 and audit["task"]["task_version"]==results["tasks"]["M4-13"], audit["gaps"][:1])
            results["audits"][phase] = [audit[k] for k in ("report","revision","status","final")]
            configpath = repo/".git/loreactor/checks.json"
            configpath.parent.mkdir(exist_ok=True, parents=True)
            configpath.write_text(json.dumps(config))
            tree = call("inspect","inspect-tree","--ref",ORIGINAL,"--watch","docs")
            need(tree["passed"], "committed tree")
            out = call("team","team-view","--ref",ORIGINAL,"--publish")
            view = out["view"]
            need(out["published"] and view["restricted"]==0 and len(view["pages"])==25, "team view")
            need(json.loads(Path(out["path"]).read_bytes())["digest"]==digest(view), "published bytes")
            facts = []
            for page in view["pages"]:
                need(page["status"]=="current" and page["selected"]==ORIGINAL and not page["disputes"]
                     and page["allowed"]["publish"], page["id"])
                business, = [item for item in page["facts"] if item["baseline"]]
                need(not business["claims"] and not business["conditions"], "no product acceptance")
                for fact in page["facts"]:
                    if fact["baseline"]:
                        continue
                    need(fact["role"]=="technical-conditions" and page["scope"]!="project"
                         and fact["plan_basis"]["business"]==business["ref"]
                         and rows[fact["ref"]]["content"]["criteria"]==fact["criteria"], "technical criteria")
                    facts.append(fact["ref"])
            need(len(facts)==len(set(facts))==15 and out["reading"].count("技术计划条件，产品终验另行记录")==15,
                 "technical scope label")
            results["views"].append(dict(digest=out["digest"], reading=digest(out["reading"]),
                                         pages=len(view["pages"]), technical=len(facts)))
            need(before==digest(inspect_ref(ORIGINAL, repo)["operations"])
                 and not git("status","--porcelain","--untracked-files=no"), "unmodified source")
    need(results["views"][0]==results["views"][1] and results["audits"]["first"]==results["audits"]["cold"],
         "cold reproduction")
    (output/"summary.json").write_text(json.dumps(results, indent=2)+"\n")
    print("verified",results["inventory"],len(results["tasks"]),results["views"][0])


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("inputs", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    run(args.inputs.resolve(), args.output.resolve())
