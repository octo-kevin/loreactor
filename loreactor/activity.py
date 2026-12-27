"""Partial closure and cross-requirement work around a scoped target."""
from collections import defaultdict

from .analysis import names
from .codec import text
from .effective import effective, overlaps, scopes


WORK = {"proposal", "analysis", "task", "boundary", "recheck", "outcome", "issue", "followup"}
_GENERAL = {"*", "project"}
CLOSED = {"confirmed", "adopted", "rejected", "withdrawn", "superseded", "retired",
          "done", "closed", "verified", "archived", "resolved", "accepted", "reused"}


def targets(body):
    keys = body.get("shared", [])
    result = set(keys) if names(keys) else set()
    if text(body.get("target")):
        result.add(body["target"])
    return result


def _closure(row, actions, area):
    by = []
    for uid, op in actions:
        data = op["content"]
        if not scopes(data.get("scope")) & {area, "*", "project"}:
            continue
        same = row["change_id"] == op["change_id"]
        if (op["kind"] == "change" and same and data["status"] == "archived"
                and row["kind"] == "proposal"):
            by.append(uid)
        elif ((row["op_id"] in op["refs"] and op["kind"] == "decision"
               and row["kind"] == "proposal" and same
               and data.get("target") == row["content"].get("target"))
              or (names(data.get("closes")) and row["op_id"] in data["closes"])):
            by.append(uid)
    return sorted(by)


def _related(work, identifier, rules):
    """Follow references within a single area, including project-wide work."""
    affected = rules | {identifier}
    for op in work.values():
        data = op["content"]
        if data.get("id") == identifier and scopes(data.get("scope")):
            affected.update(targets(data))
    reasons = {}
    dependents = defaultdict(list)
    for key, op in work.items():
        data = op["content"]
        if data.get("id") == identifier or (names(data.get("requirements")) and identifier in data["requirements"]):
            reasons[key] = "direct"
        elif targets(data) & affected:
            reasons[key] = "shared"
        else:
            for ref in op["refs"]:
                dependents[ref].append(key)
    pending = list(reasons)
    while pending:
        ref = pending.pop()
        if not scopes(work[ref]["content"].get("scope")):
            continue
        for key in dependents[ref]:
            if key not in reasons:
                reasons[key] = "linked"
                pending.append(key)
    return {key: (reason, sorted(affected & targets(work[key]["content"])))
            for key, reason in reasons.items()}


def _matches(work, actions, state):
    rules = defaultdict(set)
    general = set()
    for row in state["effective"]:
        rules[row["area"]].update(targets(row))
        if scopes(row["scope"]) & _GENERAL:
            general.update(targets(row))
    # A retired or disputed area must not inherit the project's fallback.
    for row in state["disputes"]:
        rules.setdefault(row["area"], set())
    for gap in state["gaps"]:
        if gap.get("code") == "NO_EFFECTIVE_VALUE":
            rules.setdefault(gap["scope"], set())

    common, local = {}, defaultdict(dict)
    for key, op in work.items():
        domains = scopes(op["content"].get("scope"))
        if not domains or domains & _GENERAL:
            common[key] = op
        else:
            for area in domains:
                local[area][key] = op
    areas = scopes(state["scope"])
    if areas & _GENERAL:
        areas = set(rules) | set(local) | {"project"}
        areas.update(area for _, op in actions
                     for area in scopes(op["content"].get("scope")) - _GENERAL)
    matches = defaultdict(dict)
    for area in sorted(areas):
        rows = _related(common | local.get(area, {}), state["id"], rules.get(area, general))
        for key, match in rows.items():
            matches[key][area] = match
    return matches


def activity(frame, identifier, scope="*"):
    state = effective(frame, identifier, scope)
    work = {}
    actions = []
    for key, op in sorted(frame["operations"].items()):
        data, kind = op["content"], op["kind"]
        if (op["kind"] == "clearance" and data.get("status") == "reviewed"
                and data.get("version") == data.get("reviewed_version") and text(data.get("proof"))
                and names(data.get("closes"))):
            actions.append((key, op))
            continue
        if kind == "outcome" and data.get("status") in ("passed","failed"):
            continue
        if data.get("status") in CLOSED:
            if kind in ("decision", "change") or names(data.get("closes")):
                actions.append((key, op))
            continue
        if kind not in WORK and not (kind == "revision" and data.get("status") == "proposed"):
            continue
        if scopes(data.get("scope")) and not overlaps(scope, data["scope"]):
            continue
        work[key] = op
    active, closed, uncertain = [], [], []
    for key, matches in sorted(_matches(work, actions, state).items()):
        op = work[key]
        data = op["content"]
        item = dict(op=key, change=op["change_id"], kind=op["kind"],
                    owner=data.get("id"), branch=op["branch"], head=op["head"], local=key in frame["local"],
                    baseline=op["baseline"], refs=op["refs"], before=data.get("before"), after=data.get("after"),
                    status=data.get("status"), boundary=data.get("boundary"), target=data.get("target"))
        domains = scopes(data.get("scope"))
        if not domains or not text(data.get("target")):
            reason, overlap = next(iter(matches.values()))
            uncertain.append(dict(item, scope=data.get("scope"), reason=reason, overlap=overlap,
                                  gap="UNKNOWN_LOCATION"))
            continue
        general = _closure(op, actions, "project") if "project" in matches else None
        for area, (reason, overlap) in matches.items():
            by = _closure(op, actions, area)
            # Keep one general entry plus any explicitly closed portions.
            if area != "project" and by == general:
                continue
            if area == "project" and "*" in domains:
                area = "*"
            (closed if by else active).append(dict(item, scope=area, reason=reason, overlap=overlap, by=by))
    return dict(version=frame["version"], id=identifier, scope=scope, active=active,
                closed=closed, uncertain=uncertain, gaps=state["gaps"],
                rules=sorted({r["ref"] for r in state["effective"]}),
                evidence_gaps=[dict(ref=r["ref"], scope=r["area"], missing=r["missing"])
                               for r in state["effective"] if r["missing"]])
