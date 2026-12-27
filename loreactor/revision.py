"""Review exactly the displayed options, without rewriting a previous decision."""
from graphlib import CycleError, TopologicalSorter

from .analysis import names, require
from .codec import fields, text
from .effective import effective, overlaps, scopes
from .projection import requirements
from .materials import instant
from .proposal import change, current, value
from .workspace import event, get

ACTIONS = {"confirm": "confirmed", "correct": "confirmed", "retire": "retired",
           "reject": "rejected", "withdraw": "withdrawn"}


def _review(data, page):
    require(page["proposal_version"] == data["proposal_version"], "VERSION_MISMATCH")
    require(not page["replaced_by"], "PROPOSAL_REPLACED", replacements=page["replaced_by"])
    options = {item["key"]: item for item in page["items"]}
    chosen = {}
    for vote in data["choices"]:
        require(fields(vote, ("key", "version", "action", "exceptions"))
                and text(vote["key"]) and vote["key"] in options and vote["key"] not in chosen
                and text(vote["action"]) and vote["action"] in ACTIONS
                and names(vote["exceptions"]), "INVALID_CHOICE")
        key = vote["key"]
        item = options[key]
        require(item["version"] == vote["version"], "VERSION_MISMATCH", key=key)
        require(not item["decided_by"], "ALREADY_DECIDED", key=key, by=item["decided_by"])
        require(item["scope"].strip().lower() not in ("?", "unknown", "待定", "待确认", "未知", "tbd"), "UNKNOWN_SCOPE")
        chosen[key] = (item, vote)
    for group, members in page["groups"].items():
        actions = [chosen[k][1]["action"] for k in members if k in chosen]
        if actions:
            require(len(actions) == len(members)
                    and len({a in ("reject", "withdraw") for a in actions}) == 1,
                    "PARTIAL_GROUP", group=group, members=members, remedy="review whole group")
    return chosen


def _graph(frame, area, rows, retiring):
    graph = {i["id"]: set(i["after"].get("parents", [])) for i in rows}
    require(len(graph) == len(rows), "AMBIGUOUS_STRUCTURE")
    pending = [p for parents in graph.values() for p in parents]
    while pending:
        parent = pending.pop()
        require(parent not in retiring, "RETIRED_PARENT", parent=parent)
        if parent not in graph:
            facts = effective(frame, parent, area)
            require(facts["effective"] and not facts["disputes"], "UNKNOWN_PARENT", parent=parent)
            graph[parent] = {p for r in facts["effective"] for p in r.get("parents", [])}
            pending.extend(graph[parent])
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as exc:
        require(False, "CONTAINMENT_CYCLE", path=exc.args[1])


def _structure(frame, page, chosen, approved):
    rows = {k: i for k, (i, v) in chosen.items() if v["action"] not in ("reject", "withdraw")}
    if not rows:
        return
    shape = page.get("structure")
    if not shape:
        require(not any(i["before"].get("parents", []) != i["after"].get("parents", [])
                        for i in rows.values()), "STRUCTURE_REQUIRED")
        return
    require(approved is True, "STRUCTURE_REVIEW_REQUIRED")
    require(fields(shape, ("kind", "trigger", "clarification", "origins", "destinations", "routes"))
            and shape["kind"] in ("split", "merge")
            and shape["trigger"] in ("requested", "ambiguous")
            and names(shape["origins"]) and names(shape["destinations"])
            and shape["origins"] and shape["destinations"]
            and isinstance(shape["routes"], dict), "INVALID_STRUCTURE")
    origins, dest = set(shape["origins"]), set(shape["destinations"])
    require(origins | dest == rows.keys() and not origins & dest
            and len({i["scope"] for i in rows.values()}) == 1
            and all(rows[k]["base"] for k in origins)
            and shape["routes"].keys() == origins, "INCOMPLETE_STRUCTURE")
    clarification = get(frame, shape["clarification"], "clarification")
    reason = clarification["content"]
    original = get(frame, reason["proposal"]+"#"+reason["key"], "proposal")["content"]
    require(clarification["change_id"] == page["change"] and reason["source"] in page["sources"]
            and any(all(rows[k][f] == original[f] for f in ("id", "scope", "target"))
                    for k in origins), "CLARIFICATION_REQUIRED")
    split = shape["kind"] == "split"
    retired = {k for k in rows if chosen[k][1]["action"] == "retire"}
    require(retired == (set() if split else origins), "INCOMPLETE_STRUCTURE")
    for key in origins:
        old = rows[key]["before"]
        routes = shape["routes"][key]
        require(isinstance(routes, dict) and routes.keys() == set(old.get("criteria", [])),
                "UNROUTED_CONDITION", key=key)
        for condition, targets in routes.items():
            require(names(targets) and targets and set(targets) <= dest
                    and all(condition in rows[k]["after"].get("criteria", []) for k in targets),
                    "UNROUTED_CONDITION", key=key, condition=condition)
        keep = [key] if split else dest
        for field in ("parents", "constraints", "forbidden", "exceptions"):
            require(all(set(old.get(field, [])) <= set(rows[k]["after"].get(field, []))
                        for k in keep), "LOST_CONSTRAINT", field=field, key=key)
    if split:
        parents = {rows[k]["id"] for k in origins}
        require(all(parents <= set(rows[k]["after"].get("parents", [])) for k in dest),
                "LOST_PARENT")
    _graph(frame, next(iter(rows.values()))["scope"],
           [i for k, i in rows.items() if k not in retired], {rows[k]["id"] for k in retired})


