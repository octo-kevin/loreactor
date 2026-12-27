"""Describe one selected team scope using only its pinned operations and intake."""
from collections import defaultdict

from .activity import CLOSED, _closure, activity
from .codec import canonical, digest, text
from .effective import _covers
from .outcomes import _condition
from .projection import cleaned_drafts, requirements
from .proposal import value


def _pick(data, *keys):
    return {k: data[k] for k in keys if k in data}


# Follow a decision's own inputs, never replay, replaced proposals or prior revisions.
_INPUTS = {
    "revision": {"decision", "merge.case", "merge.decision", "merge.review", "knowledge", "source"},
    "decision": {"proposal", "proposal.set", "conflict"},
    "proposal.set": {"interpretation"},
    "proposal": {"interpretation", "knowledge", "source", "note"},
    "interpretation": {"knowledge", "source", "note"},
    "analysis": {"knowledge", "source"},
    "extraction": {"knowledge", "source"},
    "extract": {"knowledge", "source"},
    "reference": {"knowledge", "source"},
    "knowledge": {"source"},
    "source": {"original"},
}


def _origin(frame, ref, sources, *, item=None, link=None):
    rows = frame["operations"]
    found = {canonical(src): src for src in sources}
    result = dict(records=[], decisions=[])
    todo = [ref]
    if item or link:
        checked = frame["checked"]
        result.update(review=checked["review"], rule=checked["rule"])
        todo = [checked["review"]]
        if item:
            found.update((canonical(src), src) for src in item.get("bases", []))
            for choice in checked.get("resolved", []):
                if choice["target"] == item["id"] and choice["scope"] == item["scope"]:
                    todo.extend([choice["decision"], choice["recheck"]])
        if link:
            cov = checked["coverage"]
            result.update(coverage=cov["id"], analysis=cov["analysis"], point=link["point"])
            for grant in cov["grants"]:
                if grant["point"] == link["point"] and grant["owner"] == link["owner"]:
                    result["decisions"].append(dict(op=cov["id"], kind="grant", rule=cov["rule"],
                                                    actor=grant["confirmation"]["by"],
                                                    version=grant["version"], point=link["point"]))
    seen = set()
    while todo:
        key = todo.pop()
        if key in seen or key not in rows:
            continue
        seen.add(key)
        row = rows[key]
        kind, body = row["kind"], row["content"]
        # Original text, chat replies and entire review payloads stay in the journal.
        info = _pick(body, "actor", "at", "action", "choice", "choices", "status", "role",
                     "rule", "version", "proposal_version", "base", "case", "original",
                     "identity", "origin", "path", "merge", "common", "proof", "decision",
                     "reviewer", "verdict", "receipt")
        info.update(op=key, kind=kind, head=row["head"], branch=row["branch"])
        if key == ref and "rule" in body:
            result["rule"] = body["rule"]
        if kind == "knowledge":
            info.update(_pick(body, "claim", "conditions", "exceptions", "position", "fragment", "use"))
        if kind == "decision" and "confirmation" in body:
            info["actor"] = body["confirmation"]["by"]
        group = "decisions" if kind in ("decision", "merge.decision", "merge.review", "recheck") else "records"
        result[group].append(info)
        if kind != "original":
            found.update((canonical(src), src) for src in row["sources"])
        if kind not in _INPUTS:
            continue
        for parent in row["refs"]:
            role = rows.get(parent, {}).get("kind")
            # Include both sides of this merge, without expanding prior merges.
            if role in _INPUTS[kind] or (key == ref and role == "revision"
                                         and (kind == "proposal" or "merge_case" in body)):
                todo.append(parent)
    for key in ("records", "decisions"):
        result[key].sort(key=lambda r: r["op"])
    return dict(result, sources=[found[k] for k in sorted(found)])


def _belongs(data, identifier, area):
    owners = data.get("requirements", [])
    return ((data.get("id") == identifier or isinstance(owners, list) and identifier in owners)
            and _covers(data.get("scope", "project"), area)
            and area not in data.get("except_scopes", []))


def _tasks(frame, identifier, area, current):
    rows = frame["operations"]
    materials = defaultdict(list)
    proofs = defaultdict(list)
    for op, row in sorted(rows.items()):
        body = row["content"]
        if (row["kind"] == "evidence" and _belongs(body, identifier, area)
                and text(body.get("revision")) and text(body.get("proof"))):
            proofs[body["revision"]].append(dict(op=op, **_pick(body, "revision", "criterion", "proof")))
        if row["kind"] == "attachment":
            for use in body.get("uses", []):
                if _belongs(use, identifier, area):
                    key = use["plan"] + "#" + use["task"]
                    materials[key].append(dict(op=op, purpose=body["purpose"], sources=row["sources"],
                                               revision=use["revision"], criterion=use["criterion"]))
        if row["kind"] == "task.report":
            prep = rows.get(body.get("preparation"), {}).get("content", {})
            if "plan" in prep and "task" in prep:
                key = prep["plan"] + "#" + prep["task"]
                materials[key].append(dict(op=op, purpose="report", head=row["head"],
                                           product=body.get("body", {}).get("revision"),
                                           **_pick(body, "digest", "path", "observation", "review")))
    for op, row in sorted(rows.items()):
        if row["kind"] not in ("task", "boundary"):
            continue
        data = row["content"]
        # A multi-owner task's scopes and owners must be matched as pairs.
        uses = [u for u in data.get("uses", []) if _belongs(u, identifier, area)]
        if not uses and (data.get("uses") or not _belongs(data, identifier, area)):
            continue
        revisions = {u["revision"] for u in uses}
        if not uses:
            if text(data.get("revision")):
                revisions.add(data["revision"])
            revisions.update(k for k in data.get("depends", row["refs"])
                             if k in current or rows.get(k, {}).get("kind") == "revision"
                             or k.startswith("fact-"))
        # This is an index of recorded locations. Only fact conditions decide acceptance.
        criteria = {(u["revision"], u["criterion"]) for u in uses if "criterion" in u}
        locations = [p for key in sorted(revisions) for p in proofs[key]
                     if not criteria or (key, p.get("criterion")) in criteria]
        summary = _pick(data, "target", "scope", "plan", "task_version", "boundary", "status", "depends")
        yield dict(summary, op=op, kind=row["kind"], uses=uses, sources=row["sources"],
                   revisions=sorted(revisions), other_revisions=sorted(revisions - current),
                   attachments=materials[op], revision_evidence=locations)


