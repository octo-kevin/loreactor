"""Review boundaries shared by local queries and checked trees. No repository writes."""
from .codec import digest, text

RULE = "legacy/1"


def identity(old, new):
    return digest([RULE, old, new])


def proposal_uses(rows, op):
    row = rows.get(op, {})
    if row.get("kind") != "proposal.set":
        return set()
    analysis = rows.get(row["content"].get("analysis"), {}).get("content", {})
    sources = analysis.get("sources", [])
    return {rows.get(k, {}).get("content", {}).get("use") or k for k in sources if text(k)}


def reviews(rows, key):
    """A review must still address the exact pair, capture and referenced evidence."""
    for op, row in sorted(rows.items()):
        if row["kind"] != "legacy.review":
            continue
        r = row["content"]
        cap = rows.get(r.get("capture"), {})
        source = cap.get("content", {})
        if (r.get("key") == key == source.get("key") and cap.get("kind") == "legacy.capture"
                and identity(source.get("old"), source.get("new")) == key
                and r.get("capture") in row["refs"] and text(r.get("actor")) and text(r.get("proof"))
                and r.get("mode") in ("retain", "change") and r.get("status") == "reviewed"
                and all(k in rows for k in row["refs"])
                and all(k in row["refs"] and rows[k]["kind"] == "decision" for k in r["decisions"])
                and all(k in row["refs"] and rows[k]["kind"] == "knowledge" for k in r["points"])):
            yield op, r, source


def pending_decisions(rows):
    """Only explicitly captured legacy deltas require a second, impact-specific review."""
    uses = {}
    for row in rows.values():
        if row["kind"] == "legacy.capture":
            body = row["content"]
            uses.setdefault(body["use"], set()).add(body["key"])
    if not uses:
        return set()
    result = set()
    for op,row in rows.items():
        if row["kind"] != "decision" or not text(row["content"].get("proposal")):
            continue
        for use in proposal_uses(rows, row["content"]["proposal"]) & uses.keys():
            for key in uses[use]:
                if not any(op in review["decisions"] for _,review,_ in reviews(rows,key)):
                    result.add(op)
    return result


def unresolved(rows, changes):
    """Follow reviewed version transitions only. Unrelated reviews cannot fill a gap."""
    edges = {}
    for row in rows.values():
        if row["kind"] != "legacy.review":
            continue
        for _, _, source in reviews(rows, row["content"].get("key")):
            a, b = source["old"], source["new"]
            for path in {x["path"] for x in (a,b) if x}:
                prior = a["version"] if a and path == a["path"] else None
                after = b["version"] if b and path == b["path"] else None
                edges.setdefault((path, prior),set()).add(after)
    for gap in changes:
        path, start, end = gap["path"], gap.get("reviewed"), gap.get("observed")
        seen, queue = set(), [start]
        while queue:
            value = queue.pop()
            if value not in seen:
                seen.add(value)
                queue.extend(edges.get((path,value), ()))
        if gap["code"] != "SOURCE_CHANGED" or end not in seen:
            yield gap
