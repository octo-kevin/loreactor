"""Report-only task gate. Never import or execute files from the target repository."""
from hashlib import sha256
import posixpath
import re

from .analysis import require
from .codec import digest, fields, loads, text
from .delivery import evaluate, legacy
from .cross import guarded
from .errors import LoreactorError
from .mandate import review_status
from .issue_state import blockers
from .materials import instant
from .planning import plan_status
from .snapshot import Snapshot, git
from .specification import parse_spec
from .workspace import event, get


def _read(tree, path):
    entry = next((f for f in tree.files if f.path == path), None)
    require(entry, "FILE_MISSING", path=path)
    return tree.read(path, entry.oid)


def _head(frame, kind, **filters):
    rows = {key: row["content"] for key, row in frame["operations"].items() if row["kind"] == kind
            and all(row["content"].get(k) == v for k,v in filters.items())}
    tips = rows.keys() - {r.get("previous") for r in rows.values()}
    require(len(tips) == int(bool(rows)), "COMPETING_RECORDS", records=sorted(tips))
    return next(iter(tips), None)


def _last(frame, batch, key):
    op = _head(frame, "task.check", batch=batch, task=key)
    return get(frame, op, "task.check")["content"] if op else None


def _basis(frame, tree, plan, key, *, policy=None, action="implement", previous=None):
    require(text(key) and key in plan["tasks"], "UNKNOWN_TASK", task=key)
    task = plan["tasks"][key]
    require(task["ready"], "PLAN_NOT_READY", task=key, gaps=task["gaps"], waits=task["blocked_by"])
    controls = []
    for owner in task["criteria"]:
        check = guarded(frame, owner["id"], owner["scope"], policy=policy, required=bool(previous))
        require(check["allowed"][action], "ACTION_RESTRICTED", action=action, reasons=check["reasons"])
        if "cross" in check:
            controls.append(check["cross"])
    if previous:
        require([r["config"] for r in controls]==[r["config"] for r in previous], "POLICY_CHANGED")
    return dict(task,controls=controls)


def _attachment_pins(frame, bindings):
    """Read the recorded object IDs, including receipts predating explicit attachment pins."""
    targets = {}
    tests = {}
    for row in frame["operations"].values():
        if row["kind"] != "task.check":
            continue
        check = row["content"]
        task = check.get("task")
        if task not in bindings or check["digest"] != bindings[task]["digest"]:
            continue
        prep = get(frame, check["preparation"], "task.prepare")["content"]
        binding = prep["plan"]+"#"+task
        targets[binding, check["task_version"], row["head"]] = task
        obs = get(frame, check["observation"], "task.observation")["content"]
        if obs.get("attachment"):
            tests[obs["attachment"]] = task
    for op, row in frame["operations"].items():
        if row["kind"] != "attachment":
            continue
        link = row["content"]
        if op in tests:
            yield tests[op], link
        elif link["purpose"] in ("review", "report", "result", "mandate"):
            for key, version in link["bindings"].items():
                task = targets.get((key, version, row["head"]))
                if task:
                    yield task, link


def _verify_materials(frame, files, bindings):
    for task, link in _attachment_pins(frame, bindings):
        require(files.get(link["path"]) == link["version_id"], "STALE_EVIDENCE",
                task=task, path=link["path"], commit=link["commit"])


def _fresh(frame, tree, plan, bindings):
    """Propagate invalidation through small version pins, not ancestor reports or tests."""
    files = {f.path:f.oid for f in tree.files if f.mode in ("100644","100755")}
    _verify_materials(frame, files, bindings)
    for key, pin in bindings.items():
        require(pin.get("files"), "STALE_EVIDENCE", task=key)
        for name, version in pin["files"].items():
            require(files.get(name) == version, "STALE_EVIDENCE", task=key, path=name)
        if key in plan["external"]:
            require(plan["external"][key]["report"] == pin["digest"], "STALE_REPORT", task=key)
        else:
            issues = blockers(frame,plan["batch"],key)
            require(not issues, "ISSUE_PENDING", issues=issues)
            current = _last(frame, plan["batch"], key)
            require(current and current["status"] == "DONE"
                    and _head(frame, "task.observation", preparation=current["preparation"])
                    == current["observation"] and current["digest"] == pin["digest"]
                    and current["task_version"] == plan["tasks"][key]["task_version"],
                    "STALE_REPORT", task=key)


