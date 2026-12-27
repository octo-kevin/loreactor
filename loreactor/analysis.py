"""Validate a single version of Agent annotations against immutable source positions."""
from collections import defaultdict

from .codec import digest, fields, text
from .errors import LoreactorError
from .fragments import inventory
from .snapshot import Snapshot

RULE = "analysis/1"
ROLES = {"rule", "reference", "proposal", "temporary", "script", "quote", "observation", "inference"}
USES = {"extract", "link", "reference", "none", "pending", "dispute"}
LEVELS = {"critical", "reference", "unknown"}


def require(ok, code="INVALID_ANALYSIS", **details):
    if not ok:
        raise LoreactorError(code, **details)


def names(values):
    return isinstance(values, list) and all(map(text, values)) and len(values) == len(set(values))


def fragment_map(snapshot):
    return {p["id"]: dict(p, path=f["path"], version=f["version"])
            for f in snapshot["files"] for p in f["fragments"]}


def _knowledge(points):
    result = {}
    keys = ("id", "target", "claim", "scope", "conditions", "role")
    for p in points:
        require(fields(p, (*keys, "exceptions", "requirements"),
                       ("ownership_gap", "depends", "display", "value")))
        require(all(text(p[k]) for k in keys) and p["role"] in ROLES and p["id"] not in result)
        require(all(names(p.get(k, [])) for k in ("exceptions", "requirements", "depends", "display")))
        require(p["requirements"] or text(p.get("ownership_gap")), "MISSING_OWNERSHIP", point=p["id"])
        require("value" not in p or text(p["value"]))
        result[p["id"]] = p
    for p in points:
        missing = set(p.get("depends", []) + p.get("display", [])) - result.keys()
        require(not missing, "MISSING_POINT", ids=sorted(missing))
    return result


def _waivers(data, parts):
    waived = {}
    for chapter in data.get("chapters", []):
        require(fields(chapter, ("heading", "members", "reason"), ("review",)))
        head = chapter["heading"]
        require(text(head) and text(chapter["reason"]) and names(chapter["members"]))
        h = parts.get(head)
        require(h and h["kind"] == "heading", "NOT_HEADING", fragment=head)
        members = {k for k, p in parts.items() if p["path"] == h["path"] and
                   (k == head or h["start"] in p["context"])}
        require(set(chapter["members"]) == members, "CHAPTER_MISMATCH",
                ids=sorted(members.symmetric_difference(chapter["members"])))
        review = chapter.get("review")
        checked = set()
        if review is not None:
            require(fields(review, ("actor", "commit", "heading", "members", "reason"))
                    and text(review["actor"]) and review["actor"] != data["actor"]
                    and review["commit"] == data["commit"] and review["heading"] == head
                    and names(review["members"]) and text(review["reason"])
                    and set(review["members"]) <= members, "INVALID_CHAPTER_REVIEW", fragment=head)
            checked.update(review["members"])
        for key in members:
            require(key not in waived, "OVERLAPPING_CHAPTERS", fragment=key)
            waived[key] = (chapter, key in checked)
    return waived


def _entry(item, parts, knowledge):
    require(fields(item, ("fragment", "points", "disposition", "reason", "importance"),
                   ("questions", "message", "quote")))
    key = item["fragment"]
    require(text(key) and key in parts, "UNKNOWN_FRAGMENT", fragment=key)
    require(text(item["reason"]) and text(item["disposition"]) and item["disposition"] in USES
            and text(item["importance"]) and item["importance"] in LEVELS
            and names(item["points"]) and names(item.get("questions", [])), fragment=key)
    require(set(item["points"]) <= knowledge.keys(), "MISSING_POINT", fragment=key)
    if item["disposition"] in ("extract", "link"):
        require(item["points"], "EMPTY_LINK", fragment=key)
    if item["disposition"] == "none":
        require(not item["points"], fragment=key)
    if parts[key]["kind"] in ("pointer", "empty", "opaque"):
        require(not item["points"], "UNREADABLE_CITATION", fragment=key)
    return key


def analyze(ref, data, repo=".", *, snapshot=None):
    """Bind every inventory member, including missing annotations. Never approve content."""
    require(fields(data, ("commit", "actor", "items", "knowledge"), ("chapters",))
            and text(data["actor"]) and all(isinstance(data.get(k, []), list)
            for k in ("items", "knowledge", "chapters")))
    snapshot = snapshot if snapshot is not None else inventory(ref, repo)
    require(data["commit"] == snapshot["commit"], "STALE_ANALYSIS")
    parts, points = fragment_map(snapshot), _knowledge(data["knowledge"])
    waived = _waivers(data, parts)
    annotations, sources = {}, defaultdict(list)
    source = None
    for item in data["items"]:
        key = _entry(item, parts, points)
        require(key not in annotations, "DUPLICATE_DISPOSITION", fragment=key)
        annotations[key] = item
        for ref_id in item["points"]:
            sources[ref_id].append(key)
        if "message" in item or "quote" in item:
            p = parts[key]
            require(p["start"] is not None, "UNREADABLE_CITATION", fragment=key)
            source = source or Snapshot.scan(snapshot["commit"], repo)
            raw = source.read(p["path"], p["version"]).decode("utf-8-sig").splitlines()
            quote = "\n".join(raw[p["start"] - 1:p["end"]])
            if "quote" in item:
                require(item["quote"] == quote, "QUOTE_MISMATCH", fragment=key)
            if "message" in item:
                msg = item["message"]
                require(fields(msg, ("id", "topic", "quote")) and all(map(text, msg.values()))
                        and msg["quote"] in quote, "MESSAGE_MISMATCH", fragment=key)
    require(sources.keys() == points.keys(), "UNUSED_KNOWLEDGE",
            ids=sorted(points.keys() - sources.keys()))

    rows = {}
    for key, part in parts.items():
        chapter, checked = waived.get(key, (None, False))
        default = dict(fragment=key, points=[], disposition="none" if chapter else "pending",
                       reason=chapter["reason"] if chapter else "missing disposition",
                       importance="critical" if chapter else "unknown")
        record = annotations.get(key, default)
        complete = bool(key in annotations or checked)
        complete &= record["disposition"] not in ("pending", "dispute")
        complete &= not record.get("questions") and record["importance"] != "unknown"
        complete &= all(points[k]["requirements"] for k in record["points"])
        complete &= part["kind"] not in ("opaque", "pointer")
        if chapter:
            complete &= checked
        rows[key] = dict(part, **record, recorded=key in annotations or bool(chapter),
                         chapter=chapter["heading"] if chapter else None,
                         complete=bool(complete), approved=False)
    output = dict(rule=RULE, inventory_rule=snapshot["rule"], commit=snapshot["commit"],
                  actor=data["actor"], knowledge=points, items=rows, chapters=data.get("chapters", []),
                  sources={k: sorted(v) for k, v in sources.items()})
    return dict(output, analysis_id=digest(output))
