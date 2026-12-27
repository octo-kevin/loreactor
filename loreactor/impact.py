"""Read-only reverse reachability with scope intersections and explicit stops."""
from collections import defaultdict, deque

from .activity import CLOSED, _closure, targets
from .analysis import names, require
from .codec import digest, text
from .effective import scopes
from .trace import catalog, diff

HISTORIC = {"historical", "replay", "compared_history", "supersedes"}
ENDED = {"retired", "withdrawn", "rejected", "superseded", "archived"}


UNKNOWN = {"unknown", "?", "tbd", "待定", "待确认", "未知"}


def known_scopes(value):
    areas = scopes(value)
    return areas if all(s.strip().lower() not in UNKNOWN for s in areas) else set()


def domains(value):
    area = known_scopes(value)
    return {"*"} if not area or area & {"*", "project"} else area


def intersect(a, b):
    return a if "*" in b else b if "*" in a else a & b


def reverse(nodes):
    users = defaultdict(list)
    for ref, node in sorted(nodes.items()):
        for key, relation in node["links"].items():
            users[key].append((ref, relation))
    return users


def _same(nodes, before, after, areas):
    for ref, node in sorted(nodes.items()):
        data = node["content"]
        if (node["kind"] == "equivalence" and data.get("status") == "verified"
                and data.get("before") == before and data.get("after") == after
                and text(data.get("reason")) and scopes(data.get("scope"))
                and intersect(areas, domains(data["scope"])) == areas):
            return ref


def _bound_scopes(nodes, ref, path):
    """Recover an administrative record's scope only through matching, versioned task bindings.

    None means missing evidence. An empty set means the plan demonstrably serves other uses.
    """
    node = nodes[ref]
    kind, data = node["kind"], node["content"]
    if kind in ("task.observation", "task.report", "task.check"):
        preparation = nodes.get(data.get("preparation"), {})
        if preparation.get("kind") != "task.prepare" or preparation["content"].get("task") != data.get("task"):
            return None
        data, kind = preparation["content"], "task.prepare"
    if kind == "mandate.revoke":
        grant = nodes.get(data.get("mandate"), {})
        if grant.get("kind") != "mandate":
            return None
        data, kind = grant["content"], "mandate"
    if kind == "plan":
        plan = data
        keys = list(plan.get("tasks", {}))
    elif kind in ("plan.review", "task.prepare", "mandate", "mandate.review"):
        parent = nodes.get(data.get("plan"), {})
        plan = parent.get("content", {})
        if (parent.get("kind") != "plan" or not text(plan.get("plan_version"))
                or data.get("plan_version") != plan["plan_version"]):
            return None
        if kind == "plan.review":
            keys = data.get("approve", []) + data.get("rework", [])
        elif kind == "mandate":
            keys = list(data.get("tasks", {}))
        else:
            keys = [data.get("task")]
    else:
        return None
    if (not keys or not names(keys)
            or plan.get("plan_version") != digest({k:v for k,v in plan.items() if k != "plan_version"})):
        return None
    result = set()
    for key in keys:
        task = plan.get("tasks", {}).get(key, {})
        bound = data["tasks"][key] if kind == "mandate" else data
        if kind not in ("plan", "plan.review") and (
                not text(task.get("task_version")) or bound.get("task_version") != task["task_version"]):
            return None
        links = task.get("criteria")
        if not isinstance(links, list) or not links:
            return None
        for link in links:
            if not isinstance(link, dict) or not all(text(link.get(k)) for k in ("id","scope","revision","criterion")):
                return None
            if not known_scopes(link["scope"]):
                return None
            if link["revision"] in path:
                result.add(link["scope"])
    return result


def impact(frame, before, after=None, *, scope="*", repo=None):
    nodes = catalog(frame)
    require(before in nodes and (after is None or after in nodes), "MISSING_REFERENCE")
    require(scopes(scope) and before != after, "INVALID_IMPACT")
    change = diff(frame, before, after, repo=repo) if after else None
    return walk(frame, nodes, reverse(nodes), before, after, scope, change=change)


