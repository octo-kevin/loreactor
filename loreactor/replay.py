"""Reconstruct the visible past. Nothing here reads a comparison or publishes a view."""

from copy import deepcopy

from .codec import digest, fields, text
from .errors import LoreactorError
from .extract import RULE as EXTRACT_RULE, extract
from .facts import citation, key
from .history_reader import read_page
from .journal import Journal
from .snapshot import Entry, Snapshot
from .timeline import timeline


RULE = "replay/2"


def grouped(items):
    result = {}
    for item in items:
        result.setdefault(key(item), []).append(item)
    return result


def revision_values(group):
    # Attachments are whole documents, so a stable summary cannot prove identity.
    return [(f["value"], f["status"], f["source"]["version"] if f["kind"] == "attachment" else None)
            for f in group]


def project(source, old, new, snapshot, parent):
    """Take the actual parent delta, so a later unrelated edit cannot mask an omission."""
    before = read_page(parent, old)[1] if old and new and old.path == new.path else []
    coverage, current = read_page(snapshot, new) if new else (None, [])
    previous = grouped(before)
    active = grouped(current)
    revisions = []
    for topic, items in active.items():
        if revision_values(previous.get(topic, ())) != revision_values(items):
            revisions.extend(items)
    return {"change": source, "coverage": coverage, "revisions": revisions,
            "retired": [list(k) for k in sorted(previous.keys() - active.keys())],
            "summary": {"changed": [f["id"] for f in revisions],
                        "reason": coverage["reason"] if coverage else "source removed"}}


def annotate(note, snapshot):
    """Validate Agent interpretation against a contemporary source, never a later file."""
    required = ("action", "path", "target", "scope", "claim", "reason", "affects")
    if not (fields(note, required, ("versions", "line", "quote")) and note["action"] in ("claim", "gap", "decision", "inference")
            and all(text(note[k]) for k in ("path", "target", "scope", "claim", "reason"))
            and isinstance(note["affects"], list)
            and all(map(text, note["affects"])) and isinstance(note.get("versions", []), list)
            and all(map(text, note.get("versions", [])))):
        raise LoreactorError("INVALID_NOTE")
    entry = next((item for item in snapshot.files if item.path == note["path"]), None)
    if not entry:
        raise LoreactorError("SOURCE_NOT_VISIBLE", path=note["path"])
    if note["action"] == "gap" and "line" not in note and "quote" not in note:
        source = {"commit": snapshot.commit, "version": entry.oid, "path": entry.path}
        return {**note, "source": source, "use": "unverified"}
    if type(note.get("line")) is not int or not text(note.get("quote")):
        raise LoreactorError("INVALID_NOTE")
    start = note["line"]
    end = start + note["quote"].count("\n")
    source = citation(snapshot.commit, entry, start, end)
    material = {"id": entry.path, "path": entry.path, "commit": snapshot.commit,
                "version": entry.oid, "time": "known", "kind": "document", "state": "read"}
    point = {"id": note["target"], "conditions": note["scope"], "purpose": note["reason"],
             "claim": note["claim"], "requirement": note["target"], "inference": note["action"] == "inference",
             "position": {"start": start, "end": end, "quote": note["quote"]}}
    checked = extract({"source": material, "points": [point]}, snapshot.repo)
    return {**note, "source": source, "use": checked["knowledge"][0]["use"]}


def issue(kind, notes):
    target, scope = notes[0]["target"], notes[0]["scope"]
    sources = [item["source"] for item in notes]
    claims = [item["claim"] for item in notes]
    return {"id": digest([kind, target, scope, sources, claims]), "kind": kind, "target": target,
            "scope": scope, "sources": sources, "claims": claims, "state": "open",
            "affects": sorted({a for item in notes for a in item["affects"]}) or ["*"]}


