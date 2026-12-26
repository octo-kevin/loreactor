"""Observe the first-parent chain. Never infer approval from a Git message."""

from collections import defaultdict
from dataclasses import asdict
import os

from .snapshot import Entry, Snapshot, git, pin


def change(kind, before=None, after=None, ambiguous=False):
    return {"kind": kind, "before": asdict(before) if before else None,
            "after": asdict(after) if after else None, "ambiguous": ambiguous}


def differences(repo, parent, commit):
    # Disable Git's similarity heuristics. Only pair unique, identical objects.
    raw = git(repo, "diff-tree", "--no-commit-id", "--no-renames", "--raw",
              "--no-abbrev", "-r", "-z", parent, commit)
    added, removed, changes = defaultdict(list), defaultdict(list), []
    fields = iter(raw.split(b"\0")[:-1])
    for meta in fields:
        path = os.fsdecode(next(fields))
        if path.startswith(".loreactor/"):
            continue
        old_mode, new_mode, old, new, status = meta[1:].decode("ascii").split()
        before = Entry(path, old, old_mode)
        after = Entry(path, new, new_mode)
        if status == "D":
            removed[old].append(before)
        elif status == "A":
            added[new].append(after)
        else:
            changes.append(change("modify", before, after))
    for oid in added.keys() | removed.keys():
        deleted, created = removed[oid], added[oid]
        if len(deleted) == len(created) == 1:
            changes.append(change("move", deleted[0], created[0]))
        else:
            ambiguous = bool(deleted and created)
            changes.extend(change("delete", row, ambiguous=ambiguous) for row in deleted)
            changes.extend(change("add", after=row, ambiguous=ambiguous) for row in created)
    return sorted(changes, key=lambda item: (item["after"] or item["before"])["path"])


def timeline(ref, repo="."):
    tip = pin(ref, repo)
    chain = git(repo, "rev-list", "--first-parent", "--reverse", tip).decode("ascii").splitlines()
    steps, gaps = [], []
    for index, commit in enumerate(chain):
        # Raw headers retain the real parents even at a shallow boundary.
        header, _, body = git(repo, "cat-file", "commit", commit).partition(b"\n\n")
        parents = [line[7:].decode("ascii") for line in header.splitlines()
                   if line.startswith(b"parent ")]
        if index:
            changes = differences(repo, chain[index-1], commit)
        else:
            if parents:
                gaps.append({"code": "MISSING_PARENT", "commit": commit, "parent": parents[0]})
            changes = [change("initial" if parents else "add", after=row)
                       for row in Snapshot.scan(commit, repo).files]
        steps.append({"commit": commit, "parents": parents, "changes": changes,
                      "message": body.decode("utf-8", "surrogateescape").rstrip("\n")})
    return {"commit": tip, "start": chain[0], "gaps": gaps, "steps": steps}
