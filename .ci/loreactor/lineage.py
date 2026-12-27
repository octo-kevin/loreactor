from collections import defaultdict
from .codec import digest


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
