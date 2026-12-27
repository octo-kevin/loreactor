"""Read self-use receipts at their own commits. No command from a report is executed."""
from hashlib import sha256
from pathlib import Path
import shlex
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from loreactor.codec import digest, loads
from loreactor.delivery import evaluate
from loreactor.mandate import review_status
from loreactor.outcomes import outcomes
from loreactor.planning import plan_status
from loreactor.query_snapshot import snapshot
from loreactor.receipts import check_import, _last
from loreactor.snapshot import Snapshot, git
from loreactor.specification import parse_spec
from loreactor.workspace import get
from tools.bootstrap import check_change, check_delivery, need, oid
from tools.tdd import declared


def field(row,keys):
    return {k:row[k] for k in keys.split()}


def reaches(rows, key, target):
    seen, todo = set(),[key]
    while todo:
        name = todo.pop()
        if name==target:
            return True
        if name not in seen:
            seen.add(name)
            todo.extend(rows[name]["refs"])
    return False


def fixed(repo, commit):
    need(oid(commit),"full commit id")
    frame = snapshot(repo,ref=commit)
    need(frame["commit"]==commit and frame["healthy"],"healthy committed source")
    return frame


def test_origin(phase, obs, att, prep, revision, command):
    """A file may serve both phases. The observation must identify one particular execution."""
    # Match gate.observe and also require this trial's command to name the attached script.
    task,plan = prep["task"],prep["plan"]
    need(phase==obs["phase"] and phase in ("red","green")
         and att["purpose"] in ("test",phase,"observation")
         and att["commit"]==obs["revision"] and obs["task"]==task
         and att["bindings"].get(plan+"#"+task)==prep["task_version"]
         and obs["preparation"]==prep["op"] and obs["command"]==command
         and shlex.split(command)==["python3","-B","-S",att["path"]]
         and any(u["revision"]==revision and u["task"]==task and u["plan"]==plan
                 for u in att["uses"]),"test provenance")


def delivery(repo, claim):
    """Extract the witness from Git, including the matching source and original reviewed version."""
    tip, report, source = claim["commit"],claim["report"],claim["source"]
    frame = fixed(repo,tip)
    rows = frame["operations"]
    tree = Snapshot.scan(tip,repo)
    files = {f.path:f.oid for f in tree.files if f.mode in ("100644","100755")}
    def raw(op,kind):
        return get(frame,op,kind)["content"]

    entry = raw(report,"task.report")
    name = entry["task"]
    body = entry["body"]
    data = tree.read(entry["path"],files[entry["path"]])
    need(loads(data)==body and entry["digest"]==sha256(data).hexdigest(),"original report")
    prep = raw(entry["preparation"],"task.prepare")
    plan = plan_status(frame,prep["plan"])
    task = plan["tasks"][name]
    approval = raw(task["review"],"plan.review")
    need(approval["plan_version"]==prep["plan_version"]==plan["plan_version"] and
         name in approval["approve"] and task["ready"] and prep["task_version"]==task["task_version"],
         "reviewed plan")
    spec = parse_spec(tree.read(prep["path"],files[prep["path"]]),name,task,frame=frame,plan=prep["plan"],path=prep["path"])
    need(spec==prep["declaration"] and prep["spec"]==spec["version"],"approved task specification")
    check = _last(frame,prep["batch"],name)
    need(check["report"]==report and check["digest"]==entry["digest"] and
         check["observation"]==entry["observation"],"current registered check")
    check_import(frame,files,name,body)
    review = review_status(frame,entry["review"],expected=dict(task=name,task_version=task["task_version"],
        action="technical_review",inputs=prep["inputs"],revision=body["revision"],spec=body["spec"],
        actor=body["reviewer"],verdict="accepted"))
    need(review["valid"] and body["reviewer_type"]=="delegated_agent"
         and body["final"]==check["final"]=="pending_user","review authority")
    need(set(spec["tests"]+spec["criteria"]) <= review["review"]["opinions"].keys(),"all opinions")
    need(evaluate(spec,prep["inputs"],body,authorized=True)["status"]=="DONE","technical report")

    revision, = {c["revision"] for c in task["criteria"]}
    requirement = raw(revision,"revision")
    request = raw(source,"source")
    original = raw(request["original"],"original")
    need(request["origin"]=="chat" and original["text"]==claim["request"]
         and reaches(rows,revision,source) and requirement["status"]=="confirmed","request provenance")
    need(set(requirement["criteria"])=={c["criterion"] for c in task["criteria"]},"plan coverage")
    subject = field(requirement,"id scope")
    records = [r["content"] for r in rows.values() if r["kind"]=="outcome"
               and r["content"].get("report")==report]
    need({r["criterion"] for r in records}==set(requirement["criteria"]),"accepted criteria")
    for r in records:
        evidence = raw(r["op"]+"#evidence","evidence")
        need(evidence["status"]=="verified" and evidence["outcome"]==r["op"]
             and evidence["proof"]==r["proof"],"outcome evidence")

    def observation(op,phase):
        obs = raw(op,"task.observation")
        att = raw(obs["attachment"],"attachment")
        need(prep["op"]==entry["preparation"] and prep["task"]==name
             and {entry["preparation"],obs["attachment"]}<=set(rows[op]["refs"]),"bound preparation")
        test_origin(phase,obs,att,prep,revision,body["command"])
        script = Snapshot.scan(obs["revision"],repo).read(att["path"],att["version_id"])
        need(sha256(script).hexdigest()==att["sha256"],"test blob")
        log = claim[phase]
        need(all(obs[k]==log[k] for k in ("revision","command","exit")) and
             sha256(log["log"].encode()).hexdigest()==log["sha256"],"recorded execution")
        return dict(attempt=op,**field(obs,"revision command exit tests"),
                    test=att["version_id"],log=log["log"]),list(declared(script).elements())

    green,methods = observation(entry["observation"],"green")
    red,earlier = observation(raw(entry["observation"],"task.observation")["red"],"red")
    need(methods==earlier and {m.split("_")[1] for m in methods}==set(spec["tests"]),"declared groups")
    for a,b in ((prep["commit"],red["revision"]),(red["revision"],green["revision"]),(green["revision"],tip)):
        git(repo,"merge-base","--is-ancestor",a,b)
    result = dict(source=source,requirement=subject["id"],scope=subject["scope"],days=claim["days"],
                  revision=revision,prior=requirement["supersedes"],plan=prep["plan"],task=name,
                  task_version=task["task_version"],approval=task["review"],spec=prep["spec"],
                  preparation=entry["preparation"],methods=methods,red=red,green=green,review=entry["review"],
                  report=dict(ref=report,product=body["revision"],spec=body["spec"],
                              **field(check,"observation status final")),outcomes=records)
    check_delivery(result)
    class Recorded:
        def frame(self,expect=None):
            return frame
    final = outcomes(Recorded(),subject)
    page = final["requirements"][subject["id"]]
    need(final["status"]==page["status"]=="passed" and page["revisions"]==[revision]
         and {ref for c in page["conditions"] for ref in c["current"]}=={r["op"] for r in records},
         "outcomes still effective at handoff")
    return result,rows