def _source(frame, tree, plan, task, key, path, override):
    if key in plan["external"]:
        file = override or posixpath.join(posixpath.dirname(posixpath.dirname(path)), "reports", key+".json")
        files = {}
        result = legacy(tree, path, report_path=file, expected=plan["external"][key]["report"], pins=files)
        require(result["task"] == key, "INVALID_HANDOFF", task=key)
        pins = {key:dict(path=path, report_path=file, spec=result["spec"], digest=result["digest"], files=files)}
        _verify_materials(frame, {f.path:f.oid for f in tree.files if f.mode in ("100644","100755")}, pins)
        return result, pins
    check = _last(frame, plan["batch"], key)
    require(check and check["status"] == "DONE", "PREDECESSOR_NOT_DONE", task=key,
            status=check["status"] if check else "PENDING")
    require(check["path"] == path, "SPEC_INPUT", source=key, path=path)
    _fresh(frame, tree, plan, check["bindings"])
    report = get(frame, check["report"], "task.report")["content"]
    require(report["digest"] == check["digest"], "STALE_REPORT", task=key)
    body = report["body"]
    result = dict(task=key, revision=body["revision"], spec=body["spec"],
                  digest=check["digest"], **{k:body["handoff"][k] for k in ("outputs","result","limits")})
    return result, check["bindings"]


def prepare(work, data):
    keys = ("op","expect","plan","task","path","at")
    require(fields(data, keys, ("policy","reports")) and all(text(data[k]) for k in keys)
            and isinstance(data.get("reports",{}),dict), "INVALID_PREPARATION")
    instant(data["at"])
    frame = work.frame(data["expect"])
    plan = plan_status(frame,data["plan"])
    key = data["task"]
    tree = Snapshot.scan(frame["commit"], work.repo)
    task = _basis(frame, tree, plan, key, policy=data.get("policy"))
    require(posixpath.basename(data["path"]) == key+".md", "SPEC_TASK", task=key)
    decl = parse_spec(_read(tree, data["path"]), key, task, frame=frame, plan=data["plan"], path=data["path"])
    refs = [data["plan"]+"#"+key, task["review"]]
    upstream, pins, problems = {}, {}, []
    for parent, resources in task["inputs"].items():
        try:
            path = posixpath.normpath(posixpath.join(posixpath.dirname(data["path"]),decl["links"][parent]))
            source, bindings = _source(frame, tree, plan, task, parent, path, data.get("reports",{}).get(parent))
            require(set(resources) <= source["outputs"].keys(), "MISSING_OUTPUT", task=parent)
            require(all(k not in pins or pins[k] == val for k,val in bindings.items()),
                    "INCONSISTENT_VERSIONS", task=parent)
            pins.update(bindings)
            upstream[parent] = dict(source, outputs={r:source["outputs"][r] for r in resources})
            if parent in plan["tasks"]:
                refs.append(_last(frame,plan["batch"],parent)["report"]+"#check")
        except LoreactorError as error:
            problems.append(dict(parent=parent, reason=error.as_dict()))
    require(not problems, "TASK_BLOCKED", reasons=problems)
    body = dict(data, batch=plan["batch"], task_version=task["task_version"], plan_version=plan["plan_version"],
                inputs={p:u["digest"] for p,u in upstream.items()}, bindings=pins, spec=decl["version"],
                declaration=decl, upstream=upstream, status="READY", commit=tree.commit)
    if task["controls"]:
        body["controls"] = task["controls"]
    work.append([event(data["op"],"task.prepare",body,refs=refs)],expect=data["expect"])
    return body


