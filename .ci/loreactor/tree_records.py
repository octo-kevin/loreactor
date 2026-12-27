"""Collect record diagnostics from a fixed tree without reading the worktree."""

from .codec import canonical, text
from .errors import LoreactorError
from .journal import identifier
from .restore import manifest, read_part


def _parts(files, problems):
    remaining = set(files)
    for path in sorted(files):
        if not path.endswith(".json"):
            continue
        remaining.remove(path)
        try:
            plan = manifest(path, files[path])
        except LoreactorError as error:
            problems.append(dict(error.as_dict(), scope="*"))
            continue
        for part in plan["parts"]:
            file = part["file"]
            where = dict(batch=plan["batch"], file=file, manifest=path)
            if file not in files:
                problems.append(dict(code="MISSING_PART", scope="*", index=part["index"],
                                     ops=part["ops"], **where))
                continue
            remaining.remove(file)
            try:
                records = read_part(part, files[file])
            except LoreactorError as error:
                problems.append({**where, "scope": "*", "index": part["index"],
                                 "ops": part["ops"], **error.as_dict()})
                continue
            for line, row in enumerate(records, 1):
                yield row, dict(op=row["op_id"], line=line, **where)
    for file in sorted(remaining):
        problems.append(dict(code="MISSING_MANIFEST", file=file, scope="*"))


def _scope(row):
    scope = row["content"].get("scope")
    return scope if text(scope) else "*"


def _relations(rows, locations, problems):
    groups = {}
    for key, row in rows.items():
        where = dict(op=key, scope=_scope(row), locations=locations[key])
        for target in row["refs"]:
            if target not in locations:
                problems.append(dict(code="MISSING_REFERENCE", target=target, **where))
        if "together" not in row["content"]:
            continue
        group = row["content"]["together"]
        if not (isinstance(group, list) and all(map(identifier, group))
                and len(group) == len(set(group)) and key in group):
            problems.append(dict(code="INVALID_GROUP", **where))
            continue
        groups[key] = (row["change_id"], frozenset(group))

    for key, group in groups.items():
        for target in sorted(group[1]):
            if groups.get(target) != group:
                problems.append(dict(code="INCOMPLETE_GROUP", op=key, target=target,
                                     scope=_scope(rows[key]), locations=locations[key]))


def decode(files):
    """Return validated rows, their origins and all blocking problems.

    A valid part can still help locate a selection error in an incomplete batch.
    The tree is usable only when the problems list is empty.
    """
    rows, locations, problems = {}, {}, []
    conflicts = {}
    for row, where in _parts(files, problems):
        key = row["op_id"]
        locations.setdefault(key, []).append(where)
        if key not in rows:
            rows[key] = row
        elif canonical(rows[key]) != canonical(row):
            conflicts.setdefault(key, {_scope(rows[key])}).add(_scope(row))
    for key, scopes in sorted(conflicts.items()):
        del rows[key]
        scope = next(iter(scopes)) if len(scopes) == 1 else "*"
        problems.append(dict(code="OP_ID_CONFLICT", op=key, scope=scope, locations=locations[key]))
    rows = dict(sorted(rows.items()))
    _relations(rows, locations, problems)
    return rows, locations, problems
