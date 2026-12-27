"""Verify this batch offline. Read the fixed M3 ledger and exercise M4 in disposable repositories."""
import argparse
from hashlib import sha256
import json
import re
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from loreactor import ci
from loreactor.codec import canonical, loads, text
from loreactor.errors import LoreactorError
from tools import m4_batch
from tools.m4_trial import differences, trial

# The platform evidence belongs to the already accepted M4-11, never to the tip of this branch.
ARCHIVE = "docs/m4/evidence/M4-11.json"
RECEIPT = "8748e96800c0855377840a7dc9035ea967617258292043f761fb76d6b2c88ea2"
RUNS = (52089443736, 52089616573, 52089777202)


def history(repo, tool, ref):
    """The only reader of committed management operations here is the sealed M3."""
    entry = m4_batch.records(repo, tool)
    data = m4_batch._invoke(repo, tool, """
from loreactor.query_snapshot import snapshot
frame = snapshot(ref=json.load(sys.stdin)["ref"])
rows = {k:v["content"] for k,v in frame["operations"].items() if k.startswith("M4-")}
print(json.dumps(dict(records=rows, commit=frame["commit"], gaps=frame["gaps"])))
""", dict(ref=ref))
    return dict(data, entry=entry)


def _need(ok, name):
    if not ok:
        raise ValueError(name)


def _task(records, key, plan, grant, repo):
    task = plan["tasks"][key]
    slot = grant["tasks"][key]
    prep = records[key+"-prepare"]
    report = records[key+"-report"]
    body = report["body"]
    declaration = prep["declaration"]
    spec = slot["spec"]
    inputs = {t: (records[t+"-report"]["digest"] if t.startswith("M4-") else plan["external"][t]["report"])
              for t in task["inputs"]}
    _need(prep["status"] == "READY" and prep["plan_version"] == m4_batch.VERSION
          and prep["task_version"] == slot["task_version"] == task["task_version"]
          and prep["spec"] == declaration["version"] == body["spec"] == spec
          and body["inputs"] == prep["inputs"] == inputs and prep["task"] == body["task"] == key
          and prep["at"] == body["prepared_at"] and prep["op"] == report["preparation"], key+"-prepare")
    _need(body["verdict"] == "accepted" and body["final"] == "pending_user"
          and set(body["tdd"]) == set(declaration["tests"])
          and set(body["acceptance"]) == {r["id"] for r in declaration["acceptance"]}
          and all(r["status"] == "green" for r in body["tdd"].values())
          and all(r["status"] == "passed" for r in body["acceptance"].values()), key+"-report")

    def attachment(op, purpose):
        link = records[op]
        _need(link["purpose"] == purpose and link["bindings"]["M4-plan#"+key] == task["task_version"]
              and link["artifact"] == "artifact-" + link["sha256"], op)
        return link

    _need(attachment(key+"-sdd-file", "sdd")["sha256"] == spec, key+"-sdd-file")
    original = attachment(key+"-report-file", "report")
    _need(original["sha256"] == report["digest"] and original["path"] == report["path"]
          and re.fullmatch(r"[0-9a-f]{64}",original["version_id"]), key+"-report")
    outputs = body["handoff"]["outputs"]
    _need(set(outputs) == set(task["outputs"]) and all(map(text, outputs.values()))
          and text(body["handoff"]["result"]), key+"-outputs")
    # The reader and the archived file independently attest the report body.
    try:
        raw = m4_batch._git(repo,"cat-file","blob",original["version_id"])
        _need(sha256(raw).hexdigest()==report["digest"] and loads(raw)==body, key+"-report-body")
    except (subprocess.CalledProcessError, LoreactorError) as exc:
        raise ValueError(key+"-report-original") from exc
    evidence = attachment(key+"-result-file", "result")
    _need(evidence["path"] in body["evidence_files"], key+"-result-file")
    op = report["observation"]
    green = records[op]
    expected = "python3 -B -S docs/m4/tdd/"+key+".py"
    _need(body["command"] == body["red"]["command"] == expected, key+"-command")
    _need(green["status"] == "GREEN" and green["revision"] == body["revision"]
          and green["at"] == body["tested_at"] and records[green["red"]]["revision"] == body["red"]["revision"],
          op)
    chain = []
    while op:
        row = records[op]
        link = attachment(row["attachment"], row["phase"])
        _need(op not in chain and row["preparation"] == prep["op"] and row["op"] == op
              and link["commit"] == row["revision"] and link["path"] == "docs/m4/tdd/"+key+".py"
              and set(row["tests"]) == set(body["tdd"]) and text(row["observed"]), op)
        _need(row["command"] == expected, op+"-command")
        if op in (report["observation"],green["red"]):
            recorded = body if op == report["observation"] else body["red"]
            _need(link["version_id"] == recorded["test_file"], op+"-test-file")
        if row["phase"] == "red":
            _need(row["exit"] and "fail" in row["tests"].values() and row["status"] == "RED", op)
        else:
            _need(row["phase"] == "green" and row["red"] == row["previous"] and row["exit"] == 0
                  and set(row["tests"].values()) == {"pass"} and records[row["red"]]["phase"] == "red", op)
        chain.append(op)
        op = row["previous"]
    _need(green["red"] in chain and records[chain[-1]]["phase"] == "red", key+"-observations")
    stamps = [prep["at"], *(records[k]["at"] for k in reversed(chain))]
    if task["human"]:
        review = records[key+"-technical"]
        stamps.append(review["at"])
        opinions = {k:v["evidence"] for k,v in {**body["tdd"], **body["acceptance"]}.items()}
        _need(review["opinions"] == opinions and all(map(text, opinions.values())),key+"-opinions")
        _need(attachment(key+"-review-file", "review")["sha256"] == body["review"]
              and review["actor"] == grant["delegate"] == body["reviewer"] and review["role"] == "delegated_agent"
              and review["mandate"] == grant["op"] and review["action"] == "technical_review"
              and review["revision"] == body["revision"] and review["verdict"] == "accepted"
              and review["op"] == report["review"], key+"-technical")
    else:
        _need(report["review"] is None and body["reviewer_type"] == "tool", key+"-report")
    times = [m4_batch._instant(t) for t in [*stamps, report["at"]]]
    _need(times == sorted(times) and m4_batch._instant(grant["start"]) <= times[0]
          and times[-1] < m4_batch._instant(grant["end"]) and key not in grant["exclude"], key+"-time")
    return dict(revision=body["revision"], report=report["digest"], inputs=inputs, prepared=prep["at"],
                submitted=report["at"], delegated=task["human"], observations=len(chain),
                evidence=evidence["path"], issues=body.get("issues", []))