def window(trial,rows):
    """Ground the measured window in a registered objective and its product result."""
    for row in trial["outcomes"]:
        source = rows[row["rule"]]
        rule = source["content"]
        if source["kind"]!="criterion" or rule["mode"]!="objective":
            continue
        if (type(row.get("actual")) is int and type(rule.get("expected")) is int
                and row["actual"]==rule["expected"]==trial["days"]
                and row["revision"]==rule["revision"]==trial["revision"]
                and row["id"]==rule["id"]==trial["requirement"]
                and row["scope"]==rule["scope"]==trial["scope"] and rule["criterion"]==row["criterion"]):
            return row["actual"]
    raise ValueError("bootstrap: no observed calendar length")


def unaccepted(page,revision,expected):
    """An aggregate pending result may hide one condition passed with a superseded proof."""
    conditions = page["conditions"]
    need(page["revisions"]==[revision] and not page["conflicts"] and not page["gaps"]
         and page["status"]=="pending","actual replacement")
    need(expected and len(conditions)==len(expected) and
         {row["criterion"] for row in conditions}==expected and
         all(row["status"]=="pending" and not row["current"] and not row["evidence"]
             for row in conditions),"stale or incomplete replacement criteria")


def verify(repo,manifest):
    one,two = manifest["rounds"]
    first,prior = delivery(repo,one)
    last,current = delivery(repo,two)
    need((window(first,prior),window(last,current))==(7,14),"measured dates")
    pending = fixed(repo,manifest["pending"])
    need(all(prior[k]==current[k]==pending["operations"][k] for k in prior),"first delivery was rewritten")
    for a,b in ((one["commit"],pending["commit"]),(pending["commit"],two["commit"])):
        need(a!=b,"separate replacement receipt")
        git(repo,"merge-base","--is-ancestor",a,b)
    revision = last["revision"]
    need(revision in pending["operations"] and last["report"]["ref"] not in pending["operations"],
         "intervening revision")
    class Between:
        def frame(self,expect=None):
            return pending
    wait = outcomes(Between(),dict(id=last["requirement"],scope=last["scope"]))
    detail = wait["requirements"][last["requirement"]]
    unaccepted(detail,revision,{row["criterion"] for row in last["outcomes"]})
    reports = check_change(first,last,wait["status"])
    return dict(reports=reports,between=wait["status"],operations=len(current),
                first=digest(prior),last=digest(current),final="pending_user")


if __name__=="__main__":
    import argparse
    import json
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("repo",type=Path)
    cli.add_argument("manifest",type=Path)
    args = cli.parse_args()
    print(json.dumps(verify(args.repo,loads(args.manifest.read_bytes())),indent=2))