def _retirement(frame, rows):
    retiring = [r["content"] for r in rows if r["kind"] == "revision"
                and r["content"]["status"] == "retired"]
    if not retiring:
        return
    projected = dict(frame, operations=frame["operations"] | {r["op_id"]: r for r in rows})
    for prior in retiring:
        parent, area = prior["id"], prior["scope"]
        children = {r["id"] for r in requirements(projected).values()
                    if parent in r.get("parents", []) and overlaps(r["scope"], area)}
        for child in children:
            for rule in effective(projected, child, area)["effective"]:
                if parent in rule.get("parents", []):
                    require(effective(projected, parent, rule["area"])["effective"],
                            "LIVE_CHILD", parent=parent, child=child)


def decide(work, data):
    keys = ("op", "expect", "kind", "proposal", "proposal_version", "actor", "reply", "at")
    require(fields(data, (*keys, "choices"), ("approve_structure",))
            and all(text(data[k]) for k in keys) and data["kind"] in ("interpretation", "requirement")
            and isinstance(data["choices"], list) and data["choices"], "INVALID_DECISION")
    instant(data["at"])
    frame = work.frame(data["expect"])
    page = change(work, dict(op=data["proposal"], expect=frame["version"]))
    choices = _review(data, page)
    parse = data["kind"] == "interpretation"
    if not parse:
        _structure(frame, page, choices, data.get("approve_structure"))
    rows, revisions, decisions = [], {}, {}
    locations = set()
    for key, (item, vote) in choices.items():
        rid, scope, target = item["id"], item["scope"], item["target"]
        location = (rid, scope, target)
        require(not any(rid == other and target == t and overlaps(scope, area)
                        for other, area, t in locations), "MULTIPLE_VALUES", key=key)
        locations.add(location)
        live = current(frame, *location)
        base = item["base"]
        require((live["ref"] if live else None) == base, "BASE_CHANGED", key=key,
                before=item["before"], now=value(live) if live else {}, remedy="propose new version")
        action = vote["action"]
        status = "parsed" if parse else ACTIONS[action]
        decision = data["op"]+"#decision#"+key
        decisions[key] = decision
        body = dict({k: data[k] for k in keys}, **vote, id=rid, scope=scope, target=target,
                    status=status, base=base, structure=page.get("structure"),
                    approve_structure=data.get("approve_structure", False))
        rows.append(event(decision, "interpretation.review" if parse else "decision", body,
                          refs=[item["op"], page["op"]], change=page["change"]))
        if status in ("confirmed", "retired"):
            require(base or action == "confirm", "NO_PREVIOUS_VALUE", key=key)
            if live:
                require(scope not in ("project", "*") or scopes(live["scope"]) & {"project", "*"},
                        "SPLIT_SCOPES", target=target)
                require(live.get("status") != "retired" or action == "correct", "REOPEN_BY_CORRECTION")
            revision = data["op"]+"#"+key
            revisions[key] = revision
            content = dict(item["after"], id=rid, scope=scope, target=target, status=status,
                           decision=decision, supersedes=[base] if base else [])
            rows.append(event(revision, "revision", content, refs=[decision],
                              baseline=base or page["baseline"], change=page["change"]))
    _retirement(frame, rows)
    result = work.append(rows, expect=frame["version"])
    return dict(result, decisions=decisions, revisions=revisions)
