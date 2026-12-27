from .codec import canonical, fields, text
from .errors import LoreactorError


_REQUIRED = ("op_id", "kind", "content")
_OPTIONAL = ("refs", "sources", "change_id", "baseline")


def identifier(value):
    return text(value) and "\0" not in value and not any(0xD800 <= ord(c) <= 0xDFFF for c in value)


def validate(row):
    if not (fields(row, (*_REQUIRED, *_OPTIONAL, "branch", "head"))
            and all(identifier(row[k]) for k in ("kind", "op_id", "change_id"))
            and all(row[k] is None or text(row[k]) for k in ("branch", "head", "baseline"))
            and isinstance(row["content"], dict)
            and isinstance(row["refs"], list) and all(map(identifier, row["refs"]))
            and len(set(row["refs"])) == len(row["refs"])
            and isinstance(row["sources"], list)
            and all(isinstance(src, dict) and text(src.get("path")) and "version" in src
                    and (src["version"] is None or text(src["version"])) for src in row["sources"])):
        raise LoreactorError("INVALID_OPERATION")
    try:
        return canonical(row)
    except (TypeError, ValueError, RecursionError) as exc:
        raise LoreactorError("INVALID_OPERATION") from exc
