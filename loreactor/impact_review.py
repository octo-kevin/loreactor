"""Read the exact obligations issued by work assess and work resolve."""
from .codec import digest, text
from .effective import scopes

_FIELDS = ("id", "scope", "criterion", "subject", "target", "category",
           "before", "after", "path", "relation")


def registered(rows, ref):
    """A subject alone cannot prove which version, use and condition were assessed."""
    row = rows.get(ref, {})
    if row.get("kind") != "recheck":
        return False
    check = row["content"]
    op = row.get("change_id")
    source = rows.get(op, {})
    if (source.get("kind") != "assessment" or not all(k in check for k in _FIELDS)
            or check.get("status") != "pending" or "decision" in check):
        return False
    assessment = source["content"]
    version = digest({k:check[k] for k in _FIELDS})
    return (ref == op+"#"+version and check.get("version") == version
            and op in row["refs"] and ref in assessment.get("checks", [])
            and all(assessment.get(k) == check[k] for k in ("before", "after")))


def clears(rows, row):
    """Validate a receipt against its own check, never another reference on the receipt."""
    data = row["content"]
    key = data.get("check")
    if not text(key) or not registered(rows, key):
        return False
    target = rows[key]["content"]
    area = scopes(data.get("scope"))
    reviewed = scopes(data.get("reviewed_scope", data.get("scope")))
    return (row["kind"] == "clearance" and key in row["refs"] and row.get("change_id") == key
            and data.get("closes") == [key] and data.get("status") == "reviewed"
            and all(text(data.get(k)) for k in ("actor", "proof"))
            and data.get("decision") in ("reuse", "invalidate", "propagate", "change")
            and data.get("reviewed_version") == target["version"]
            and bool(area and (reviewed & {"project", "*"} or reviewed >= area))
            and all(k in data and data[k] == target[k]
                    for k in ("id", "scope", "subject", "criterion", "version")))


def closed(rows):
    return {row["content"]["check"]:ref for ref, row in rows.items()
            if row["kind"] == "clearance" and clears(rows, row)}
