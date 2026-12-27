"""Inspect a real task handoff. History is readable even when current inputs have changed."""
from hashlib import sha256
from pathlib import Path

from .analysis import require
from .codec import fields, text, loads
from .errors import LoreactorError
from .gate import gate
from .receipts import _attachment_pins, _last
from .issue_state import heads
from .mandate import check_mandate, review_status
from .planning import plan_status
from .release import inventory
from .retention import retention
from .snapshot import Snapshot
from .specification import artifact_bytes
from .workspace import get


def review_path(work, data):
    """Explain eligibility for review, without creating an authorization or a sign-off."""
    try:
        require(isinstance(data, dict) and data.get("action") == "technical_review", "REVIEW_REQUIRED")
        request = dict(data)
        if "expect" not in request:
            request["expect"] = work.frame()["version"]
        proof = check_mandate(work, request)
        return dict(delegated=True, options=["human","delegated_agent"], basis=proof)
    except LoreactorError as error:
        return dict(delegated=False, options=["human","pending_mandate"], reason=error.as_dict())


def _observations(frame, prep, start, gaps):
    chain, seen = [], set()
    while start:
        require(start not in seen, "OBSERVATION_CYCLE", op=start)
        seen.add(start)
        row = get(frame, start, "task.observation")["content"]
        require(row["preparation"] == prep["op"], "OBSERVATION_MISMATCH")
        chain.append(row)
        start = row.get("previous")
    if not chain or chain[0]["phase"] != "green" or chain[0].get("red") not in seen:
        gaps.append(dict(code="MISSING_RED_GREEN"))
    return list(reversed(chain))


def _artifacts(work, frame, check, prep, observations, gaps):
    tree = Snapshot.scan(frame["commit"], work.repo)
    files = {f.path:f.oid for f in tree.files if f.mode in ("100644","100755")}
    key = prep["task"]
    selected = [link for task,link in _attachment_pins(frame,check["bindings"]) if task == key]
    anchors = {r["attachment"] for r in observations if r.get("attachment")}
    result = []
    for op,row in sorted(frame["operations"].items()):
        if row["kind"] != "attachment":
            continue
        link = row["content"]
        if link["bindings"].get(prep["plan"]+"#"+key) != prep["task_version"]:
            continue
        spec = link["purpose"] == "sdd" and link["sha256"] == prep["spec"]
        if not spec and link not in selected and op not in anchors:
            continue
        live = spec or link in selected
        match = files.get(link["path"]) == link["version_id"]
        try:
            source, raw = artifact_bytes(work.repo,frame,link["path"],link["commit"])
            require(source["version"] == link["version_id"] and sha256(raw).hexdigest() == link["sha256"],
                    "DAMAGED_ARTIFACT")
        except LoreactorError as err:
            gaps.append(dict(op=op, **err.as_dict()))
        if live and not match:
            gaps.append(dict(code="STALE_ATTACHMENT", op=op, path=link["path"]))
        result.append(dict(op=op, active=live, matches=match, **{k:link[k] for k in
                           ("path","commit","version_id","sha256","purpose")}))
    return result


def audit(work, data):
    """Restore a task's reviewed boundary, proof chain and outstanding findings."""
    require(fields(data, ("plan","task"), ("expect","policy")) and text(data["task"]), "INVALID_REQUEST")
    frame = work.frame(data.get("expect"))
    plan = plan_status(frame,data["plan"])
    key = data["task"]
    require(key in plan["tasks"], "UNKNOWN_TASK")
    task = plan["tasks"][key]
    verdict = gate(work,dict(data, expect=frame["version"]))
    check = _last(frame,plan["batch"],key)
    require(check, "NO_REPORT", task=key)
    prep = get(frame,check["preparation"],"task.prepare")["content"]
    claim = get(frame,check["report"],"task.report")["content"]
    gaps = list(retention(work,dict(expect=frame["version"]))["gaps"])
    if verdict["status"] != "DONE":
        gaps.append(dict(code="GATE_NOT_DONE",status=verdict["status"],reasons=verdict.get("reasons",[])))
    if prep["plan"] != plan["op"] or prep["task_version"] != task["task_version"]:
        gaps.append(dict(code="PLAN_CHANGED"))
    observations = _observations(frame,prep,check["observation"],gaps)
    attachments = _artifacts(work,frame,check,prep,observations,gaps)
    body = claim["body"]
    delegated = False
    if body.get("reviewer_type") == "delegated_agent":
        validity = review_status(frame,claim.get("review"),expected=dict(
            task=key, plan=prep["plan"], spec=prep["spec"], inputs=prep["inputs"],
            revision=body["revision"], actor=body["reviewer"], verdict=body["verdict"]))
        delegated = validity["valid"]
        if not delegated:
            gaps.append(dict(code="INVALID_REVIEW", reasons=validity["reasons"]))
    issues = [r for r in heads(frame) if r["batch"] == plan["batch"] and key in r["affected"]]
    results = [dict(r["content"], op=k) for k,r in sorted(frame["operations"].items())
               if r["kind"]=="outcome" and r["content"].get("report")==check["report"]]
    return dict(status="STALE" if gaps else "DONE", final="pending_user", version=frame["version"],
                commit=frame["commit"], task=task, plan=prep["plan"], approval=task["review"],
                requirements=task["criteria"], upstream=prep["upstream"], prepared_at=prep["at"],
                report=check["report"], revision=body.get("revision"), submitted_at=claim["at"],
                acceptance=body.get("acceptance"), handoff=body.get("handoff"), observations=observations,
                review=claim.get("review"), delegated=delegated, issues=issues, gaps=gaps,
                outcomes=results, attachments=attachments)


def package(work, data):
    """Inspect the installed tool, not untrusted release files in the target checkout."""
    require(data == {}, "INVALID_REQUEST")
    root = Path(__file__).resolve().parents[1]
    path = root / "docs/m3/release.json"
    require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root),
            "MISSING_MANIFEST")
    problems = inventory(loads(path.read_bytes()),root)
    return dict(ready=not problems, gaps=problems, final="pending_user")
