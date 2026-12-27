"""Re-read the actual 412-commit intake with a new index. Only use the locally archived bundle."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from loreactor.codec import digest, loads
from loreactor.restore import inspect_ref
from tools.bootstrap import check_restore, need
from tools.tdd import environment
from tools.verification import check_task, registered

SOURCE = "32c961e2d1df2b0b6a72259f8221bd860fcb6bb2baf03ae3050d53b738537e1f"
RECEIVED = "a5a2a7cc7251cc7080ef3023e3979b4abb1b7d51dd45c21deff70fbcd29d5950"
BUNDLE = "bc8d58a4bc5f5c3582f149d5d25bdccc65d034d57f37dcbe25dc530ca966935f"
BRANCH = "codex/20261228-test-m5-real-intake"


def check(policy, operations, verified, restored, resumed, team, plans):
    need(verified["commit"]==SOURCE and verified["channel"]=="checked" and not verified["unresolved"]
         and not verified["resolved"] and not verified["coverage"]["grants"]
         and len(verified["coverage"]["links"])==3825,"intake history or unexpected grant")
    need(resumed["state"]=="clean" and not any(resumed[k] for k in ("local","pending","retry","gaps")),
         "unclean worktree")
    need(verified["snapshot"]["commit"]==RECEIVED and len(operations)==2706,"committed rows")
    if restored is not None:
        need(restored["commit"]==RECEIVED and restored["total"]==restored["imported"]==len(operations),
             "restored rows")
    view = team["view"]
    need(digest(view)==team["digest"] and view["tip"]==view["commit"]==RECEIVED
         and view["parent"]==policy["parent"] and view["restricted"]==0,"pinned team view")
    need(Counter(p["scope"] for p in view["pages"])==
         {"project":10,"M3-technical":6,"M4-technical":9,"M5-technical":9},"page coverage")
    technical = set()
    for page in view["pages"]:
        baseline, = [fact for fact in page["facts"] if fact["baseline"]]
        need(not baseline["claims"] and not baseline["conditions"],"unearned product acceptance")
        for fact in page["facts"]:
            if fact["baseline"]:
                continue
            need(fact["role"]=="technical-conditions" and fact["plan_basis"]["business"]==baseline["ref"]
                 and page["scope"]!="project"
                 and fact["criteria"]==operations[fact["ref"]]["content"]["criteria"],"technical scope")
            technical.add(fact["ref"])
    need(len(technical)==24 and team["reading"].count("技术计划条件，产品终验另行记录")==24,
         "technical subjects")
    return dict(commit=view["commit"],operations=digest(operations),binding=verified["binding"],
                resumed=resumed["commit"],restored=len(operations),count=len(operations),
                published=team["published"],reading=digest(team["reading"]),view=team["digest"],
                plans=plans,pages=[{k:p[k] for k in ("id","scope","status","allowed","disputes","selected")}
                                  for p in view["pages"]])


def run(bundle,original,folder):
    need(sha256(bundle.read_bytes()).hexdigest()==BUNDLE,"original bundle")
    folder.mkdir(parents=True,exist_ok=False)
    with TemporaryDirectory() as tmp:
        env = dict(environment(tmp),PYTHONPATH=str(ROOT))
        repo = Path(tmp)/"copy"
        def git(*args):
            return subprocess.check_output(["git","--no-replace-objects",*args],
                        cwd=repo if repo.exists() else tmp,env=env).decode().strip()
        git("clone","-q","--no-local","-b",BRANCH,str(bundle),str(repo))
        git("remote","remove","origin")
        need(not git("remote") and not (repo/".loreactor/local").exists()
             and git("rev-parse","HEAD")==RECEIVED and git("rev-parse","HEAD^")==SOURCE
             and git("rev-list","--count","--first-parent",SOURCE)=="412","cold input")
        def call(label,*args,data=None):
            print(label,flush=True)
            answer = subprocess.run([sys.executable,"-P","-B","-S","-m","loreactor",*args],
                    cwd=repo,env=env,input=json.dumps(data).encode() if data is not None else b"",
                    capture_output=True,timeout=1800 if label=="audit" else 600)
            (folder/(label+".json")).write_bytes(answer.stdout or answer.stderr)
            need(answer.returncode==0 and not answer.stderr,label)
            return loads(answer.stdout)
        full = inspect_ref(RECEIVED,repo)["operations"]
        prior = inspect_ref(SOURCE,repo)["operations"]
        need(len(prior)==954 and all(full[k]==v for k,v in prior.items()),"original operations")
        witness = registered(repo)
        receipts = [check_task("M5-%02d"%i,repo,witness=witness) for i in range(1,8)]
        plans = {r["task"]:r["technical"] for r in receipts}
        need(all(r["final"]=="pending_user" for r in receipts),"review changed")
        verified = call("check","check","--ref",RECEIVED)
        restored = call("restore","restore","--ref",RECEIVED)
        policy = dict(schema="cross/1",parent="refs/heads/"+BRANCH,checks=[],
                      repository="offline/loreactor-m5-intake")
        config = repo/".git/loreactor/checks.json"
        config.parent.mkdir(exist_ok=True)
        config.write_text(json.dumps(policy))
        resumed = call("resume","work","resume",data={})
        audit = call("audit","work","audit",data={"plan":"M5-plan","task":"M5-07"})
        need(audit["status"]=="DONE" and not audit["gaps"] and audit["final"]=="pending_user","cold audit")
        inspected = call("tree","inspect-tree","--ref",RECEIVED,"--watch","docs")
        need(inspected["passed"] and inspected["tree_check"]["passed"],"tree")
        team = call("team","team-view","--ref",RECEIVED,"--publish")
        published = Path(team["path"]).resolve()
        need(published.is_relative_to(repo) and loads(published.read_bytes())==
             {k:team[k] for k in ("digest","view","reading")},"published bytes")
        cold = check(policy,full,verified,restored,resumed,team,plans)
        need(not git("status","--porcelain") and check_restore(original,cold)==team["digest"],"recovery")
    (folder/"summary.json").write_text(json.dumps(cold,ensure_ascii=False,indent=2)+"\n")
    print("confirmed",len(cold["pages"]),cold["view"])


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle",type=Path)
    parser.add_argument("original",type=Path)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    run(args.bundle.resolve(),loads(args.original.read_bytes()),args.output.resolve())
