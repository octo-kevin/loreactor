"""Plan task boundaries without changing requirements or granting review authority."""
from graphlib import CycleError, TopologicalSorter
import re

from .analysis import names, require
from .codec import digest, fields, text
from .context import context
from .materials import instant
from .workspace import event, get


def _index(rows, fields_, label):
    result = {}
    require(isinstance(rows, list) and rows, label)
    for row in rows:
        require(fields(row, fields_) and text(row["id"]) and re.fullmatch(r"[\w][\w.-]*", row["id"])
                and row["id"] not in result and text(row["goal"])
                and names(row["outputs"]) and row["outputs"], label)
        result[row["id"]] = row
    return result


def _order(tasks, stages, external):
    graph = {}
    for key, task in tasks.items():
        inputs = task["inputs"]
        require(text(task["stage"]) and task["stage"] in stages and isinstance(inputs, dict)
                and names(task["allow"]) and task["allow"] and names(task["keep"]) and task["keep"]
                and type(task["human"]) is bool, "INVALID_TASK", task=key)
        graph[key] = []
        for source, needed in inputs.items():
            require(source in tasks or source in external, "UNKNOWN_TASK", task=key, source=source)
            upstream = tasks.get(source, external.get(source))
            require(names(needed) and needed and set(needed) <= set(upstream["outputs"]),
                    "MISSING_OUTPUT", task=key, source=source, available=upstream["outputs"])
            if source in tasks:
                graph[key].append(source)
    try:
        order = list(TopologicalSorter(graph).static_order())
    except CycleError as error:
        require(False, "PLAN_CYCLE", cycle=error.args[1])
    for stage, meta in stages.items():
        group = {t for t in tasks if tasks[t]["stage"] == stage}
        internal = [(p, t) for t in group for p in graph[t] if p in group]
        roots = group - {t for p,t in internal}
        leaves = group - {p for p,t in internal}
        require(group and names(meta["excludes"]) and names(meta["entry"]) and names(meta["exit"])
                and set(meta["entry"]) == roots and set(meta["exit"]) == leaves
                and set(meta["outputs"]) <= {v for k in leaves for v in tasks[k]["outputs"]},
                "INVALID_STAGE", stage=stage, entry=sorted(roots), exit=sorted(leaves))
    for key, task in tasks.items():
        for source, items in task["inputs"].items():
            if source not in tasks:
                require(key in stages[task["stage"]]["entry"], "INVALID_HANDOFF", source=source)
                continue
            parent = tasks[source]["stage"]
            if parent != task["stage"]:
                require(source in stages[parent]["exit"] and key in stages[task["stage"]]["entry"]
                        and set(items) <= set(stages[parent]["outputs"]),
                        "INVALID_HANDOFF", task=key, source=source)
    return order


def _requirements(frame, task, cache, coverage=None):
    gaps = []
    require(isinstance(task["criteria"], list) and task["criteria"], "INVALID_COVERAGE")
    for link in task["criteria"]:
        require(fields(link, ("id", "scope", "revision", "criterion"))
                and all(map(text, link.values())), "INVALID_COVERAGE")
        rid, scope = link["id"], link["scope"]
        if (rid, scope) not in cache:
            cache[rid, scope] = context(frame, rid, scope=scope, purpose="plan")
        view = cache[rid, scope]
        fact = next((v for v in view["facts"] if v["ref"] == link["revision"]), None)
        if fact is None:
            gaps.append(dict(code="STALE_REQUIREMENT", **link))
            continue
        if coverage is not None:
            criteria = fact.get("criteria", [])
            require(not criteria or link["criterion"] in criteria, "UNKNOWN_CRITERION", detail=link)
            pending = coverage.setdefault((rid, scope, link["revision"]), set(criteria))
            pending.discard(link["criterion"])
        if not view["allowed"]["implement"]:
            gaps.extend(view["reasons"])
    return gaps


def plan_status(frame, op):
    page = get(frame, op, "plan")["content"]
    reviews = dict(page["carried"])
    replacements = []
    for ref, row in sorted(frame["operations"].items()):
        body = row["content"]
        if row["kind"] == "plan" and body.get("prior") == op:
            replacements.append(ref)
        if row["kind"] == "plan.review" and body["plan"] == op:
            for key in body["approve"] + body["rework"]:
                reviews[key] = dict(op=ref, status="approved" if key in body["approve"] else "rework")
    tasks, cache = {}, {}
    for key in page["order"]:
        task = page["tasks"][key]
        review = reviews.get(key, {})
        gaps = _requirements(frame, task, cache)
        blocked = [p for p in task["inputs"] if p in tasks and not tasks[p]["ready"]]
        tasks[key] = dict(task, review=review.get("op"), status=review.get("status", "draft"),
                          blocked_by=blocked, gaps=gaps, ready=review.get("status") == "approved"
                          and not (gaps or replacements or blocked))
    return dict(page, tasks=tasks, version=frame["version"], replaced_by=replacements)


