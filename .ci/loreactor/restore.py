from hashlib import sha256
import re
from .batches import SCHEMA, prefix
from .codec import fields, loads
from .errors import LoreactorError
from .journal import identifier, validate


DIRECTORY = ".loreactor/records"


def manifest(path, data):
    def require(ok):
        if not ok:
            raise LoreactorError("INVALID_MANIFEST", file=path)

    try:
        plan = loads(data.decode("utf-8"))
    except (LoreactorError, UnicodeError) as exc:
        raise LoreactorError("INVALID_MANIFEST", file=path) from exc
    require(fields(plan, ("schema", "batch", "manifest", "total", "parts")))
    batch = plan["batch"]
    require(plan["schema"] == SCHEMA and isinstance(batch, str)
            and re.fullmatch("[a-f0-9]{32}", batch))
    require(path == plan["manifest"] == prefix(batch) + ".json")
    require(isinstance(plan["parts"], list) and type(plan["total"]) is int
            and plan["total"] == len(plan["parts"]) > 0)
    seen = set()
    for i, part in enumerate(plan["parts"]):
        require(fields(part, ("file", "index", "ops", "bytes", "sha256")))
        require(type(part["index"]) is int and part["index"] == i
                and part["file"] == f"{prefix(batch)}-{i:04}.jsonl")
        require(type(part["bytes"]) is int and part["bytes"] > 0
                and isinstance(part["sha256"], str) and re.fullmatch("[a-f0-9]{64}", part["sha256"]))
        ids = part["ops"]
        require(isinstance(ids, list) and ids and all(map(identifier, ids))
                and len(set(ids)) == len(ids) and seen.isdisjoint(ids))
        seen.update(ids)
    return plan


def read_part(part, raw):
    path = part["file"]
    if not raw.endswith(b"\n"):
        raise LoreactorError("INVALID_LINE", file=path, line=raw.count(b"\n") + 1)
    rows = []
    for number, line in enumerate(raw[:-1].split(b"\n"), 1):
        try:
            row = loads(line.decode("utf-8"))
            validate(row)
        except (UnicodeError, LoreactorError) as exc:
            raise LoreactorError("INVALID_LINE", file=path, line=number) from exc
        rows.append(row)
    if (len(raw) != part["bytes"] or sha256(raw).hexdigest() != part["sha256"]
            or [row["op_id"] for row in rows] != part["ops"]):
        raise LoreactorError("PART_MISMATCH", file=path, index=part["index"])
    return rows
