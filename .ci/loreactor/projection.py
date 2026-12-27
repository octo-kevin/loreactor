from .codec import digest, text


def requirements(frame):
    rows = {}
    for op, r in frame["operations"].items():
        data = r["content"]
        if r["kind"] == "revision" and text(data.get("id")):
            rows[op] = dict(data, ref=op, sources=r["sources"], baseline=False,
                            history=data.get("status") in ("retired", "superseded", "rejected", "withdrawn"))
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
