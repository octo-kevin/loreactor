"""Find unchecked active uses. No repository, worktree or mutable index access."""
from collections import defaultdict

from .analysis import names, require
from .codec import text
from .effective import effective, overlaps, scopes
from .impact import ENDED, HISTORIC, domains, intersect, known_scopes, reverse, walk
from .impact_review import closed, registered


def uses_for(body, owner, area, before):
    uses = body.get("uses")
    if not uses:
        owners = body.get("requirements") or [body.get("id") or owner]
        require(names(owners), "INVALID_OWNER")
        uses = [dict(id=rid, scope=body.get("scope") or area, criterion=body.get("criterion"))
                for rid in owners]
    require(isinstance(uses, list), "INVALID_USE")
    explicit = any(isinstance(u, dict) and u.get("revision") == before for u in uses)
    for use in uses:
        require(isinstance(use, dict) and text(use.get("id")) and scopes(use.get("scope"))
                and (use.get("criterion") is None or text(use["criterion"])), "INVALID_USE")
        if explicit and text(use.get("revision")) and use["revision"] != before:
            continue
        for scope in sorted(intersect(domains(area), domains(use["scope"]))):
            yield use["id"], scope, use.get("criterion")


def _ancestors(nodes, head):
    seen, pending = {head}, [head]
    while pending:
        for key, relation in nodes[pending.pop()]["links"].items():
            if key in nodes and key not in seen and relation in ("supersedes", "replay", "compared_history"):
                seen.add(key)
                pending.append(key)
                yield key


def _live(nodes, roots):
    """Follow only actual references. A display link or historical comparison consumes no value."""
    visited, pending = set(), list(roots)
    while pending:
        key = pending.pop()
        if key not in nodes or key in visited:
            continue
        visited.add(key)
        for parent, relation in nodes[key]["links"].items():
            if relation in ("depends", "refs"):
                pending.append(parent)
    return visited


def _changes(frame, state, nodes, users, sources_only):
    roots = defaultdict(set)
    for fact in state["effective"]:
        roots[fact["area"]].add(fact["ref"])
    for area, current in sorted(roots.items()):
        for head in sorted(current):
            for before in _ancestors(nodes, head):
                # A plain supersession is not an impact. At least one active use must exist.
                for ref, role in users[before]:
                    data = nodes[ref]["content"]
                    if (ref == head or role in HISTORIC or role == "display"
                            or data.get("status") in ENDED or data.get("history")
                            or known_scopes(data.get("scope")) and not overlaps(data["scope"], area)):
                        continue
                    yield before, head, area, None
                    break
        if sources_only:
            continue
        live = _live(nodes, current)
        for before in sorted(live - current):
            item = nodes[before]
            if item["kind"] not in ("revision", "fact") or not any(
                    role == "supersedes" for _, role in users[before]):
                continue
            data = item["content"]
            if not text(data.get("id")):
                continue
            # A consumer can remain current while its pinned dependency is replaced.
            for new in effective(frame, data["id"], area)["effective"]:
                if before in _ancestors(nodes, new["ref"]):
                    yield before, new["ref"], new["area"], live


def _unregistered(page, nodes, known, live):
    before, after = page["before"], page["after"]
    owner = nodes[after]["content"].get("id")
    for group in ("review", "possible"):
        pending = []
        for item in page[group]:
            ref = item["ref"]
            if live is not None and ref not in live:
                continue
            body = nodes[ref]["content"]
            uses = list(uses_for(body, owner, item["scope"], before))
            # A condition on a shared object never stands in for the other conditions.
            if not uses or not all((before, after, group, ref, *use) in known for use in uses):
                pending.append(item)
        page[group] = pending
    # Source/snapshot faults have their own scoped gates. An unbound use remains unknown
    # even when an assessment happened to inherit the area in which it was requested.
    page["gaps"] = [gap for gap in page["gaps"] if gap.get("code") == "UNKNOWN_SCOPE"
                    and (live is None or gap.get("ref") in live)]
    return page


def _bindings(rows, nodes):
    keys = ("before", "after", "category", "subject", "id", "scope", "criterion")
    known, settled = set(), set()
    resolved = closed(rows)
    for ref, row in rows.items():
        if not registered(rows, ref):
            continue
        check = row["content"]
        known.add(tuple(check[k] for k in keys))
        node = nodes.get(check["subject"], {})
        if (ref in resolved and check["category"] == "review"
                and check["criterion"] is None and node.get("kind") in ("revision", "fact")
                and node["content"].get("id") == check["id"]
                and rows[resolved[ref]]["content"]["decision"] != "propagate"):
            settled.add((check["before"], check["after"], check["subject"], check["scope"]))
    return known, settled


def pending_impacts(frame, state, nodes, *, users=None, sources_only=False):
    users = reverse(nodes) if users is None else users
    known, pages = None, []
    for before, after, area, live in _changes(frame, state, nodes, users, sources_only):
        if known is None:
            known, settled = _bindings(frame["operations"], nodes)
        page = walk(frame, nodes, users, before, after, area, settled=settled)
        pages.append(_unregistered(page, nodes, known, live))
    return pages
