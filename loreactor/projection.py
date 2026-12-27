"""Read M1 facts and typed journal records without interpreting precedence."""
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


def cleaned_drafts(frame):
    return {key for r in frame["operations"].values() if r["kind"] == "draft.cleanup"
            for key in r["refs"] if key in r["content"].get("originals", {})}


def attachments(frame):
    cleaned = cleaned_drafts(frame)
    checked = frame.get("checked") or {}
    for link in checked.get("coverage", {}).get("links", []):
        yield dict(link["knowledge"], id=link["owner"], ref="link-" + digest(link),
                   sources=link["sources"], status=link["status"],
                   history=link["status"] == "excluded")
    for op, r in frame["operations"].items():
        if op not in cleaned and r["kind"] in ("source", "knowledge", "analysis"):
            data = r["content"]
            for owner in data.get("requirements", []):
                if text(owner):
                    yield dict(data, id=owner, ref=op, sources=r["sources"], history=False)
