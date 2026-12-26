"""Data contract shared by independent readers. Facts are observations, not approvals."""

from .codec import digest
from .extract import check_point


def key(fact):
    return fact["kind"], fact["id"], fact["scope"]


def scenario_id(given):
    return "scenario-" + digest(given)[:24]


def citation(commit, entry, first, last):
    return {"commit": commit, "path": entry.path, "version": entry.oid, "start": first, "end": last}


def fact(kind, name, value, status, location, lines, *, scope="project"):
    """Bind a structured observation to an actual nonempty span of the supplied text."""
    start, end = location["start"], location["end"]
    quote = "\n".join(lines[start-1:end])
    point = {"id": name, "requirement": name, "purpose": kind, "claim": quote, "conditions": scope,
             "position": {"start": start, "end": end, "quote": quote}}
    check_point(point, lines, {"time": "known", "kind": "document"})
    return {"kind": kind, "id": name, "scope": scope, "value": value,
            "status": status, "source": location}
