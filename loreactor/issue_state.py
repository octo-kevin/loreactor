"""Shared issue projection for action and task checks."""


def heads(frame):
    rows = {k:r["content"] for k,r in frame["operations"].items()
            if r["kind"] == "issue" and "issue" in r["content"] and "affected" in r["content"]}
    replaced = {r.get("prior") for r in rows.values()}
    return [rows[k] for k in sorted(rows.keys() - replaced)]


def blockers(frame, batch, task):
    return [r["op"] for r in heads(frame) if r["blocking"] and r["batch"] == batch
            and task in r["affected"]]