def _prepared(work, data, action="implement"):
    frame = work.frame(data["expect"])
    tree = Snapshot.scan(frame["commit"], work.repo)
    prep = get(frame, data["preparation"], "task.prepare")["content"]
    plan = plan_status(frame, prep["plan"])
    policy = data.get("policy",prep.get("policy"))
    if prep.get("policy"):
        require(isinstance(policy,dict) and policy.get("required") == prep["policy"]["required"]
                and policy.get("blocks",[]) == prep["policy"].get("blocks",[]), "POLICY_CHANGED")
    task = _basis(frame,tree,plan,prep["task"],policy=policy,action=action,previous=prep.get("controls"))
    require(instant(data["at"]) >= instant(prep["at"]), "TIME_ORDER")
    require(task["task_version"] == prep["task_version"]
            and sha256(_read(tree, prep["path"])).hexdigest() == prep["spec"], "STALE_SPEC")
    _fresh(frame, tree, plan, prep["bindings"])
    return frame, tree, prep


def observe(work, data):
    keys = ("op","expect","preparation","phase","revision","command","observed","at")
    require(fields(data, (*keys,"tests","exit"), ("policy","attachment"))
            and all(text(data[k]) for k in keys) and data["phase"] in ("environment","red","green")
            and type(data["exit"]) is int and isinstance(data["tests"],dict), "INVALID_OBSERVATION")
    frame, tree, prep = _prepared(work,data)
    previous = _head(frame,"task.observation",preparation=prep["op"])
    prior = get(frame,previous)["content"] if previous else None
    tests, phase = data["tests"], data["phase"]
    expected = set(prep["declaration"]["tests"])
    require(re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", data["revision"])
            and tests.keys() <= expected and all(s in ("pass","fail","skipped") for s in tests.values()),
            "INVALID_OBSERVATION")
    git(work.repo,"merge-base","--is-ancestor",data["revision"],tree.commit,error="UNKNOWN_REVISION")
    git(work.repo,"merge-base","--is-ancestor",prep["commit"],data["revision"],error="STALE_OBSERVATION")
    if prior:
        require(instant(data["at"]) >= instant(prior["at"]), "TIME_ORDER")
    red = prior.get("red") if prior else None
    if phase == "red":
        require(data["exit"] != 0 and "fail" in tests.values(), "NOT_RED")
        red = data["op"]
    elif phase == "green":
        require(red and data["exit"] == 0 and tests.keys() == expected
                and set(tests.values()) == {"pass"}, "NOT_GREEN")
        git(work.repo,"merge-base","--is-ancestor",get(frame,red)["content"]["revision"],
            data["revision"],error="STALE_OBSERVATION")
    else:
        require(data["exit"] != 0, "NOT_ENVIRONMENT_FAILURE")
    refs = [prep["op"]] + ([previous] if previous else [])
    if "attachment" in data:
        link = get(frame,data["attachment"],"attachment")["content"]
        require(link["commit"] == data["revision"] and link["purpose"] in ("test",phase,"observation")
                and link["bindings"].get(prep["plan"]+"#"+prep["task"]) == prep["task_version"],
                "OBSERVATION_MISMATCH")
        refs.append(data["attachment"])
    body = dict(data, status=phase.upper(), previous=previous, red=red, task=prep["task"])
    work.append([event(data["op"],"task.observation",body,refs=refs)],expect=data["expect"])
    return body


def _authorized(frame, prep, report, op, observed_at, submitted_at):
    if not op:
        return False
    subject = dict(task=prep["task"], task_version=prep["task_version"], batch=prep["batch"],
                   plan=prep["plan"], plan_version=prep["plan_version"], inputs=prep["inputs"],
                   spec=prep["spec"], actor=report.get("reviewer"), revision=report.get("revision"),
                   verdict="accepted", role="delegated_agent", action="technical_review")
    result = review_status(frame,op,expected=subject)
    if not result["valid"]:
        return False
    review = result["review"]
    decl = prep["declaration"]
    return (set(decl["tests"]+decl["criteria"]) <= review["opinions"].keys()
            and instant(observed_at) <= instant(review["at"]) <= instant(submitted_at))


