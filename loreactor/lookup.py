"""Search visible evidence without choosing between competing claims."""
from .analysis import require
from .codec import digest, text


def _fact(item, history=False):
    return dict(item["value"], id=item["id"], scope=item["scope"], status=item["status"],
                ref="fact-" + digest(item), sources=[item["source"]], history=history,
                baseline=True)


def requirements(frame):
    """Only a checked M1 projection supplies a baseline. Replay alone is historical."""
    checked = frame.get("checked") or {}
    rows = {}
    for item in checked.get("approved", []):
        if item["kind"] == "requirement":
            row = _fact(item)
            rows[row["ref"]] = row
    for op, r in frame["operations"].items():
        data = r["content"]
        if r["kind"] == "revision" and text(data.get("id")):
            rows[op] = dict(data, ref=op, sources=r["sources"], baseline=False,
                            history=data.get("status") in ("retired", "superseded", "rejected", "withdrawn"))
        elif r["kind"] == "history.document":
            for item in data.get("revisions", []):
                if isinstance(item, dict) and item.get("kind") == "requirement":
                    row = _fact(item, True)
                    rows.setdefault(row["ref"], row)
    return rows


def attachments(frame):
    checked = frame.get("checked") or {}
    for link in checked.get("coverage", {}).get("links", []):
        yield dict(link["knowledge"], id=link["owner"], ref="link-" + digest(link),
                   sources=link["sources"], status=link["status"],
                   history=link["status"] == "excluded")
    for op, r in frame["operations"].items():
        if r["kind"] in ("source", "knowledge", "analysis"):
            data = r["content"]
            for owner in data.get("requirements", []):
                if text(owner):
                    yield dict(data, id=owner, ref=op, sources=r["sources"], history=False)


def _texts(data):
    if isinstance(data, str):
        yield data.casefold()
    elif isinstance(data, (list, dict)):
        for value in (data.values() if isinstance(data, dict) else data):
            yield from _texts(value)


def _located(src, source, fragment, line):
    if source and source != src.get("path"):
        return False
    if fragment and fragment != src.get("fragment"):
        return False
    return line is None or (type(src.get("start")) is int and type(src.get("end")) is int
                            and src["start"] <= line <= src["end"])


def lookup(frame, *, identifier=None, query=None, tags=(), source=None, fragment=None,
           line=None, limit=30, cursor=None):
    require(all(x is None or text(x) for x in (identifier, query, source, fragment))
            and isinstance(tags, (list, tuple)) and all(map(text, tags))
            and (line is None or type(line) is int and line > 0 and source)
            and (identifier or query or tags or source or fragment)
            and type(limit) is int and 0 < limit <= 200, "INVALID_SEARCH")
    key = digest(["lookup/1", frame["version"], identifier, query, sorted(set(tags)),
                  source, fragment, line, limit])
    offset = 0
    if cursor is not None:
        require(text(cursor) and len(cursor) <= 96, "STALE_CURSOR")
        number, _, check = cursor.partition(".")
        require(number.isascii() and number.isdecimal() and digest([key, number]) == check,
                "STALE_CURSOR")
        offset = int(number)
    rows = list(requirements(frame).values())
    if query or tags or source or fragment:
        rows.extend(attachments(frame))
    hits, linked = [], False
    for row in rows:
        located = [s for s in row.get("sources", []) if _located(s, source, fragment, line)]
        if source or fragment:
            if not located:
                continue
            linked = True
        if identifier and row["id"] != identifier:
            continue
        if tags and not all(t in row.get("tags", []) for t in tags):
            continue
        matched = []
        if query:
            matched = [field for field in ("id", "title", "aliases", "tags", "rules", "claim",
                                            "conditions", "exceptions", "constraints", "criteria")
                       if any(query.casefold() in value for value in _texts(row.get(field)))]
            if not matched:
                continue
        matched += [key for key, value in (("id", identifier), ("tags", tags), ("source", source),
                                          ("fragment", fragment), ("line", line)) if value and key not in matched]
        hits.append(dict(id=row["id"], ref=row["ref"], scope=row.get("scope"),
                         title=row.get("title"), status=row.get("status", "unknown"),
                         sources=located, matched=matched, history=row["history"]))
    hits.sort(key=lambda x: (x["history"], x["id"], x["ref"]))
    require(not offset or offset < len(hits), "STALE_CURSOR")
    known = source and any(
        source in (r["content"].get("url"), r["content"].get("path"))
        or any(s["path"] == source for s in r["sources"])
        for r in frame["operations"].values() if r["kind"] in ("source", "knowledge", "analysis"))
    status = "matched" if hits else ("unlinked" if known and not linked and not (line or fragment) else "no_match")
    page = hits[offset:offset+limit]
    end = str(offset + len(page))
    return dict(version=frame["version"], gaps=frame["gaps"], status=status, total=len(hits),
                ambiguous=len({x["id"] for x in hits}) > 1,
                current=[x for x in page if not x["history"]], history=[x for x in page if x["history"]],
                next=end+"."+digest([key, end]) if int(end) < len(hits) else None)
