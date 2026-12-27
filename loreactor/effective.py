"""Resolve explicit replacements per target and scope, independent of edit time."""
from collections import defaultdict

from .analysis import names, require
from .codec import text
from .projection import attachments, requirements


def scopes(value):
    if text(value):
        return {value}
    return set(value) if names(value) else set()


def overlaps(left, right):
    a, b = scopes(left), scopes(right)
    return bool(a and b and (a & b or {"*", "project"} & (a | b)))


def _evidence(frame, row, area):
    evidence = {k: [] for k in row.get("criteria", []) if text(k)}
    claims = []
    for uid, op in sorted(frame["operations"].items()):
        data = op["content"]
        if (data.get("revision") != row["ref"] or data.get("id") != row["id"]
                or not overlaps(data.get("scope"), area)):
            continue
        if op["kind"] == "outcome":
            claims.append(uid)
        criterion = data.get("criterion")
        if (op["kind"] == "evidence" and data.get("status") == "verified"
                and text(criterion) and criterion in evidence and text(data.get("proof"))):
            evidence[criterion].append(dict(ref=uid, proof=data["proof"]))
    return dict(row, area=area, evidence=evidence, claims=claims,
                missing=[key for key, proofs in evidence.items() if not proofs])


def _ancestors(rows, starts):
    seen = set()
    stack = list(starts)
    while stack:
        op = stack.pop()
        if op in rows and op not in seen:
            seen.add(op)
            stack.extend(rows[op].get("supersedes", []))
    return seen


def _resolve(rows):
    edges = {ref for r in rows.values() for ref in r.get("supersedes", [])}
    heads = sorted(rows.keys() - edges)
    invalid = sorted(edges - rows.keys())
    if (invalid or _ancestors(rows, heads) != rows.keys()
            or any(op in _ancestors(rows, row.get("supersedes", [])) for op, row in rows.items())):
        return None, dict(reason="broken_lineage", heads=sorted(rows), unknown=invalid, last=None)
    if len(heads) == 1:
        return rows[heads[0]], None
    common = set.intersection(*(_ancestors(rows, [op]) for op in heads))
    earlier = {ref for op in common for ref in rows[op].get("supersedes", [])}
    latest = common - earlier
    last = rows[next(iter(latest))] if len(latest) == 1 else None
    return None, dict(reason="competing", heads=heads, last=last)


def effective(frame, identifier, scope="*"):
    require(text(identifier) and scopes(scope), "INVALID_TARGET")
    records = sorted((r for r in requirements(frame).values() if r["id"] == identifier),
                     key=lambda r: r["ref"])
    chosen, pending, inactive, disputes, gaps = [], [], [], [], []
    eligible = []
    for row in records:
        if row.get("scope") and not overlaps(row["scope"], scope):
            continue
        if not scopes(row.get("scope")) or not names(row.get("supersedes", [])):
            gaps.append(dict(code="UNKNOWN_SCOPE_OR_LINEAGE", target=identifier, ref=row["ref"]))
        elif row["history"] and (row.get("status") != "retired" or row["baseline"]):
            inactive.append(row)
        elif row.get("status") in ("confirmed", "retired") or row["baseline"]:
            eligible.append(row)
        else:
            pending.append(row)
    for link in attachments(frame):
        if link["id"] != identifier:
            continue
        # A source section is not a business scope.
        if link["history"]:
            inactive.append(link)
        elif link["status"] == "approved" and link.get("role") == "rule":
            eligible.append(dict(link, scope=link.get("applies", "project"), rules=[link["claim"]]))
        else:
            pending.append(link)
    areas = scopes(scope)
    if areas & {"*", "project"}:
        areas = {s for row in eligible for s in scopes(row["scope"]) if s not in {"*", "project"}}
        if not areas or any(scopes(r["scope"]) & {"*", "project"} for r in eligible
                            if r.get("target", identifier) == identifier):
            areas.add("project")
    for area in sorted(areas):
        groups = defaultdict(dict)
        for row in eligible:
            domains = scopes(row["scope"])
            if area in domains or domains & {"*", "project"}:
                target = row.get("target") or identifier
                if not text(target):
                    gaps.append(dict(code="UNKNOWN_TARGET", ref=row["ref"], scope=area))
                    continue
                groups[target][row["ref"]] = row
        for target, rows in sorted(groups.items()):
            winner, dispute = _resolve(rows)
            if dispute:
                disputes.append(dict(dispute, area=area, target=target,
                                     candidates=[rows[k] for k in dispute["heads"]]))
            elif winner["status"] != "retired":
                chosen.append(_evidence(frame, winner, area))
            for r in rows.values():
                if r["status"] == "retired" or (winner and r != winner):
                    inactive.append(dict(r, area=area))
    if not chosen:
        gaps.append(dict(code="NO_EFFECTIVE_VALUE", target=identifier, scope=scope))
    return dict(id=identifier, version=frame["version"], scope=scope, effective=chosen,
                pending=pending, inactive=inactive, disputes=disputes, gaps=frame["gaps"]+gaps)