def describe(frame, identifier, area, facts):
    """Keep evidence tied to the selected revision. Imported reports are references only."""
    checked = frame.get("checked") or {}
    approved = [v for v in checked.get("approved", []) if _covers(v["scope"], area)
                and v["status"] not in ("proposed", "pending")]
    items = {"fact-" + digest(v): v for v in approved if v["kind"] == "requirement" and v["id"] == identifier}
    links = {"link-" + digest(v): v for v in checked.get("coverage", {}).get("links", [])
             if v["owner"] == identifier and v["status"] == "approved"}
    result = []
    for fact in facts:
        ref = fact["ref"]
        origin = _origin(frame, ref, fact["sources"], item=items.get(ref), link=links.get(ref))
        conditions = [_condition(frame, fact, k) for k in fact["evidence"]]
        result.append(dict(fact, origin=origin, conditions=conditions))
    tasks = list(_tasks(frame, identifier, area, {r["ref"] for r in result}))
    scenarios = []
    assets = defaultdict(list)
    for item in sorted((v for v in approved if v["kind"] in ("attachment", "scenario")), key=canonical):
        data = item["value"]
        if item["kind"] == "attachment":
            assets[data["task"]].append(item)
        if item["kind"] == "scenario" and identifier in data["requirements"]:
            scenarios.append(dict(data, id=item["id"], scope=item["scope"], status="pending",
                                  sources=[item["source"]]))
    for key, group in sorted(assets.items()):
        if any(identifier in v["value"].get("requirements", []) for v in group):
            tasks.append(dict(op=key, kind="attachment", target=key, status="reference",
                              attachments=[dict(v["value"], sources=[v["source"]]) for v in group]))
    return dict(facts=result, tasks=tasks, scenarios=scenarios)


def candidates(frame, identifier, area):
    """List open alternatives separately, respecting partial decisions and withdrawals."""
    rows = frame["operations"]
    pending = {}

    def add(op, kind, data, sources, *, link=None, **extra):
        after = data.get("after", data.get("claim", value(data)))
        pending[op] = dict(op=op, kind=kind, status=data.get("status", "pending"),
                           rule=data.get("rule"), after=after, owner=data.get("id", identifier),
                           origin=_origin(frame, op, sources, link=link),
                           **_pick(data, "target", "before", "base", "role", "conditions",
                                   "exceptions", "position", "provisional"),
                           **extra)

    work = activity(frame, identifier, area)
    # Unlocated proposals and provisional revisions bypass activity's normal closure pass.
    actions = [(op, row) for op, row in rows.items() if row["content"].get("status") in CLOSED
               and (row["kind"] in ("decision", "change") or row["content"].get("closes"))]
    for item in work["active"] + work["uncertain"]:
        if item["kind"] not in ("proposal", "revision") or not _covers(item["scope"], area):
            continue
        op = item["op"]
        row = rows[op]
        if item.get("gap") and _closure(row, actions, area):
            continue
        add(op, row["kind"], row["content"], row["sources"], reason=item["reason"])
    # Legacy changes awaiting review and incomplete merge decisions are provisional.
    for op, data in requirements(frame).items():
        if (not data["baseline"] and not data["history"] and _belongs(data, identifier, area)
                and data.get("status") not in CLOSED | {"proposed"}
                and not _closure(rows[op], actions, area)):
            add(op, "revision", data, data["sources"])
    cleaned = cleaned_drafts(frame)
    for op, row in rows.items():
        data, kind = row["content"], row["kind"]
        if (kind not in ("knowledge", "analysis", "reference", "extraction", "extract")
                # A parsed source is a premise, not a competing interpretation.
                # Its scoped proposals and decisions carry the full reference above.
                or (kind == "knowledge" and data.get("role") == "reference" and "use" in data)
                or op in cleaned or data.get("status") in CLOSED | {"approved", "excluded"}
                or not _belongs(data, identifier, area)
                or not any(k in data for k in ("after", "claim", "rules"))
                or _closure(row, actions, area)):
            continue
        add(op, kind, data, row["sources"])
    coverage = (frame.get("checked") or {}).get("coverage", {})
    for link in coverage.get("links", []):
        point = link["knowledge"]
        # An intake section names a source location, not a business scope.
        if (link["owner"] == identifier and link["status"] == "pending"
                and _covers(point.get("applies", "project"), area)):
            add("link-" + digest(link), "knowledge", dict(point, id=identifier, rule=coverage["rule"]),
                link["sources"], link=link)
    return [dict(pending[key], scope=area) for key in sorted(pending)]