def _issues(records, tasks, gaps, later):
    issues = {}
    referenced = {i for row in tasks.values() for i in row["issues"]}
    # A partial handoff may exclude an issue only when all named tasks are later.
    # Keep unknown impact and every issue explicitly referenced by a report.
    found = {r["issue"] for r in records.values()
             if r.get("batch") == "M4-execution" and "issue" in r
             and not (isinstance(r.get("affected"), list) and r["affected"]
                      and all(key in later for key in r["affected"]))}
    for issue in sorted(found | referenced):
        try:
            op = issue+"-observed"
            first = records[op]
            item = first
            if first["blocking"]:
                item = records[issue+"-closed"]
                _need(item["prior"] == op and item["status"] == "resolved" and text(item["fix"])
                      and set(item["reviews"]) >= set(first["affected"]) | set(item["affected"])
                      and all(map(text, item["reviews"].values())), issue+"-closed")
            _need(item["issue"] == first["issue"] == issue and not item["blocking"]
                  and item["evidence"] and item["affected"] and item["next"], issue)
            absent = [k for k in item["affected"] if k in tasks and issue not in tasks[k]["issues"]]
            issues[issue] = dict(status=item["status"], affected=item["affected"], evidence=item["evidence"],
                                 missing_from_task_index=absent, original=op, latest=item["op"])
        except (KeyError, TypeError, ValueError) as error:
            gaps.append(issue+" "+str(error))
    return issues


