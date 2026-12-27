"""Versioned receipt checks shared by import and task consumption. Never execute evidence."""
from .analysis import require
from .codec import digest
from .issue_state import blockers
from .planning import plan_status
from .workspace import get


def _head(frame, kind, **filters):
    rows = {key: row["content"] for key, row in frame["operations"].items() if row["kind"] == kind
            and all(row["content"].get(k) == v for k,v in filters.items())}
    tips = rows.keys() - {r.get("previous") for r in rows.values()}
    require(len(tips) == int(bool(rows)), "COMPETING_RECORDS", records=sorted(tips))
    return next(iter(tips), None)


def _last(frame, batch, key):
    op = _head(frame, "task.check", batch=batch, task=key)
    return get(frame, op, "task.check")["content"] if op else None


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


def attempts(frame, prep):
    """Only an explicit new observation supersedes earlier attempts of this task version."""
    rows = frame["operations"]
    same = {key for key,row in rows.items()
            if row["kind"] == "task.prepare"
            and all(row["content"][k] == prep[k] for k in ("batch","task","task_version"))}
    observations = {key:row["content"] for key,row in rows.items()
                    if row["kind"] == "task.observation" and row["content"]["preparation"] in same}
    consumed = {r.get("previous") for r in observations.values()}
    consumed.update(key for r in observations.values() for key in r.get("prior_attempts", []))
    return observations.keys() - consumed


def current_observation(frame, check):
    prep = get(frame, check["preparation"], "task.prepare")["content"]
    return attempts(frame, prep) == {check["observation"]}


def check_import(frame, files, key, body):
    """A locally recorded receipt cannot become an untracked import by changing JSON layout."""
    candidates = {}
    for op,row in frame["operations"].items():
        if row["kind"] != "task.report" or row["content"]["task"] != key:
            continue
        report = row["content"]
        if all(report["body"].get(k) == body.get(k) for k in ("spec","revision")):
            candidates[op] = report
    if not candidates:
        return  # An external report is already bound by the caller's independent pin.
    identity = digest(body)
    for op,report in candidates.items():
        if digest(report["body"]) != identity:
            continue
        prep = get(frame, report["preparation"], "task.prepare")["content"]
        current = _last(frame, prep["batch"], key)
        if not current or current["report"] != op:
            continue
        task = plan_status(frame, prep["plan"])["tasks"][key]
        require(current["status"] == "DONE" and task["ready"]
                and current["task_version"] == task["task_version"]
                and current["digest"] == report["digest"] and current_observation(frame, current)
                and not blockers(frame, prep["batch"], key), "STALE_REPORT", task=key, report=op)
        _verify_materials(frame, files, {key:current["bindings"][key]})
        return
    require(False, "STALE_REPORT", task=key)
