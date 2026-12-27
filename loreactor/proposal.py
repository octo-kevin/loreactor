"""Preserve original statements, analysis, scoped options and later clarifications."""
from collections import defaultdict

from .analysis import names, require
from .codec import digest, fields, text
from .effective import effective
from .workspace import event, get

VALUE_KEYS = ("title", "rules", "constraints", "exceptions", "criteria", "forbidden",
              "parents", "shared", "aliases", "tags", "depends")


def value(row):
    return {key: row[key] for key in VALUE_KEYS if key in row}


def current(frame, rid, area, target):
    state = effective(frame, rid, area)
    require(not any(r["target"] == target for r in state["disputes"]), "DISPUTED_TARGET")
    rows = [r for r in state["effective"] if (r.get("target") or rid) == target]
    # A tombstone is a real version, even though there is no active rule.
    past = [r for r in state["inactive"] if r.get("area") and (r.get("target") or rid) == target]
    replaced = {k for r in rows + past for k in r.get("supersedes", [])}
    rows += [r for r in past if r.get("status") == "retired" and r["ref"] not in replaced]
    require(len({r["ref"] for r in rows}) <= 1, "SPLIT_SCOPES", target=target)
    return rows[0] if rows else None


def _origin(frame, key):
    row = get(frame, key)
    item = row["content"]
    require(row["kind"] in ("source", "knowledge", "note"), "NOT_A_SOURCE", op=key)
    if row["kind"] == "source":
        original = get(frame, item["original"], "original")["content"]
        return dict(op=key, origin=item["origin"], text=original.get("text"), sources=row["sources"],
                    purpose=item["purpose"], status=item["status"], gap=item["gap"])
    return dict(op=key, origin=row["kind"], text=item.get("claim", item.get("body")),
                sources=row["sources"], conditions=item.get("conditions"), status=item["status"])


def _item(frame, item, proposal):
    keys = ("key", "id", "scope", "target", "impact", "reason")
    require(fields(item, (*keys, "keep", "after"), ("options", "group"))
            and all(text(item[k]) for k in keys) and names(item["keep"])
            and names(item.get("options", [])) and ("group" not in item or text(item["group"]))
            and fields(item["after"], (), VALUE_KEYS) and item["after"], "INVALID_OPTION")
    before = current(frame, item["id"], item["scope"], item["target"])
    old = value(before) if before else {}
    after = {**old, **item["after"]}
    require(all(text(v) if k == "title" else names(v) for k,v in after.items()),
            "INVALID_VALUE", key=item["key"])
    if before and before.get("status") == "retired":
        old["status"] = "retired"
    record = dict(item, before=old, after=after, base=before["ref"] if before else None,
                  proposal=proposal, status="proposed", op=proposal+"#"+item["key"])
    return dict(record, version=digest(record))


def propose(work, data):
    keys = ("op", "expect", "change", "goal", "summary")
    columns = ("constraints", "questions", "ideas", "sources")
    require(fields(data, (*keys, *columns, "items"), ("prior", "structure"))
            and ("structure" not in data or isinstance(data["structure"], dict) and data["structure"])
            and all(text(data[k]) for k in keys) and all(names(data[k]) for k in columns)
            and data["sources"] and isinstance(data["items"], list) and data["items"],
            "INVALID_PROPOSAL")
    frame = work.frame(data["expect"])
    for key in data["sources"]:
        _origin(frame, key)
    op, change_id = data["op"], data["change"]
    prior = data.get("prior")
    refs = list(data["sources"])
    if prior is not None:
        previous = get(frame, prior, "proposal.set")
        require(previous["change_id"] == change_id, "CHANGE_MISMATCH")
        refs.append(prior)
    items = [_item(frame, item, op) for item in data["items"]]
    require(names([item["key"] for item in items]), "DUPLICATE_OPTION")
    groups = defaultdict(list)
    for item in items:
        if item.get("group"):
            groups[item["group"]].append(item["key"])
    analysis = {k: data[k] for k in (*columns, "goal", "summary")}
    analysis_id = op+"#analysis"
    record = dict(analysis=analysis_id, prior=prior, groups=dict(groups), change=change_id,
                  items=[r["op"] for r in items], baseline=frame["version"])
    if "structure" in data:
        record["structure"] = data["structure"]
    record["proposal_version"] = digest([record, analysis, items])
    rows = [event(analysis_id, "interpretation", analysis, refs=refs, change=change_id)]
    for item in items:
        rows.append(event(item["op"], "proposal", item, refs=[analysis_id],
                          baseline=item["base"] or frame["version"], change=change_id))
    rows.append(event(op, "proposal.set", record, refs=[analysis_id, *record["items"]], change=change_id))
    if prior:
        rows.append(event(op+"#replaces", "change",
                          dict(status="superseded", scope="project", closes=previous["content"]["items"]),
                          refs=[op, prior], change=change_id))
    work.append(rows, expect=frame["version"])
    return change(work, {"op": op})


def change(work, data):
    require(fields(data, ("op",), ("expect",)), "INVALID_REQUEST")
    frame = work.frame(data.get("expect"))
    op = data["op"]
    record = get(frame, op, "proposal.set")["content"]
    analysis = get(frame, record["analysis"], "interpretation")["content"]
    replaced, decisions = [], defaultdict(list)
    for key, row in sorted(frame["operations"].items()):
        if row["kind"] == "proposal.set" and row["content"].get("prior") == op:
            replaced.append(key)
        if row["kind"] == "decision":
            for ref in row["refs"]:
                decisions[ref].append(key)
    items = [dict(get(frame, key, "proposal")["content"], decided_by=decisions[key])
             for key in record["items"]]
    clarifications = [dict(r["content"], op=k) for k,r in sorted(frame["operations"].items())
                      if r["kind"] == "clarification" and r["content"].get("proposal") == op]
    return {**record, **analysis, "items":items, "op":op, "replaced_by":replaced, "version":frame["version"],
            "origins":[_origin(frame, key) for key in analysis["sources"]], "clarifications":clarifications}


def clarify(work, data):
    keys = ("expect", "op", "proposal", "source", "key", "reason")
    require(fields(data, keys, ("rejected",)) and all(text(v) for v in data.values()), "INVALID_REPLY")
    page = change(work, dict(op=data["proposal"], expect=data["expect"]))
    _origin(work.frame(data["expect"]), data["source"])
    chosen = next((x for x in page["items"] if x["key"] == data["key"]), None)
    require(chosen and ("rejected" not in data or data["rejected"] in chosen.get("options", [])),
            "UNKNOWN_OPTION")
    body = dict(data, proposal_version=page["proposal_version"], option_version=chosen["version"])
    row = event(data["op"], "clarification", body, refs=[page["op"], data["source"]],
                change=page["change"])
    return work.append([row], expect=data["expect"])
