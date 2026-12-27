"""Partial closure and cross-requirement work around a scoped target."""
from .analysis import names
from .codec import text
from .effective import effective, overlaps, scopes


WORK = {"proposal", "analysis", "task", "boundary", "recheck", "outcome", "issue"}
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


def activity(frame, identifier, scope="*"):
    state = effective(frame, identifier, scope)
    work = {}
    actions = []
    affected = {identifier}
    for row in state["effective"]:
        affected.update(targets(row))
    for key, op in sorted(frame["operations"].items()):
        data, kind = op["content"], op["kind"]
        if data.get("status") in CLOSED:
            if kind in ("decision", "change") or names(data.get("closes")):
                actions.append((key, op))
            continue
        if kind not in WORK and not (kind == "revision" and data.get("status") == "proposed"):
            continue
        if scopes(data.get("scope")) and not overlaps(scope, data["scope"]):
            continue
        work[key] = op
        if data.get("id") == identifier:
            affected.update(targets(data))
    reasons = {}
    for key, op in work.items():
        data = op["content"]
        if data.get("id") == identifier or (names(data.get("requirements")) and identifier in data["requirements"]):
            reasons[key] = "direct"
        elif targets(data) & affected:
            reasons[key] = "shared"
    # Only follow links to participating work, not the other owner's entire history.
    while True:
        linked = {key for key, op in work.items() if key not in reasons and reasons.keys() & set(op["refs"])}
        if not linked:
            break
        reasons.update(dict.fromkeys(linked, "linked"))
    active, closed, uncertain = [], [], []
    for key, reason in sorted(reasons.items()):
        op = work[key]
        data = op["content"]
        item = dict(op=key, change=op["change_id"], kind=op["kind"], reason=reason,
                    owner=data.get("id"), branch=op["branch"], head=op["head"], local=key in frame["local"],
                    baseline=op["baseline"], refs=op["refs"], before=data.get("before"), after=data.get("after"),
                    status=data.get("status"), boundary=data.get("boundary"), target=data.get("target"),
                    overlap=sorted(affected & targets(data)))
        areas = scopes(data.get("scope"))
        if not areas or not text(data.get("target")):
            uncertain.append(dict(item, scope=data.get("scope"), gap="UNKNOWN_LOCATION"))
            continue
        if areas & {"*", "project"}:
            if scopes(scope) & {"*", "project"}:
                areas.update(s for _, a in actions for s in scopes(a["content"].get("scope"))
                             if s not in {"*", "project"} and _closure(op, actions, s))
            else:
                areas = scopes(scope)
        for area in sorted(areas):
            if overlaps(scope, area):
                by = _closure(op, actions, area)
                (closed if by else active).append(dict(item, scope=area, by=by))
    return dict(version=frame["version"], id=identifier, scope=scope, active=active,
                closed=closed, uncertain=uncertain, gaps=state["gaps"],
                rules=sorted({r["ref"] for r in state["effective"]}),
                evidence_gaps=[dict(ref=r["ref"], scope=r["area"], missing=r["missing"])
                               for r in state["effective"] if r["missing"]])
