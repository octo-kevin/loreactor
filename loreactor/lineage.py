"""Conservative first-parent fragment matching and lossless boundary edits."""
from collections import defaultdict
from itertools import accumulate

from .codec import digest, text
from .errors import LoreactorError
from .fragments import inventory
from .snapshot import Snapshot
from .timeline import timeline


def _revision(row, rule):
    return digest([row["kind"], row["content"], row["scope"], rule])


def _groups(rows, key):
    groups = defaultdict(list)
    for item in rows:
        groups[key(item)].append(item)
    return groups


def _pairs(old, current):
    """Use unchanged objects first, then unique moves, then isolated rewrites."""
    prior = {p["id"]: p for p in old}
    pending = {p["id"]: p for p in current}
    found, ambiguous = {}, {}

    def pair(previous, new):
        found[new["id"]] = prior.pop(previous["id"])
        pending.pop(new["id"])

    for key in prior.keys() & pending.keys():
        pair(prior[key], pending[key])

    def same(p):
        return p["kind"], p["content"]

    # Prefer an unambiguous match in the same document, then across documents.
    for key in (lambda p: (p["path"], same(p)), same):
        left, right = _groups(prior.values(), key), _groups(pending.values(), key)
        for k in left.keys() & right.keys():
            if len(left[k]) == len(right[k]) == 1:
                pair(left[k][0], right[k][0])
    for k in left.keys() & right.keys():
        for part in right[k]:
            if part["id"] in pending:
                ambiguous[part["id"]] = sorted(p["identity"] for p in left[k])
                pending.pop(part["id"])

    # Never guess between multiple deleted and inserted blocks of the same kind.
    def lane(p):
        return p["path"], p["kind"]

    unresolved = {i for ids in ambiguous.values() for i in ids}
    left = _groups((p for p in prior.values() if p["identity"] not in unresolved), lane)
    right = _groups(pending.values(), lane)
    for k in left.keys() & right.keys():
        if len(left[k]) == len(right[k]) == 1:
            pair(left[k][0], right[k][0])
        else:
            for p in right[k]:
                ambiguous[p["id"]] = sorted(q["identity"] for q in left[k])
    return found, ambiguous, sorted(prior.values(), key=lambda p: p["id"])


def advance(previous, snapshot):
    """Return a new frame. A match is a lineage hint, never an approval."""
    rule, commit = snapshot["rule"], snapshot["commit"]
    new = [dict(part, path=f["path"], version=f["version"])
           for f in snapshot["files"] for part in f["fragments"]]
    new.sort(key=lambda p: (p["path"], p["start"] or 0, p["id"]))
    pairs, ambiguous, deleted = _pairs(previous["fragments"] if previous else (), new)
    for row in new:
        at = row["id"]
        old = pairs.get(at)
        candidates = ambiguous.get(at, [])
        change = "ambiguous" if candidates else "added"
        if old:
            if previous["rule"] != rule:
                change = "rule"
            elif old["content"] != row["content"]:
                change = "rewrite"
            elif old["scope"] != row["scope"]:
                change = "context"
            elif (old["path"], old["start"]) != (row["path"], row["start"]):
                change = "moved"
            else:
                change = "unchanged"
        row.update(identity=old["identity"] if old else digest([commit, at]),
                   revision=_revision(row, rule), change=change,
                   parents=[old["id"]] if old else [], candidates=candidates,
                   review=change not in ("moved", "unchanged"))
    return dict(commit=commit, rule=rule, fragments=new, adjustments=[],
                removed=[dict(p, change="removed", review=True) for p in deleted])


def history(ref, repo="."):
    """Iterate by first parent, reading unchanged objects only once."""
    cache, last = {}, None
    chain = timeline(ref, repo)
    for step in chain["steps"]:
        last = advance(last, inventory(step["commit"], repo, cache=cache))
        if chain["gaps"]:
            last["gaps"] = chain["gaps"]
        yield last


def adjust(frame, ids, spans, reason, repo="."):
    """Partition a contiguous run by half-open Unicode offsets in LF-normalized text."""
    def require(ok):
        if not ok:
            raise LoreactorError("INVALID_ADJUSTMENT")

    require(text(reason) and isinstance(ids, list) and ids and isinstance(spans, list) and spans)
    parts = frame["fragments"]
    offset = next((i for i, p in enumerate(parts) if p["id"] == ids[0]), -1)
    original = parts[offset:offset + len(ids)]
    require(offset >= 0 and [p["id"] for p in original] == ids)
    first = original[0]
    require(all(p["path"] == first["path"] and p["kind"] in ("paragraph", "item", "row", "adjusted")
                for p in original))
    snapshot = Snapshot.scan(frame["commit"], repo)
    raw = snapshot.read(first["path"], first["version"]).decode("utf-8-sig")
    lines = raw.splitlines()
    source = "\n".join(lines)
    starts = list(accumulate([0] + [len(line) + 1 for line in lines]))

    def region(p):
        return p.get("span", [starts[p["start"] - 1], starts[p["end"]] - 1])

    left, limit = region(original[0])[0], region(original[-1])[1]
    children = []
    for span in spans:
        require(isinstance(span, list) and len(span) == 2 and all(type(n) is int for n in span))
        a, b = span
        require(left == a < b <= limit and source[a:b].strip())
        left = b
        contributors = [p for p in original if region(p)[0] < b and region(p)[1] > a]
        require(contributors)
        context = sorted({n for p in contributors for n in p["context"]})
        child = dict(id=digest([ids, span, reason]), path=first["path"], version=first["version"],
                     start=1 + source.count("\n", 0, a), end=1 + source.count("\n", 0, b - 1),
                     span=span, kind="adjusted", context=context, content=digest(source[a:b]),
                     scope=digest([p["scope"] for p in contributors]),
                     parents=[p["id"] for p in contributors], candidates=[], change="adjusted", review=True)
        child.update(identity=digest([frame["commit"], child["id"]]),
                     revision=_revision(child, frame["rule"]))
        children.append(child)
    require(left == limit)
    record = dict(original=original, reason=reason, spans=spans, children=[p["id"] for p in children])
    return dict(frame, fragments=parts[:offset] + children + parts[offset + len(ids):],
                adjustments=frame["adjustments"] + [record])