class History:
    def __init__(self):
        self.documents = {}
        self.coverage = {}
        self.steps = []
        self.issues = {}
        self.claims = {}
        self.notes = []

    def apply_note(self, note):
        self.notes.append(note)
        pair = (note["target"], note["scope"])
        other = self.claims.get(pair)
        if note["action"] == "decision":
            versions = note.get("versions", [])
            for problem in self.issues.values():
                if (problem["state"] == "open" and (problem["target"], problem["scope"]) == pair
                        and versions == [s["commit"] for s in problem["sources"]]):
                    problem.update(state="resolved", resolution=note)
                    self.claims[pair] = note
                    return
            pending = issue("unmatched_decision", [note])
        elif note["action"] in ("gap", "inference"):
            pending = issue(note["action"], [note])
        elif other and other["claim"] != note["claim"]:
            pending = issue("conflict", [other, note])
        else:
            self.claims[pair] = note
            return
        self.issues[pending["id"]] = pending

    def apply(self, step, operations):
        detail = step["content"]
        if (detail["index"] != len(self.steps) or
                (self.steps and step["baseline"] != self.steps[-1]["op_id"])):
            raise LoreactorError("BROKEN_HISTORY", op_id=step["op_id"])
        for ref in detail["documents"]:
            if ref not in operations:
                raise LoreactorError("MISSING_REFERENCE", target=ref)
            record = operations[ref]["content"]
            change = record["change"]
            old, new = change["before"], change["after"]
            if old and (not new or old["path"] != new["path"]):
                self.coverage.pop(old["path"], None)
                self.documents.pop(old["path"], None)
            if new:
                path = new["path"]
                self.coverage[path] = record["coverage"]
                active = self.documents.setdefault(path, {})
                for retired in record["retired"]:
                    active.pop(tuple(retired), None)
                active.update(grouped(record["revisions"]))
        for note in detail["notes"]:
            self.apply_note(note)
        self.steps.append({"op_id": step["op_id"], **detail})

    def facts(self):
        return sorted((f for doc in self.documents.values() for group in doc.values() for f in group),
                      key=key)

    def result(self):
        if not self.steps:
            raise LoreactorError("NO_HISTORY")
        last = self.steps[-1]
        return {"channel": "history", "commit": last["tip"], "run": last["run"], "rule": last["rule"],
                "complete": last["tip"] == last["commit"] and last["length"] == len(self.steps),
                "requires_review": last["requires_review"], "steps": self.steps,
                "coverage": [self.coverage[p] for p in sorted(self.coverage)],
                "facts": self.facts(), "notes": self.notes, "issues": list(self.issues.values()),
                "gaps": self.steps[0]["gaps"], "questions": 0}


def recover(rows, run):
    records = {r["op_id"]: r for r in rows}
    history = History()
    steps = (r for r in rows if r["kind"] == "history.step" and r["content"].get("run") == run)
    for step in sorted(steps, key=lambda r: r["content"]["index"]):
        history.apply(step, records)
    return history


def history_state(rows, run):
    return recover(rows, run).result()


def replay(ref, repo=".", *, rule=RULE, notes=None, observe=None):
    """Process only first-parent changes. Observer receives a copy before each step."""
    log = timeline(ref, repo)
    notes = {} if notes is None else notes
    if not (text(rule) and isinstance(notes, dict) and all(isinstance(v, list) for v in notes.values())
            and notes.keys() <= {s["commit"] for s in log["steps"]}):
        raise LoreactorError("INVALID_NOTES")
    tip = log["commit"]
    run = digest([tip, rule, EXTRACT_RULE, notes])
    journal = Journal(repo)
    previous = journal.all()
    state = recover(previous, run)
    checkpoint = "replay:" + run
    if journal.progress(checkpoint, rule) > len(state.steps):
        raise LoreactorError("BROKEN_HISTORY")
    review = state.steps[0]["requires_review"] if state.steps else any(
        op["kind"] == "history.step" and op["content"].get("tip") == tip for op in previous)
    for index in range(len(state.steps), len(log["steps"])):
        step = log["steps"][index]
        commit = step["commit"]
        current = Snapshot.scan(commit, repo)
        parent = Snapshot.scan(step["parents"][0], repo) if index else None
        changed = {c["before"]["path"] for c in step["changes"] if c["before"]}
        if observe:
            visible = [f for f in state.facts() if f["source"]["path"] in changed]
            observe(deepcopy({**step, "knowledge": visible, "issues": list(state.issues.values())}))
        checked = [annotate(note, current) for note in notes.get(commit, [])]
        change_id = "history-" + digest([run, commit])
        prior = state.steps[-1]["op_id"] if state.steps else None
        documents = {}
        for i, change in enumerate(step["changes"]):
            old = Entry(**change["before"]) if change["before"] else None
            new = Entry(**change["after"]) if change["after"] else None
            edits = project(change, old, new, current, parent)
            entry = new or old
            origin = {"path": entry.path, "version": entry.oid,
                      "commit": commit if new else step["parents"][0]}
            op_id = f"{change_id}/{i}"
            documents[op_id] = journal.operation(
                op_id, "history.document", edits, sources=[origin], change_id=change_id,
                baseline=old.oid if old else None)
        summary = {"commit": commit, "index": index, "parents": step["parents"], "rule": rule,
                   "message": step["message"], "run": run, "tip": tip, "length": len(log["steps"]),
                   "documents": list(documents), "notes": checked, "requires_review": review,
                   "gaps": log["gaps"] if not index else []}
        refs = list(documents) + ([prior] if prior else [])
        record = journal.operation(change_id, "history.step", summary, refs=refs, baseline=prior,
                                   sources=[n["source"] for n in checked])
        journal.append([*documents.values(), record], checkpoint=(checkpoint, rule, index + 1))
        state.apply(record, documents)
    return state.result()
