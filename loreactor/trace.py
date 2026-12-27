"""Bounded offline provenance walks and three-way evidence comparisons."""
from collections import deque
from difflib import unified_diff
from itertools import zip_longest
import re

from .analysis import require
from .codec import digest, text
from .errors import LoreactorError
from .projection import attachments, cleaned_drafts, requirements
from .snapshot import Snapshot, git


def _relations(body):
    """Group explicit roles by target, strongest first for single-role consumers."""
    roles = {}
    for rel in ("depends", "supersedes", "historical", "display"):
        targets = body.get(rel)
        if isinstance(targets, list):
            for target in targets:
                if text(target):
                    labels = roles.setdefault(target, [])
                    if rel not in labels:
                        labels.append(rel)
    return roles


def catalog(frame):
    """Return a version graph. Replay edges use the saved run order, never Git dates."""
    nodes = {}
    for uid, row in frame["operations"].items():
        body = row["content"]
        # Merge inputs pin the originals, including replaced claims. They do not
        # consume a live value. The resolution gate checks every unresolved case.
        role = "historical" if row["kind"] == "merge.case" else "refs"
        links = {ref: role for ref in row["refs"]}
        # A generic reference is the fallback when no explicit role is present.
        links.update((ref, labels[0]) for ref, labels in _relations(body).items())
        nodes[uid] = dict(kind=row["kind"], content=body, links=links,
                          sources=row["sources"], baseline=row["baseline"], rule=body.get("rule"))
    for key in cleaned_drafts(frame) & nodes.keys():
        nodes[key]["content"] = dict(nodes[key]["content"], history=True)
    facts = requirements(frame)
    for fact in list(facts.values()) + list(attachments(frame)):
        nodes.setdefault(fact["ref"], dict(kind="fact", content=fact, links={},
                                           sources=fact["sources"], rule=frame["check_rule"]))
    steps = [row["content"] for row in frame["operations"].values() if row["kind"] == "history.step"]
    previous = {}
    for step in sorted(steps, key=lambda s: (s["run"], s["index"])):
        for op in step["documents"]:
            if op not in nodes:
                continue
            for item in nodes[op]["content"]["revisions"]:
                ref = "fact-" + digest(item)
                if ref not in facts:
                    continue
                node = nodes[ref]
                node.update(rule=step["rule"], operation=op)
                key = (step["run"], item["id"], digest(item["scope"]))
                if key in previous:
                    node["links"][previous[key]] = "replay"
                previous[key] = ref
    for ref, fact in facts.items():
        if fact["baseline"] and not fact["history"]:
            for (run, rid, scope), other in previous.items():
                if (rid, scope) == (fact["id"], digest(fact["scope"])) and other != ref:
                    nodes[ref]["links"][other] = "compared_history"
    return nodes


def _read(repo, current, src):
    result = dict(source=src, current_paths=[e.path for e in current.files if e.oid == src["version"]])
    commit = src.get("commit")
    if not text(commit) or not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", commit):
        return dict(result, error="UNPINNED_SOURCE")
    try:
        git(repo, "merge-base", "--is-ancestor", commit, current.commit, error="UNREACHABLE_SOURCE")
        tree = Snapshot.scan(commit, repo)
        raw = tree.read(src["path"], src["version"])
    except LoreactorError as exc:
        return dict(result, error=exc.code)
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return dict(result, binary=True, bytes=len(raw))
    start, end = src.get("start", 1), src.get("end", len(lines))
    if not (type(start) is type(end) is int and 1 <= start <= end <= len(lines)):
        if not lines and "start" not in src:
            return dict(result, text="")
        return dict(result, error="WRONG_RANGE")
    return dict(result, text="\n".join(lines[start-1:end]))


def trace(frame, ref, *, repo=None, depth=12):
    require(text(ref) and type(depth) is int and 0 <= depth <= 100, "INVALID_TRACE")
    repo = repo or frame["worktree"] or "."
    current = Snapshot.scan(frame["commit"], repo)
    records = catalog(frame)
    queue = deque([(ref, 0)])
    seen, nodes, edges, breaks, revisited, more = {ref}, {}, [], [], [], []
    while queue:
        key, level = queue.popleft()
        node = records.get(key)
        if not node:
            breaks.append(dict(ref=key, error="MISSING_REFERENCE"))
            continue
        originals = [_read(repo, current, source) for source in node["sources"]]
        nodes[key] = dict(node, originals=originals)
        breaks.extend(dict(ref=key, **src) for src in originals if "error" in src)
        roles = _relations(node["content"]) if key in frame["operations"] else {}
        for target, rel in sorted(node["links"].items()):
            # Emit every role but traverse a shared target only once.
            for label in roles.get(target, (rel,)):
                edges.append(dict(ref=key, target=target, relation=label))
            if target in seen:
                revisited.append([key, target])
            elif level == depth:
                more.append(target)
            else:
                seen.add(target)
                queue.append((target, level+1))
    return dict(version=frame["version"], ref=ref, nodes=nodes, edges=edges,
                breaks=breaks, revisited=revisited, more=sorted(set(more)-seen))


def _compare(a, b):
    before, after = (s.get("source") if s else None for s in (a, b))
    result = dict(old=before, new=after, lines=[])
    if not a or not b:
        return dict(result, kind="added" if b else "removed")
    if "error" in a or "error" in b:
        return dict(result, kind="unknown")
    if "text" in a and "text" in b:
        result["lines"] = list(unified_diff(a["text"].splitlines(), b["text"].splitlines(),
                                            before["path"], after["path"], lineterm=""))
        same = a["text"] == b["text"]
    else:
        same = before["version"] == after["version"]
    return dict(result, kind=("same" if before == after else "location") if same else "content")


def diff(frame, before, after, *, repo=None):
    left, right = [trace(frame, ref, repo=repo, depth=0) for ref in (before, after)]
    require(before in left["nodes"] and after in right["nodes"], "MISSING_REFERENCE")
    a, b = left["nodes"][before], right["nodes"][after]
    fields = {}
    for k in sorted((a["content"].keys() | b["content"].keys()) -
                    {"ref", "sources", "baseline", "rule", "history", "supersedes"}):
        old, new = a["content"], b["content"]
        if k not in old or k not in new or digest(old[k]) != digest(new[k]):
            fields[k] = {name: data[k] for name, data in (("old", old), ("new", new)) if k in data}
    files = [_compare(x, y) for x, y in zip_longest(a["originals"], b["originals"])]
    users = [dict(ref=uid, uses=before, relation=n["links"][before], rule=n.get("rule"))
             for uid, n in sorted(catalog(frame).items()) if before in n["links"] and uid != after]
    def basis(ref, node):
        return dict(ref=ref, rule=node.get("rule"), baseline=node.get("baseline"), links=node["links"])
    return dict(version=frame["version"], before=before, after=after, fields=fields, files=files,
                basis=dict(old=basis(before, a), new=basis(after, b), users=users),
                breaks=left["breaks"]+right["breaks"])
