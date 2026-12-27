"""Resolve explicit replacements per target and scope, independent of edit time."""
from collections import defaultdict

from .analysis import names, require
from .codec import text
from .projection import attachments, requirements

_GENERAL = {"*", "project"}


def scopes(value):
    if text(value):
        return {value}
    return set(value) if names(value) else set()


def overlaps(left, right):
    a, b = scopes(left), scopes(right)
    return bool(a and b and (a & b or _GENERAL & (a | b)))


def _covers(value, area):
    """A project-wide record covers web, but a web record cannot cover the project."""
    domains = scopes(value)
    return area in domains or bool(domains & _GENERAL)


def _areas(scope, identifier, eligible, pending_scopes):
    areas = scopes(scope)
    if not areas & _GENERAL:
        return areas
    areas.update(pending_scopes)
    keep_project = False
    for row in eligible:
        domains = scopes(row["scope"])
        areas.update(domains)
        # A shared exception applies in each concrete area. A general requirement
        # or criterion also needs its own result for the remaining project scope.
        if domains & _GENERAL and ((row.get("target") or identifier) == identifier
                                  or row.get("criteria")):
            keep_project = True
    areas -= _GENERAL
    if keep_project or not areas:
        areas.add("project")
    return areas


def _evidence(frame, row, area):
    evidence = {k: [] for k in row.get("criteria", []) if text(k)}
    claims = []
    replaced = {r["content"].get("prior") for r in frame["operations"].values()
                if r["kind"] == "outcome" and r["content"].get("revision") == row["ref"]
                and _covers(r["content"].get("scope"), area) and r["content"].get("prior")}
    replaced_reports = {r["content"].get("previous") for r in frame["operations"].values()
                        if r["kind"] == "task.check" and r["content"].get("previous")}
    for uid, op in sorted(frame["operations"].items()):
        data = op["content"]
        if (data.get("revision") != row["ref"] or data.get("id") != row["id"]
                or not _covers(data.get("scope"), area)):
            continue
        if op["kind"] == "outcome":
            claims.append(uid)
        criterion = data.get("criterion")
        if data.get("outcome") in replaced:
            continue
        if text(data.get("report")) and data["report"]+"#check" in replaced_reports:
            continue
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
    pending_scopes = set()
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
            pending_scopes.update(scopes(row["scope"]))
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
    for area in sorted(_areas(scope, identifier, eligible, pending_scopes)):
        groups = defaultdict(dict)
        for row in eligible:
            if (_covers(row["scope"], area) and area not in row.get("except_scopes", [])):
                target = row.get("target") or identifier
                if not text(target):
                    gaps.append(dict(code="UNKNOWN_TARGET", ref=row["ref"], scope=area))
                    continue
                # Never accept a role supplied in a revision as a proof. A separate
                # grouping key also prevents a literal business target from colliding.
                proof = frame.get("technical", {}).get(row["ref"])
                technical = bool(proof and "error" not in proof)
                if technical:
                    row = dict(row, role="technical-conditions", plan_basis=proof)
                groups[target, technical][row["ref"]] = row
        active, retired = [], []
        for (target, technical), rows in sorted(groups.items()):
            winner, dispute = _resolve(rows)
            if dispute:
                errors = {k:frame["technical"][k]["error"] for k in rows
                          if "error" in frame.get("technical", {}).get(k,{})}
                if errors:
                    dispute["technical_errors"] = errors
                disputes.append(dict(dispute, area=area, target=target,
                                     candidates=[rows[k] for k in dispute["heads"]]))
            elif winner["status"] == "retired":
                retired.append(winner["ref"])
            elif technical and not any(v["ref"] == winner["plan_basis"]["business"] for v in active):
                # Ordinary targets sort before their technical conditions. A
                # later business winner cannot carry the prior plan implicitly.
                gaps.append(dict(code="STALE_TECHNICAL_BASIS", target=identifier, scope=area,
                                 ref=winner["ref"], expected=winner["plan_basis"]["business"]))
                inactive.append(dict(winner, area=area))
            else:
                active.append(_evidence(frame, winner, area))
            for r in rows.values():
                if r["status"] == "retired" or (winner and r != winner):
                    inactive.append(dict(r, area=area))
        chosen.extend(active)
        if not active:
            gaps.append(dict(code="NO_EFFECTIVE_VALUE", target=identifier, scope=area))
        elif retired:
            gaps.extend(dict(code="INCOMPLETE_SCOPE", target=identifier, scope=area, ref=ref)
                        for ref in retired)
    return dict(id=identifier, version=frame["version"], scope=scope, effective=chosen,
                pending=pending, inactive=inactive, disputes=disputes, gaps=frame["gaps"]+gaps)
