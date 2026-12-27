"""Capture uses separately from immutable bytes and append knowledge by location."""
from datetime import datetime
from hashlib import sha256
import re
from urllib.parse import urlsplit

from .analysis import names, require
from .check import index_entries
from .codec import digest, fields, text
from .fragments import partition
from .snapshot import Entry, Snapshot, git
from .workspace import event, get


def instant(value):
    require(text(value), "INVALID_TIMESTAMP")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        parsed = None
    require(parsed is not None and parsed.utcoffset() is not None, "INVALID_TIMESTAMP")
    return parsed


def _capture(root, frame, data):
    locator, origin = data["locator"], data["origin"]
    version = data.get("version")
    raw, commit = None, None
    if data.get("private"):
        require(re.fullmatch(r"vault:[A-Za-z0-9_-]{1,96}", locator), "CONTROLLED_REFERENCE_REQUIRED")
        return None, None, None, "restricted"
    if origin == "repo":
        require("text" not in data, "AMBIGUOUS_ORIGINAL")
        tree = Snapshot.scan(frame["commit"], root) if frame["commit"] else None
        entry = next((e for e in tree.files if e.path == locator), None) if tree else None
        if entry is None and version is not None:
            # An explicit blob can register a new file for reference only. Never
            # substitute the working copy, a loose blob or an update to a HEAD file.
            staged = next((e for e in index_entries(root) if e.path == locator), None)
            require(not locator.startswith(".loreactor/") and staged is not None
                    and staged.mode in ("100644", "100755") and staged.oid == version,
                    "SOURCE_CHANGED", path=locator)
            raw = git(root, "cat-file", "blob", staged.oid, error="BLOB_UNAVAILABLE")
            return raw, staged.oid, None, "unread"
        if entry is None or entry.mode not in ("100644", "100755"):
            require(version is None, "SOURCE_CHANGED", path=locator)
            return None, version, None, "unavailable"
        require(version is None or version == entry.oid, "SOURCE_CHANGED")
        version, commit = entry.oid, tree.commit
        raw = tree.read(locator, version)
    elif "text" in data:
        require(text(data["text"]), "INVALID_ORIGINAL")
        raw = data["text"].encode("utf-8")
    if "://" in locator:
        try:
            url = urlsplit(locator)
        except ValueError:
            url = None
        require(url and url.scheme in ("https", "http") and url.hostname and not url.username
                and not url.password and not url.query, "CONTROLLED_REFERENCE_REQUIRED")
    return raw, version, commit, "unread" if raw is None else None


def collection(work, data):
    """Build the typed records so a caller can append related evidence atomically."""
    keys = ("op", "expect", "origin", "locator", "purpose", "context", "at")
    require(fields(data, keys, ("requirements", "text", "version", "private", "prior"))
            and all(text(data[k]) for k in keys) and data["origin"] in ("repo", "chat", "external")
            and names(data.get("requirements", [])) and type(data.get("private", False)) is bool
            and ("version" not in data or text(data["version"])), "INVALID_MATERIAL")
    instant(data["at"])
    frame = work.frame()
    location = data["locator"]
    raw, version, commit, gap = _capture(work.repo, frame, data)
    protected = gap == "restricted"
    identity = sha256(raw).hexdigest() if raw is not None else digest([location, version, protected])
    if raw is not None and not version:
        version = identity
    source = dict(path=location, version=version)
    if commit:
        source["commit"] = commit
    original = next((key for key, row in sorted(frame["operations"].items())
                     if row["kind"] == "original" and row["content"].get("identity") == identity), None)
    incoming = []
    if not original:
        original = "original-" + digest([identity, data["op"], frame["commit"]])
        body = dict(identity=identity, version=version, text=data.get("text") if not protected else None)
        incoming.append(event(original, "original", body, sources=[source]))
    refs = [original]
    if "prior" in data:
        refs.append(get(frame, data["prior"], "source")["op_id"])
    fragments = partition(Entry(location, version, "100644"), raw)["fragments"] if not gap else []
    if fragments and fragments[0]["kind"] in ("opaque", "empty"):
        gap = fragments[0]["kind"]
    use = dict(original=original, origin=data["origin"], path=location, version=version,
               at=data["at"], status="unread" if gap else "captured", gap=gap,
               purpose="restricted" if protected else data["purpose"],
               context=None if protected else data["context"], requirements=data.get("requirements", []),
               fragments=fragments, prior=data.get("prior"))
    incoming.append(event(data["op"], "source", use, refs=refs, sources=[source]))
    return incoming, original, fragments, gap


def collect(work, data):
    incoming, original, fragments, gap = collection(work, data)
    result = work.append(incoming, expect=data["expect"])
    return dict(result, original=original, fragments=fragments, gap=gap)


def learn(work, data):
    keys = ("op", "expect", "use", "at", "claim", "conditions", "position")
    require(fields(data, keys, ("version", "fragment", "proof", "requirements", "exceptions"))
            and all(text(data[k]) for k in keys) and names(data.get("requirements", []))
            and names(data.get("exceptions", [])) and ("proof" not in data or text(data["proof"])),
            "INVALID_KNOWLEDGE")
    instant(data["at"])
    use = get(work.frame(), data["use"], "source")
    item = use["content"]
    require(item["gap"] != "restricted", "REDACT_FIRST")
    require(item.get("origin") != "repo" or item["gap"] != "unread", "UNPINNED_SOURCE",
            remedy="collect the committed path with prior set to this use")
    version = data.get("version", item["version"])
    require(text(version) and item["version"] in (None, version), "SOURCE_CHANGED")
    source = dict(use["sources"][0], version=version)
    fragment = data.get("fragment")
    if fragment is not None:
        part = next((p for p in item["fragments"] if p["id"] == fragment), None)
        require(part is not None, "UNKNOWN_FRAGMENT")
        source.update(fragment=fragment, start=part["start"], end=part["end"])
    body = dict(use=data["use"], version=version, at=data["at"], claim=data["claim"], role="reference",
                conditions=data["conditions"], exceptions=data.get("exceptions", []),
                position=data["position"], fragment=fragment, proof=data.get("proof"),
                requirements=data.get("requirements", item["requirements"]),
                status="tested" if "proof" in data else "parsed")
    row = event(data["op"], "knowledge", body, refs=[data["use"]], sources=[source])
    return work.append([row], expect=data["expect"])


def materials(work, data):
    require(fields(data, (), ("id", "use", "expect")) and all(map(text, data.values())), "INVALID_REQUEST")
    frame = work.frame(data.get("expect"))
    uses, knowledge = {}, []
    for key, row in sorted(frame["operations"].items()):
        body = row["content"]
        if row["kind"] == "source" and "original" in body:
            uses[key] = dict(body, op=key, sources=row["sources"])
        if row["kind"] == "knowledge" and "use" in body:
            knowledge.append(dict(body, op=key, sources=row["sources"]))
    def matches(r):
        return "id" not in data or data["id"] in r["requirements"]
    knowledge = [k for k in knowledge if ("use" not in data or k["use"] == data["use"])
                 and (matches(k) or k["use"] in uses and matches(uses[k["use"]]))]
    referenced = {k["use"] for k in knowledge}
    found = [u for op, u in uses.items() if ("use" not in data or op == data["use"])
             and (matches(u) or op in referenced)]
    return dict(version=frame["version"], uses=found, knowledge=knowledge)