def submit(work, data):
    keys = ("op","expect","preparation","observation","at")
    require(fields(data, keys, ("report","path","review","policy")) and all(text(data[k]) for k in keys)
            and ("report" in data) != ("path" in data), "INVALID_SUBMISSION")
    frame, tree, prep = _prepared(work,data,"accept")
    key, op = prep["task"], data["op"]
    obs = get(frame, data["observation"], "task.observation")["content"]
    require(obs["preparation"] == prep["op"] and _head(frame,"task.observation",preparation=prep["op"])
            == data["observation"], "OBSERVATION_MISMATCH")
    require(instant(data["at"]) >= instant(obs["at"]), "TIME_ORDER")
    if "path" in data:
        raw = _read(tree,data["path"])
        report, fingerprint = loads(raw), sha256(raw).hexdigest()
    else:
        report, fingerprint = data["report"], digest(data["report"])
    require(isinstance(report,dict), "INVALID_REPORT")
    authorized = _authorized(frame,prep,report,data.get("review"),obs["at"],data["at"])
    state = evaluate(prep["declaration"],prep["inputs"],report,authorized=authorized)
    if data.get("review") and report.get("reviewer_type") != "delegated_agent":
        state = dict(status="BLOCKED", reasons=[*state["reasons"],"REVIEWER_MISMATCH"])
    if (obs["revision"] != report.get("revision") or obs["command"] != report.get("command")
            or state["status"] == "DONE" and (obs["status"] != "GREEN" or not obs["red"])):
        state = dict(status="BLOCKED",reasons=[*state["reasons"],"OBSERVATION_MISMATCH"])
    issues = blockers(frame,prep["batch"],key)
    if issues and state["status"] == "DONE":
        state = dict(status="BLOCKED",reasons=["ISSUE_PENDING",*issues])
    previous = _head(frame, "task.check", batch=prep["batch"],task=key)
    refs = [prep["op"],obs["op"]]
    if data.get("review"):
        refs.append(data["review"])
    body = dict(body=report,digest=fingerprint,task=key,at=data["at"],preparation=prep["op"],
                observation=obs["op"],review=data.get("review"),path=data.get("path"))
    bindings = dict(prep["bindings"])
    files = {f.path:f.oid for f in tree.files if f.path in (prep["path"], data.get("path"))}
    bindings[key] = dict(path=prep["path"],spec=prep["spec"],digest=fingerprint,files=files,
                         report_path=data.get("path"))
    check = dict(state, task=key, task_version=prep["task_version"], batch=prep["batch"],
                 digest=fingerprint,report=op, path=prep["path"],bindings=bindings,
                 previous=previous, final="pending_user", preparation=prep["op"], observation=obs["op"])
    rows = [event(op,"task.report",body,refs=refs),
            event(op+"#check","task.check",check,refs=[op]+([previous] if previous else []))]
    if state["status"] == "DONE":
        rows.append(event(op+"#close","change",dict(status="done",scope="project",
                          closes=[prep["plan"]+"#"+key]),refs=[op+"#check"]))
    work.append(rows,expect=data["expect"])
    return check


def gate(work, data):
    require(fields(data, ("plan","task"), ("expect","policy")) and text(data["task"]), "INVALID_REQUEST")
    frame = work.frame(data.get("expect"))
    page = plan_status(frame,data["plan"])
    tree = Snapshot.scan(frame["commit"],work.repo)
    check = _last(frame,page["batch"],data["task"])
    try:
        prior = get(frame,check["preparation"],"task.prepare")["content"] if check else {}
        _basis(frame,tree,page,data["task"],policy=data.get("policy"),action="accept" if check else "implement",
               previous=prior.get("controls"))
        if check and check["status"] == "DONE":
            _fresh(frame,tree,page,check["bindings"])
    except LoreactorError as error:
        return dict(status="STALE" if check else "BLOCKED",reasons=[error.as_dict()],
                    task=data["task"],version=frame["version"])
    if not check:
        return dict(status="PENDING",task=data["task"],version=frame["version"])
    return dict(check,version=frame["version"])
