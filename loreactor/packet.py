"""Chunk large JSON evidence, keeping all parts reachable through ordinary refs."""
from .analysis import require
from .codec import canonical, digest, loads

SIZE = 260_000


def pack(journal, kind, key, body, *, refs=(), baseline=None):
    raw = canonical(body)
    header = journal.operation(key, kind, {}, refs=refs, baseline=baseline)
    if len(raw) <= SIZE:
        return [dict(header, content={"data": body, "digest": digest(body)})]
    parts = [dict(header, op_id=f"{key}.{i // SIZE}", kind=kind + ".part",
                  content={"json": raw[i:i+SIZE].decode("ascii")}, refs=[])
             for i in range(0, len(raw), SIZE)]
    names = [part["op_id"] for part in parts]
    return parts + [dict(header, refs=list(refs)+names,
                         content={"parts": names, "digest": digest(body)})]


def unpack(records, key, kind):
    try:
        entry = records[key]
        require(entry["kind"] == kind, "INVALID_PACKET", op=key)
        payload = entry["content"]
        if "data" in payload:
            data = payload["data"]
        else:
            pieces = []
            for i, label in enumerate(payload["parts"]):
                require(label == f"{key}.{i}" and label in entry["refs"] and
                        records[label]["kind"] == kind + ".part", "INVALID_PACKET", op=key)
                pieces.append(records[label]["content"]["json"])
            data = loads("".join(pieces))
        require(isinstance(data, dict) and digest(data) == payload["digest"],
                "INVALID_PACKET", op=key)
        return data
    except (KeyError, TypeError, ValueError) as exc:
        from .errors import LoreactorError
        raise LoreactorError("INVALID_PACKET", op=key) from exc