def lineage(data, through=13, *, repo=ROOT):
    records = data["records"]
    tasks, gaps = {}, list(data["gaps"])
    for key in m4_batch.KEYS:
        if key not in records or data["entry"].get(key) != records[key]:
            gaps.append(key)
    try:
        gaps.extend(m4_batch.assess(data["entry"], "M4-01")["gaps"])
        for key in m4_batch.TASKS[:through]:
            try:
                tasks[key] = _task(records, key, records["M4-plan"], records["M4-delegation"], repo)
            except (KeyError, ValueError, TypeError, AttributeError) as error:
                gaps.append(key+" "+str(error))
        issues = _issues(records, tasks, gaps, m4_batch.TASKS[through:])
    except (KeyError, ValueError, TypeError, AttributeError) as error:
        gaps.append("entry "+str(error))
        issues = {}
    return dict(tasks=tasks, issues=issues, gaps=gaps, manager=m4_batch.FROZEN, commit=data["commit"])


def platform(data):
    """Check archived identities and observations. Never issue a fresh permission."""
    runs, gaps = [], []
    try:
        setup = data["initial"]
        repo = setup["repo"]
        branch = "refs/heads/" + setup["branch"]
        _need(repo == "octo-kevin/loreactor" and branch == "refs/heads/codex/20261227-test-loreactor-ci"
              and data["workflow_id"] == 470130842, "platform origin")
        _need(data["infra"]["job"]["conclusion"] == "failure"
              and any(s["name"] == "Inspect received commit" and s["conclusion"] == "skipped"
                      for s in data["infra"]["job"]["steps"]), "environment failure")
        for item, number in zip(data["platform"], RUNS, strict=True):
            commit, run, job = item["sha"], item["run"], item["job"]
            local, observed = item["local"], item["observation"]
            report = observed["report"]
            failed = number == RUNS[1]
            outcome = "failure" if failed else "success"
            status = "failed" if failed else "passed"
            _need(run["id"] == number == job["run_id"] and run["workflow_id"] == data["workflow_id"]
                  and job["status"] == run["status"] == "completed" and job["name"] == "knowledge"
                  and job["conclusion"] == run["conclusion"] == outcome
                  and item["reread"]["jobs"] == [job] and item["reread"]["runs"] == [run]
                  and any(s["name"] == "Inspect received commit" and s["conclusion"] == outcome
                          for s in job["steps"]), "run "+str(number))
            _need(item["subject"]["sha"] == item["pushed"]["sha"] == item["file"]["commit"] == commit
                  and item["file"]["path"] == setup["workflow"] and item["file"]["match"]
                  and local["action"]["after"] == local["commit"] == observed["commit"] == commit
                  and local["action"]["ref"] == branch
                  and item["after"]["refs"] == {**item["before"]["refs"], branch:commit}
                  and ["runs", repo, commit, "push"] in item["api"], "event "+commit)
            _need(observed["run"] == f'{number}/job/{job["id"]}' and ci.valid(report, historical=True)
                  and all(observed[k] == report[k] for k in ("commit","name","repository","project","rule"))
                  and observed["status"] == report["status"] == status and report["repository"] == repo
                  and report["digest"] == local["digest"] and local["byte_equal"] and item["local_equal"]
                  and local["exit"] == int(failed) and local["unchanged"]
                  and sha256(canonical(report)+b"\n").hexdigest() == local["stdout_sha256"],
                  "report "+commit)
            if failed:
                _need({"DISPUTE", "UNREVIEWED_MATERIAL"} <= {p["code"] for p in report["problems"]},
                      "missing failure")
            runs.append(dict(commit=commit, run=number, job=job["id"], status=status,
                             digest=report["digest"], workflow=setup["workflow_digest"]))
        _need(len({r["commit"] for r in runs}) == 3, "missing versions")
        # Bind the remaining metadata, including the adapter, old tree observations
        # and API calls, to the same evidence bytes even for an in-memory review.
        raw = (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
        _need(sha256(raw).hexdigest() == RECEIPT, "different M4-11 archive")
    except (TypeError, KeyError, ValueError, AttributeError) as error:
        gaps.append("platform "+str(error))
    return dict(runs=runs, gaps=gaps, scope="archive_only")


def result(commit, through, gaps):
    technical = "blocked" if gaps else "verified" if through == len(m4_batch.TASKS) else "in_progress"
    return dict(commit=commit, technical=technical, gaps=gaps, final="pending_user",
                independent="separate", merge="not_performed")


def _audits(repo, tool, tasks):
    """Use the original M3 gate, including its artifact and delegation validation."""
    return m4_batch._invoke(repo, tool, """
from loreactor.workspace import Workspace
from loreactor.workflow import audit
from loreactor.errors import LoreactorError
work, checks = Workspace(), {}
for key in json.load(sys.stdin):
    try:
        data = audit(work, dict(plan="M4-plan", task=key))
        checks[key] = dict(status=data["status"], revision=data["revision"], gaps=data["gaps"],
                           final=data["final"], delegated=data["delegated"],
                           observations=len(data["observations"]), attachments=len(data["attachments"]),
                           outcomes=len(data["outcomes"]))
    except LoreactorError as error:
        checks[key] = dict(status="STALE", gaps=[error.as_dict()])
print(json.dumps(checks))
""", tasks)


def verify(through, *, root=ROOT):
    """Verify a clean checkout and repeat the synthetic trial away from the caller."""
    git = m4_batch._git
    tip = git(root, "rev-parse", "HEAD").decode().strip()
    paths = ("loreactor", "tools", "skills", "docs/m4", ".loreactor/records")
    _need(not git(root, "status", "--porcelain", "--", *paths), "unclean release inputs")
    with TemporaryDirectory() as tmp:
        tool, repo = Path(tmp)/"manager", Path(tmp)/"review"
        git(root, "clone", "--quiet", "--no-local", "--no-checkout", str(root), str(repo))
        git(repo, "-c", "core.hooksPath=/dev/null", "checkout", "--quiet", "--detach", tip)
        m4_batch.install(repo, tool)
        chain = lineage(history(repo, tool, tip), through, repo=repo)
        audits = _audits(repo, tool, m4_batch.TASKS[:through])
        gaps = list(chain["gaps"])
        for key, row in audits.items():
            entry = chain["tasks"].get(key, {})
            if (row["status"] != "DONE" or row["gaps"] or row["final"] != "pending_user"
                    or not row["outcomes"] or not row["attachments"]
                    or any(row[k] != entry.get(k) for k in ("revision","delegated","observations"))):
                gaps.append(key+" frozen audit")
        proof = (repo/ARCHIVE).read_bytes()
        _need(sha256(proof).hexdigest() == RECEIPT, "M4-11 archive mismatch")
        archived = loads(proof)
        workflow = (repo/"docs/m4/ci/actions/push.yml").read_bytes()
        _need(sha256(workflow).hexdigest() == archived["initial"]["workflow_digest"], "workflow mismatch")
        platform_log = platform(archived)
        gaps.extend(platform_log["gaps"])
        run = trial()
        gaps.extend(differences(run))
        if through == 13 and not gaps:
            product = chain["tasks"]["M4-13"]["revision"]
            if git(repo, "diff", "--name-only", product, tip, "--", "loreactor", "skills", "tools", "docs/m4/ci"):
                gaps.append("changed product")
        _need(git(root, "rev-parse", "HEAD").decode().strip() == tip, "changed checkout")
        return dict(result(tip, through, gaps), lineage=chain, audits=audits, platform=platform_log, trial=run)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", choices=(12,13), type=int, default=13,
                        help="12 checks inputs during handoff, 13 requires the sealed final report")
    args = parser.parse_args()
    try:
        summary = verify(args.through)
    except (OSError, ValueError, LoreactorError, subprocess.CalledProcessError) as error:
        parser.exit(1, "handoff unavailable: "+str(error)+"\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return int(bool(summary["gaps"]))


if __name__ == "__main__":
    sys.exit(main())