def plan_query(work, data):
    require(fields(data, ("op",), ("expect",)), "INVALID_REQUEST")
    return plan_status(work.frame(data.get("expect")), data["op"])


def plan(work, data):
    require(fields(data, ("expect","op","batch","tasks","milestones"), ("prior","external"))
            and all(text(data[k]) for k in ("op","batch","expect")), "INVALID_PLAN")
    frame = work.frame(data["expect"])
    op = data["op"]
    stages = _index(data["milestones"], ("id","goal","excludes","outputs","entry","exit"), "INVALID_STAGE")
    tasks = _index(data["tasks"], ("id","goal","stage","allow","keep","criteria","inputs",
                                   "outputs","human"), "INVALID_TASK")
    external = data.get("external", {})
    require(isinstance(external, dict) and not external.keys() & tasks.keys()
            and all(text(k) and fields(v, ("outputs","report")) and text(v["report"])
                    and names(v["outputs"]) and v["outputs"] for k,v in external.items()), "INVALID_HANDOFF")
    order = _order(tasks, stages, external)
    existing = [key for key,row in frame["operations"].items() if row["kind"] == "plan"
                and row["content"].get("batch") == data["batch"]]
    prior = data.get("prior")
    require((not existing and prior is None) or prior in existing, "PRIOR_REQUIRED", batch=data["batch"])
    old = plan_status(frame, prior) if prior else {}
    require(not old.get("replaced_by"), "PLAN_REPLACED")
    carried, refs, coverage, cache = {}, [], {}, {}
    if prior:
        refs.append(prior)
    for key in order:
        task = tasks[key]
        gaps = _requirements(frame, task, cache, coverage)
        require(not any(r["code"] == "STALE_REQUIREMENT" for r in gaps), "STALE_REQUIREMENT", task=key)
        deps = {s: tasks[s]["task_version"] if s in tasks else external[s] for s in task["inputs"]}
        version = digest([data["batch"], task, deps, stages[task["stage"]]])
        tasks[key] = dict(task, task_version=version)
        for link in task["criteria"]:
            if link["revision"] in frame["operations"]:
                refs.append(link["revision"])
        previous = old.get("tasks", {}).get(key)
        if previous and previous["task_version"] == version and previous["review"]:
            carried[key] = dict(op=previous["review"], status=previous["status"])
            refs.append(previous["review"])
    uncovered = [dict(id=rid, scope=area, revision=rev, criterion=c)
                 for (rid,area,rev),pending in sorted(coverage.items()) for c in sorted(pending)]
    body = dict(op=op, batch=data["batch"], prior=prior, order=order, tasks=tasks, milestones=stages,
                external=external, carried=carried, uncovered=uncovered)
    body["plan_version"] = digest(body)
    rows = [event(op, "plan", body, refs=refs)]
    if prior:
        closes = [prior+"#"+key for key in old["tasks"]]
        rows.append(event(op+"#replace", "change", dict(scope="project", status="superseded",
                          closes=closes), refs=[prior, op]))
    for key, task in tasks.items():
        uses = task["criteria"]
        owner = uses[0]["id"]
        data_task = dict(id=owner, requirements=sorted({c["id"] for c in uses}),
                         scope=sorted({c["scope"] for c in uses}), target=key, uses=uses, plan=op,
                         boundary=dict(allow=task["allow"], keep=task["keep"]), status="planned",
                         task_version=task["task_version"], depends=sorted({c["revision"] for c in uses}))
        rows.append(event(op+"#"+key, "task", data_task, refs=[op], change=data["batch"]))
    work.append(rows, expect=data["expect"])
    return plan_status(work.frame(), op)


def review_plan(work, data):
    keys = ("op","expect","plan","plan_version","actor","reply","at")
    require(fields(data, (*keys,"approve","rework")) and all(text(data[k]) for k in keys)
            and names(data["approve"]) and names(data["rework"])
            and not set(data["approve"]) & set(data["rework"]), "INVALID_PLAN_REVIEW")
    instant(data["at"])
    page = plan_status(work.frame(data["expect"]), data["plan"])
    require(not page["replaced_by"], "PLAN_REPLACED")
    require(page["plan_version"] == data["plan_version"], "VERSION_MISMATCH")
    keys = data["approve"] + data["rework"]
    require(keys and set(keys) <= page["tasks"].keys(), "UNKNOWN_TASK")
    for key in keys:
        task = page["tasks"][key]
        require(task["status"] != "rework", "NEEDS_REVISION", task=key)
        require(not task["review"], "ALREADY_REVIEWED", task=key)
        if key in data["approve"]:
            require(not task["gaps"], "RECHECK_REQUIRED", task=key, gaps=task["gaps"])
    refs = [page["op"], *(page["op"]+"#"+k for k in keys)]
    work.append([event(data["op"], "plan.review", data, refs=refs)], expect=data["expect"])
    return plan_status(work.frame(), data["plan"])
