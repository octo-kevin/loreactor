"""Immutable batch export. Publish the manifest last and never alter the index."""

from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from .codec import canonical
from .errors import LoreactorError
from .journal import local_path


SCHEMA = "batch/1"


def encode_line(row):
    text = json.dumps(row, sort_keys=True, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    return text.encode("utf-8", "backslashreplace") + b"\n"


def publish(path, raw):
    """Create an immutable file using an atomic no-replace link on the same filesystem."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = NamedTemporaryFile(dir=path.parents[2] / "local", delete=False)
    try:
        with temp:
            temp.write(raw)
            temp.flush()
            os.fsync(temp.fileno())
        try:
            os.link(temp.name, path)
        except FileExistsError:
            if path.is_symlink() or not path.is_file() or path.read_bytes() != raw:
                raise LoreactorError("BATCH_MISMATCH", file=path.name)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def partition(rows, max_lines, max_bytes):
    if not all(type(v) is int and v > 0 for v in (max_lines, max_bytes)):
        raise LoreactorError("INVALID_LIMIT")
    chunk, keys = bytearray(), []
    for row in rows:
        line = encode_line(row)
        if len(line) > max_bytes:
            raise LoreactorError("OP_TOO_LARGE", op_id=row["op_id"], bytes=len(line))
        if keys and (len(keys) == max_lines or len(chunk) + len(line) > max_bytes):
            yield keys, bytes(chunk)
            chunk, keys = bytearray(), []
        chunk.extend(line)
        keys.append(row["op_id"])
    if keys:
        yield keys, bytes(chunk)


def prefix(batch):
    return f".loreactor/records/{batch[:2]}/{batch}"


def plan_batch(rows, batch, max_lines, max_bytes):
    chunks = list(partition(rows, max_lines, max_bytes))
    parts = [{"file": f"{prefix(batch)}-{index:04}.jsonl", "index": index, "ops": keys,
              "bytes": len(raw), "sha256": sha256(raw).hexdigest()}
             for index, (keys, raw) in enumerate(chunks)]
    plan = {"schema": SCHEMA, "batch": batch, "manifest": prefix(batch) + ".json",
            "total": len(parts), "parts": parts}
    return plan, [raw for _, raw in chunks]


def select(rows, selection):
    if selection is None:
        return rows
    keys = set(selection)
    chosen = [row for row in rows if row["op_id"] in keys]
    if len(keys) != len(selection) or len(chosen) != len(keys):
        raise LoreactorError("INVALID_SELECTION")
    return chosen


def export(journal, op_ids=None, *, batch_id=None, max_lines=1000, max_bytes=1024*1024):
    """Resume the reserved batch first, even if new operations arrived in the meantime."""
    plan = journal.export_plan(batch_id)
    if plan:
        ids = [key for part in plan["parts"] for key in part["ops"]]
        if op_ids is not None and sorted(op_ids) != sorted(ids):
            raise LoreactorError("BATCH_MISMATCH", batch=plan["batch"])
        records = {row["op_id"]: row for row in select(journal.all(), ids)}
        chunks = [b"".join(encode_line(records[key]) for key in part["ops"])
                  for part in plan["parts"]]
    elif batch_id is not None:
        raise LoreactorError("UNKNOWN_BATCH", batch=batch_id)
    else:
        rows = select(journal.pending(), op_ids)
        if not rows:
            return None
        plan, chunks = plan_batch(rows, uuid4().hex, max_lines, max_bytes)
        journal.reserve_export(plan)

    batch = plan["batch"]
    for part, raw in zip(plan["parts"], chunks, strict=True):
        if sha256(raw).hexdigest() != part["sha256"]:
            raise LoreactorError("BATCH_MISMATCH", batch=batch, file=part["file"])
        publish(local_path(journal.repo, *Path(part["file"]).parts[1:]), raw)
        journal.append([], checkpoint=("export:" + batch, SCHEMA, part["index"] + 1))
    publish(local_path(journal.repo, *Path(plan["manifest"]).parts[1:]), canonical(plan) + b"\n")
    journal.seal_export(plan)
    return plan
