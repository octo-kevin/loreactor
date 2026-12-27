"""First-parent coverage journal. Each saved step contains only deltas and its own inputs."""
from collections import defaultdict

from .analysis import analyze, require, RULE as ANALYSIS
from .codec import digest, fields, loads, text
from .fragments import inventory, RULE as PARTITION
from .journal import Journal
from .lineage import advance
from .packet import pack, unpack
from .timeline import timeline

RULE = "history/1"
KIND = "coverage.step"


def _impact(prior, frame, annotated):
    origins = {p["id"]: "removed" for p in frame["removed"]}
    prior_items, points = prior["items"], prior["knowledge"]
    changed = {k for k, v in annotated["knowledge"].items() if k in points and v != points[k]}
    for p in frame["fragments"]:
        if not p["parents"]:
            continue
        old = prior_items[p["parents"][0]]
        entry = annotated["items"][p["id"]]
        if p["review"]:
            origins[old["id"]] = p["change"]
        elif entry["recorded"] and any(old.get(k) != entry.get(k)
                                       for k in ("points", "disposition", "questions", "importance")):
            origins[old["id"]] = "annotation"
    for key in origins:
        changed.update(prior_items[key]["points"])
    users = defaultdict(set)
    for key, p in points.items():
        for dep in p.get("depends", []):
            users[dep].add(key)
    queue = list(changed)
    while queue:
        extra = users[queue.pop()] - changed
        changed.update(extra)
        queue.extend(extra)
    owners = {r for key in changed for r in points[key]["requirements"]}
    return dict(origins=origins, points=sorted(changed), requirements=sorted(owners))


def _key(prev, commit, rule, note, gaps):
    return "coverage-" + digest([prev, commit, rule, note, gaps])


def _step(previous, snapshot, rule, note, gaps, repo):
    commit = snapshot["commit"]
    raw = note or dict(commit=commit, actor="inventory", items=[], knowledge=[])
    analysis = analyze(commit, raw, repo, snapshot=snapshot)
    prior = previous["items"]
    last = dict(fragments=list(prior.values()), rule=previous["rule"])
    frame = advance(last if previous["id"] else None, dict(snapshot, rule=rule))
    impact = _impact(previous, frame, analysis)
    affected = set(impact["points"])
    updates, reuse, removed, pending = {}, {}, [], {}
    kept = 0
    for part in frame["fragments"]:
        key = part["id"]
        entry = analysis["items"][key]
        old = prior[part["parents"][0]] if part["parents"] else None
        if entry["recorded"]:
            row = dict(entry, **{k: v for k, v in part.items() if k not in entry},
                       origin=commit, reason_code="analyzed")
        elif old and not part["review"] and not affected.intersection(old["points"]):
            if key == old["id"]:
                kept += 1
                continue
            row = {**old, **part, "fragment": key, "reason_code": "same-content-and-scope"}
            reuse[key] = old["id"]
        else:
            reason = part["change"] if part["review"] else "dependency"
            row = {**entry, **part, "origin": commit, "reason_code": reason}
            if old:
                row["points"] = old["points"]
                row["importance"] = old["importance"]
                row["prior_origin"] = old["origin"]
        updates[key] = row
        if not row["complete"]:
            pending[key] = row["reason_code"] if not entry["recorded"] else entry["disposition"]
    current = {p["id"] for p in frame["fragments"]}
    removed = sorted(prior.keys() - current)
    summary = dict(id=_key(previous["id"], commit, rule, note, gaps), commit=commit, rule=rule,
                   parent=previous["id"], input=digest(note), impact=impact, gaps=gaps,
                   reuse=reuse, kept=kept, removed=removed, pending=pending,
                   analyzed=sorted(k for k, v in analysis["items"].items() if v["recorded"]))
    return dict(summary=summary, note=note, updates=updates)


def _empty():
    return dict(id=None, commit=None, rule=None, steps=[], items={}, knowledge={})


def _apply(state, body):
    step = body["summary"]
    require(step["parent"] == state["id"] and step["id"] == _key(
        state["id"], step["commit"], step["rule"], body["note"], step["gaps"]),
        "INVALID_COVERAGE_CHAIN")
    state["steps"].append(step)
    state.update({k: step[k] for k in ("id", "commit", "rule")})
    for key in step["removed"]:
        state["items"].pop(key)
    state["items"].update(body["updates"])
    if body["note"]:
        state["knowledge"].update({p["id"]: p for p in body["note"]["knowledge"]})
    live = {k for r in state["items"].values() for k in r["points"]}
    state["knowledge"] = {k: p for k, p in state["knowledge"].items() if k in live}


def read_history(rows, tip):
    """Read journal rows or exported records, without opening a worktree database."""
    entries = {row["op_id"]: row for row in rows}
    chain, seen = [], set()
    require(text(tip), "INVALID_COVERAGE_CHAIN")
    while tip:
        require(tip not in seen, "INVALID_COVERAGE_CHAIN")
        seen.add(tip)
        body = unpack(entries, tip, KIND)
        step = body["summary"]
        require(step["id"] == tip and (not step["parent"] or step["parent"] in entries[tip]["refs"]),
                "INVALID_COVERAGE_CHAIN")
        chain.append(body)
        tip = step["parent"]
    state = _empty()
    for body in reversed(chain):
        _apply(state, body)
    return state


def track(ref, repo=".", *, notes=(), rules=None, write=True, after=None):
    chain = timeline(ref, repo)
    commits = [s["commit"] for s in chain["steps"]]
    by_commit, rules = {}, {} if rules is None else rules
    require(isinstance(notes, (list, tuple)) and isinstance(rules, dict) and
            rules.keys() <= set(commits) and all(map(text, rules.values())), "INVALID_STEP_INPUT")
    for note in notes:
        require(isinstance(note, dict) and note.get("commit") in commits
                and note["commit"] not in by_commit, "INVALID_STEP_INPUT")
        by_commit[note["commit"]] = note
    journal = Journal(repo) if write else None
    records = {r["op_id"]: r for r in journal.all()} if write else {}
    state, cache, selected = _empty(), {}, "default"
    for i, commit in enumerate(commits, 1):
        selected = rules.get(commit, selected)
        rule = "/".join([RULE, PARTITION, ANALYSIS, selected])
        note = by_commit.get(commit)
        key = _key(state["id"], commit, rule, note, chain["gaps"])
        if key in records:
            body = unpack(records, key, KIND)
            require(body["summary"]["id"] == key, "INVALID_COVERAGE_CHAIN")
        else:
            source = inventory(commit, repo, cache=cache)
            body = _step(state, source, rule, note, chain["gaps"], repo)
            if write:
                refs = [state["id"]] if state["id"] else []
                rows = pack(journal, KIND, key, body, refs=refs, baseline=commit)
                journal.append(rows, checkpoint=(key, rule, i))
                if after:
                    after(key, i)
        _apply(state, body)
    return state


def command(ref, raw):
    options = loads(raw) if raw.strip() else {}
    require(fields(options, (), ("notes", "rules")), "INVALID_STEP_INPUT")
    return track(ref, **options)
