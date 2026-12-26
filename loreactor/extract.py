"""Check the provenance of one extraction. No inference or business decisions."""

import hashlib

from .codec import digest, fields, text
from .errors import LoreactorError
from .snapshot import Snapshot


RULE = "extract/1"
ROLES = {"reference": "reference", "quote": "user_words", "script": "expected",
         "attachment": "reference", "link": "reference", "record": "observation",
         "document": "statement"}


def require(ok):
    if not ok:
        raise LoreactorError("INVALID_EXTRACTION")


def source_lines(source, data, repo):
    version = source["version"]
    require(text(version))
    if "commit" in source:
        require(text(source["commit"]) and "content" not in data)
        snapshot = Snapshot.scan(source["commit"], repo)
        require(snapshot.commit == source["commit"])
        content = snapshot.read(source["path"], version)
    else:
        require(isinstance(data.get("content"), str))
        try:
            content = data["content"].encode()
        except UnicodeEncodeError as exc:
            raise LoreactorError("SOURCE_MISMATCH") from exc
        if version != hashlib.sha256(content).hexdigest():
            raise LoreactorError("SOURCE_MISMATCH")
    try:
        return content.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise LoreactorError("UNREADABLE_SOURCE") from exc


def check_point(point, lines, source):
    keys = ("id", "requirement", "purpose", "claim", "conditions")
    require(fields(point, (*keys, "position"), ("inference",)))
    require(all(text(point[key]) for key in keys) and type(point.get("inference", False)) is bool)
    location = point["position"]
    require(fields(location, ("start", "end", "quote")))
    start, end = location["start"], location["end"]
    require(type(start) is int and type(end) is int and text(location["quote"]))
    if not 1 <= start <= end <= len(lines) or "\n".join(lines[start-1:end]) != location["quote"]:
        raise LoreactorError("QUOTE_MISMATCH", point=point["id"])
    inferred = point.get("inference", False)
    role = "inference" if inferred else ROLES[source["kind"]]
    use = "reconcile_only" if inferred or source["time"] == "unknown" else "traceable"
    return {**point, "role": role, "use": use,
            "meaning": digest([point["claim"], point["conditions"]])}


def extract(data, repo="."):
    """Return attributed statements and gaps. Discard external input beyond cited excerpts."""
    require(fields(data, ("source", "points"), ("gap", "content")))
    source, points, gap = data["source"], data["points"], data.get("gap")
    require(fields(source, ("id", "kind", "path", "version", "state", "time"), ("commit",)))
    require(all(text(source[key]) for key in ("id", "kind", "path")))
    kind, state = source["kind"], source["state"]
    require(kind in ROLES and source["time"] in ("known", "unknown"))
    require(isinstance(points, list) and state in ("read", "partial", "unvisited", "unparsed"))
    require((state == "read" and gap is None) or (state != "read" and text(gap)))
    knowledge = []
    if state in ("read", "partial"):
        lines = source_lines(source, data, repo)
        knowledge = [check_point(point, lines, source) for point in points]
        keys = {(item["id"], item["requirement"], item["purpose"]) for item in knowledge}
        require(len(keys) == len(knowledge))
    else:
        require(not points and "content" not in data)
        require(source["version"] is None or text(source["version"]))
        if "commit" in source:
            require(text(source["commit"]))
            snapshot = Snapshot.scan(source["commit"], repo)
            require(snapshot.commit == source["commit"] and any(
                row.path == source["path"] and row.oid == source["version"] for row in snapshot.files))
    return {"rule": RULE, "source": source, "knowledge": knowledge, "gap": gap}
