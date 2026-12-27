"""Read-only reverse reachability with scope intersections and explicit stops."""
from collections import defaultdict, deque

from .activity import targets
from .analysis import require
from .codec import text
from .effective import scopes
from .trace import catalog, diff

HISTORIC = {"historical", "replay", "compared_history", "supersedes"}
ENDED = {"retired", "withdrawn", "rejected", "superseded", "archived"}


def domains(value):
    area = scopes(value)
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


def impact(frame, before, after=None, *, scope="*", repo=None):
    nodes = catalog(frame)
    require(before in nodes and (after is None or after in nodes), "MISSING_REFERENCE")
    require(scopes(scope) and before != after, "INVALID_IMPACT")
    base = nodes[before]["content"]
    areas = intersect(domains(scope), domains(base.get("scope")))
    change = diff(frame, before, after, repo=repo) if after else None
    if after:
        areas = intersect(areas, domains(nodes[after]["content"].get("scope")))
    users = reverse(nodes)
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
            if ref == after or rel in HISTORIC or body.get("status") in ENDED or body.get("history"):
                stops.append(dict(reason, ref=ref, reason="historical"))
                continue
            relevant = intersect({area}, domains(body.get("scope")))
            if not relevant:
                stops.append(dict(reason, ref=ref, reason="disjoint"))
            for sub in sorted(relevant):
                pair = (ref, sub)
                item = dict(ref=ref, id=body.get("id"), kind=node["kind"], scope=sub,
                            path=path+[ref], reasons=[])
                group = redraw if rel == "display" else relocate if same else review
                group.setdefault(pair, item)["reasons"].append(reason)
                if group is not review:
                    stops.append(dict(reason, ref=ref, reason="display" if group is redraw else "equivalent"))
                elif pair not in seen:
                    item["state"] = "stale" if node["kind"] == "evidence" else "review"
                    if not scopes(body.get("scope")):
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
            for target in sorted(targets(data) & shared.keys()):
                for parent, area in sorted(shared[target]):
                    if parent in node["links"]:
                        # Co-location is only a fallback for an otherwise undeclared connection.
                        continue
                    for sub in sorted(intersect({area}, domains(data.get("scope")))):
                        if (ref, sub) in seen or (ref, "*") in seen:
                            continue
                        key = (ref, sub)
                        p = possible.setdefault(key, dict(ref=ref, scope=sub, id=data.get("id"),
                                                          unknown=not scopes(data.get("scope")),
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
