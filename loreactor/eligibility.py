"""A pure decision function. Callers supply the required checks and their observations."""
from pathlib import Path
import sys

from .analysis import names, require
from .codec import fields, loads, text
from .effective import effective, overlaps, scopes
from .errors import LoreactorError
from .impact_review import closed
from .impact_state import pending_impacts
from .issue_state import heads
from .merge_state import pending
from .review import settled
from .trace import catalog

CONTROLLED = ("implement", "accept", "publish")


def read_checks(path):
    if path is None:
        return None
    try:
        data = loads(sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes())
    except OSError as error:
        raise LoreactorError("CHECKS_UNREADABLE", path=path) from error
    require(isinstance(data, dict), "INVALID_CHECKS")
    return data


def _covers(value, scope):
    areas = scopes(value)
    return bool(scopes(scope) and (areas & {"*", "project"} or areas >= scopes(scope)))


def _reviewed(block):
    return (block.get("status") == "reviewed" and text(block.get("proof"))
            and text(block.get("decision")) and text(block.get("version"))
            and block["version"] == block.get("reviewed_version")
            and _covers(block.get("reviewed_scope", block.get("scope")), block.get("scope")))


def _unresolved(nodes, facts):
    """Follow semantic links only. History remains independently inspectable."""
    pending = [[fact["ref"]] for fact in facts]
    seen = set()
    while pending:
        path = pending.pop()
        ref = path[-1]
        if ref in seen:
            continue
        seen.add(ref)
        if ref not in nodes:
            yield path
            continue
        node = nodes[ref]
        if not names(node["content"].get("depends", [])):
            yield path
        for target, role in node["links"].items():
            if role in ("depends", "refs"):
                pending.append(path + [target])