def walk(frame, nodes, users, before, after, scope, *, change=None, settled=()):
    """Use the same graph for a source diff, an active action or an immutable Git tree."""
    base = nodes[before]["content"]
    areas = intersect(domains(scope), domains(base.get("scope")))
    if after:
        areas = intersect(areas, domains(nodes[after]["content"].get("scope")))
    closures = [(key, row) for key, row in frame["operations"].items()
                if row["kind"] in ("decision", "change") and row["content"].get("status") in CLOSED]
    # After a verified move, the previous version still owns its original dependants.
    relocated = defaultdict(list)
    for ref, node in sorted(nodes.items()):
        item = node["content"]
        if (node["kind"] == "equivalence" and item.get("status") == "verified"
                and text(item.get("reason")) and text(item.get("before")) and text(item.get("after"))
                and item["before"] in nodes and scopes(item.get("scope"))):
            relocated[item["after"]].append((item["before"], domains(item["scope"])))
    same = _same(nodes, before, after, areas) if after and areas else None
    review, redraw, relocate, possible, stops = {}, {}, {}, {}, []
    queue = deque((before, s, [before]) for s in sorted(areas))
    seen = {(before, s) for s in areas}
    shared = defaultdict(set)
    findings = list(frame["gaps"])
    if change:
        findings.extend(change["breaks"])
    while queue:
        key, area, path = queue.popleft()
        data = nodes[key]["content"]
        for previous, covered in relocated[key]:
            for sub in sorted(intersect({area}, covered)):
                if (previous, sub) not in seen and previous != after:
                    seen.add((previous, sub))
                    queue.append((previous, sub, path+[previous]))
        for target in targets(data):
            shared[target].add((key, area))
        for ref, rel in users[key]:
            node = nodes[ref]
            body = node["content"]
            reason = dict(via=key, relation=rel, scope=area)
            # The replacement plan points back to its predecessor for history, not execution.
            prior = node["kind"] == "plan" and body.get("prior") == key and rel == "refs"
            if prior or ref == after or rel in HISTORIC or body.get("status") in ENDED or body.get("history"):
                stops.append(dict(reason, ref=ref, reason="historical"))
                continue
            known = known_scopes(body.get("scope")) or _bound_scopes(nodes, ref, path)
            coverage = {"*"} if known is None or known & {"project", "*"} else known
            relevant = intersect({area}, coverage)
            if not relevant:
                stops.append(dict(reason, ref=ref, reason="disjoint"))
            for sub in sorted(relevant):
                pair = (ref, sub)
                if (before, after, ref, sub) in settled:
                    # A reviewed consumer remains current on its own terms. Its next
                    # delivery does not use the old input again unless it pins it directly.
                    stops.append(dict(reason, ref=ref, reason="reviewed"))
                    continue
                item = dict(ref=ref, id=body.get("id"), kind=node["kind"], scope=sub,
                            path=path+[ref], reasons=[])
                group = redraw if rel == "display" else relocate if same else review
                group.setdefault(pair, item)["reasons"].append(reason)
                if group is not review:
                    stops.append(dict(reason, ref=ref, reason="display" if group is redraw else "equivalent"))
                elif pair not in seen:
                    item["state"] = "stale" if node["kind"] == "evidence" else "review"
                    if known is None:
                        findings.append(dict(code="UNKNOWN_SCOPE", ref=ref, scope=sub))
                    seen.add(pair)
                    queue.append((ref, sub, item["path"]))
                else:
                    stops.append(dict(reason, ref=ref, reason="visited"))
    # Coincident targets are clues, never implicit graph edges.
    if not same:
        for ref, node in sorted(nodes.items()):
            data = node["content"]
            if (ref in (before, after) or data.get("history") or data.get("status") in ENDED
                    or node["kind"] in ("decision", "equivalence", "change", "recheck", "followup", "clearance")):
                continue
            # New tasks bound exclusively to the successor aren't implicit users of the old task.
            if (after and node["kind"] == "task" and data.get("uses")
                    and data.get("depends") == [after]
                    and all(use.get("revision") == after for use in data["uses"])):
                continue
            for target in sorted(targets(data) & shared.keys()):
                for parent, area in sorted(shared[target]):
                    if parent in node["links"]:
                        # Co-location is only a fallback for an otherwise undeclared connection.
                        continue
                    for sub in sorted(intersect({area}, domains(data.get("scope")))):
                        if node["kind"] == "proposal" and _closure(frame["operations"][ref], closures, sub):
                            continue
                        if (ref, sub) in seen or (ref, "*") in seen:
                            continue
                        key = (ref, sub)
                        p = possible.setdefault(key, dict(ref=ref, scope=sub, id=data.get("id"),
                                                          unknown=not known_scopes(data.get("scope")),
                                                          overlap=[], via=[]))
                        if target not in p["overlap"]:
                            p["overlap"].append(target)
                        if parent not in p["via"]:
                            p["via"].append(parent)
    for pair in list(review):
        if pair[0] == before:
            del review[pair]
        redraw.pop(pair, None)
    return dict(version=frame["version"], before=before, after=after, scope=scope,
                review=list(review.values()), relocate=list(relocate.values()), redraw=list(redraw.values()),
                possible=[possible[key] for key in sorted(possible)], gaps=findings, visited=len(seen), stops=stops,
                equivalent=same, certain=not (possible or findings or after and not same),
                inspected=len(nodes), fields=sorted(change["fields"]) if change else [])