def eligibility(frame, identifier, scope="*", *, policy=None, impacts=(), state=None):
    """Scope restrictions to the affected work. Read and repair stay accessible."""
    state = effective(frame, identifier, scope) if state is None else state
    require(state["version"] == frame["version"] and state["id"] == identifier
            and state["scope"] == scope, "SNAPSHOT_CHANGED")
    policy = {"required": {}, "results": []} if policy is None else policy
    require(fields(policy, ("required", "results"), ("blocks",))
            and isinstance(policy["required"], dict)
            and all(text(k) and text(v) and k != "snapshot" for k, v in policy["required"].items())
            and all(isinstance(items, list) and all(isinstance(r, dict) for r in items)
                    for items in (policy["results"], policy.get("blocks", []))), "INVALID_CHECKS")
    required = dict(snapshot=frame["rule"], **policy["required"])
    reasons, used = [], []
    allowed = dict.fromkeys(("read", "supplement", "review", *CONTROLLED), True)

    def stop(code, remedy, actions=None, **extra):
        if not names(actions) or not actions or not set(actions) <= set(CONTROLLED):
            actions = list(CONTROLLED)
        reasons.append(dict(code=code, actions=actions, remedy=remedy, **extra))
        allowed.update(dict.fromkeys(actions, False))

    for name, rule in policy["required"].items():
        options = [r for r in policy["results"] if r.get("name") == name]
        matches = [r for r in options if r.get("version") == frame["version"]
                   and r.get("rule") == rule and r.get("repository") == frame["repository"]
                   and r.get("id", identifier) in (identifier, "*")
                   and (not scopes(r.get("scope")) or overlaps(r["scope"], scope))]
        complete = any(_covers(r.get("scope"), scope) for r in matches)
        if not complete or any(not scopes(r.get("scope")) or r.get("status") != "passed" for r in matches):
            stop("CHECK_NOT_PASSED", "obtain matching check and query again", check=name,
                 expected=rule, observed=[r.get("status") for r in matches],
                 mismatch=bool(options and not complete), areas=[r.get("scope") for r in matches])
        else:
            used.append(name)
    for gap in state["gaps"]:
        if gap.get("target") not in (identifier, None, "*"):
            continue
        if scopes(gap.get("scope")) and not overlaps(gap["scope"], scope):
            continue
        stop(gap.get("code", "UNRESOLVED_GAP"), "restore source or confirm missing basis", detail=gap)
    nodes = catalog(frame)
    for path in _unresolved(nodes, state["effective"]):
        stop("MISSING_DEPENDENCY", "restore or recheck the referenced dependency", path=path)
    for dispute in state["disputes"]:
        stop("DISPUTE", "resolve the competing revisions and verify",
             path=dispute["heads"], area=dispute["area"])
    for issue in heads(frame):
        if issue["blocking"] and issue["id"] in (identifier, "*") and overlaps(issue["scope"], scope):
            stop("ISSUE_PENDING", "verify affected tasks", ["accept","publish"],
                 ref=issue["op"], tasks=issue["affected"])
    for hold in pending(frame["operations"]):
        if hold.get("id") not in (identifier, "*") and not hold.get("unknown"):
            continue
        if not overlaps(hold["scope"],scope) or scopes(scope) <= set(hold.get("except_scopes",[])):
            continue
        stop("MERGE_REVIEW_REQUIRED", "inspect resolution status and supply missing evidence",
             ref=hold["ref"], area=hold["scope"], path=hold["path"], missing=hold["missing"],
             version=hold["version"], status=hold["type"])
    blocks = list(policy.get("blocks", []))
    reviews = {}
    resolved = closed(frame["operations"])
    intake = settled(frame)
    for uid, op in sorted(frame["operations"].items()):
        data = op["content"]
        if op["kind"] == "recheck" and "decision" not in data:
            if (uid not in resolved and data.get("id") in (identifier, "*", None)
                    and (not scopes(data.get("scope")) or overlaps(data["scope"], scope))):
                stop("REVIEW_REQUIRED", "run work resolve for this check", ref=uid,
                     area=data.get("scope"), path=data.get("path", []), status=data.get("status"),
                     criterion=data.get("criterion"), version=data.get("version"))
        elif op["kind"] in ("conflict", "bypass", "recheck") and uid not in intake:
            blocks.append(dict(data, ref=uid))
        if op["kind"] == "clearance" and not data.get("check") and _reviewed(data):
            for ref in op["refs"]:
                reviews.setdefault(ref, []).append(data)
    for block in blocks:
        value = block.get("scope")
        owner = block.get("id")
        if text(owner) and owner not in ("*", identifier) and not block.get("unknown"):
            continue
        if scopes(value) and not overlaps(value, scope):
            continue
        fixes = reviews.get(block.get("ref"), []) if text(block.get("ref")) else []
        if _reviewed(block) or any(f["version"] == block.get("version")
                                  and (_covers(f.get("scope"), value) or _covers(f.get("scope"), scope)) for f in fixes):
            continue
        stop("REVIEW_REQUIRED", "resolve, supplement and verify this version", block.get("actions"),
             ref=block.get("ref"), area=value, path=block.get("path", []), status=block.get("status"))
    local = pending_impacts(frame, state, nodes)
    for page in [*local, *impacts]:
        if page.get("version") != frame["version"]:
            stop("STALE_IMPACT", "recompute impact at current version")
            continue
        for group in ("review", "possible", "gaps"):
            for entry in page[group]:
                area = entry.get("scope", page.get("scope"))
                if not scopes(area) or overlaps(area, scope):
                    stop("UNREVIEWED_DEPENDENCY", "check scope and run work assess for this change",
                         group=group, ref=entry.get("ref"), area=area, path=entry.get("path", []),
                         source=page.get("before"), after=page.get("after"), problem=entry.get("code"))
    return dict(id=identifier, scope=scope, repository=frame["repository"], version=frame["version"],
                required=required, passed=used, allowed=allowed, reasons=reasons,
                review=[entry for page in local for entry in page["review"]])
