"""Read two pinned histories. Report lineage without selecting an effective value."""
from collections import defaultdict
import re
import subprocess

from .analysis import names, require
from .check import check
from .codec import canonical, digest, text
from .effective import overlaps, scopes
from .errors import LoreactorError
from .identity import marker, repository_id
from .projection import requirements
from .merge_state import valid_revisions
from .proposal import value
from .restore import DIRECTORY, check_references, manifest, read_part
from .snapshot import Entry, git, pin


RULE = "three-way/1"


def _anchors(repo, left, right, base):
    merge = None
    if right is None:
        merge = pin(left, repo)
        header = git(repo, "cat-file", "commit", merge).partition(b"\n\n")[0]
        parents = [line[7:].decode("ascii") for line in header.splitlines() if line.startswith(b"parent ")]
        require(len(parents) == 2, "TWO_PARENTS_REQUIRED", commit=merge, parents=parents)
        left, right = parents
    left, right = pin(left, repo), pin(right, repo)
    result = subprocess.run(["git", "--no-replace-objects", "merge-base", "--all", left, right],
                            cwd=repo, capture_output=True)
    require(result.returncode in (0, 1), "GIT_READ_FAILED")
    candidates = sorted(result.stdout.decode("ascii").split())
    if base is not None:
        base = pin(base, repo)
        require(base in candidates, "INVALID_MERGE_BASE", base=base, candidates=candidates)
    elif len(candidates) == 1:
        base = candidates[0]
    return dict(left=left, right=right, base=base, merge=merge, bases=candidates)


def _read(repo, commit, variants, gaps):
    """Validate whole batches before taking provenance. A collision must retain both rows."""
    tree = git(repo, "ls-tree", "-rz", "--full-tree", commit, "--", DIRECTORY)
    entries = [Entry.parse(raw) for raw in tree.split(b"\0") if raw]
    files = {e.path: e for e in entries}
    remaining, ids = set(files), set()

    def blob(path):
        entry = files.get(path)
        require(entry is not None, "MISSING_PART", file=path)
        require(entry.mode == "100644", "INVALID_RECORD_FILE", file=path)
        return git(repo, "cat-file", "blob", entry.oid)

    for path in sorted(files):
        if not path.endswith(".json"):
            continue
        remaining.remove(path)
        try:
            plan = manifest(path, blob(path))
            batch = []
            remaining.difference_update(part["file"] for part in plan["parts"])
            for part in plan["parts"]:
                file = part["file"]
                rows = read_part(part, blob(file))
                for line, row in enumerate(rows, 1):
                    origin = dict(commit=commit, path=file, version=files[file].oid, line=line,
                                  batch=plan["batch"])
                    batch.append((row, origin))
        except LoreactorError as exc:
            gaps.append(dict(commit=commit, scope="*", **exc.as_dict()))
            continue
        for row, origin in batch:
            uid = row["op_id"]
            ids.add(uid)
            versions = variants[uid]
            variant = versions.setdefault(digest(row), dict(row=row, origins=[]))
            variant["origins"].append(origin)
    for file in sorted(remaining):
        gaps.append(dict(code="MISSING_MANIFEST", file=file, commit=commit, scope="*"))
    return ids


def _facts(repo, commit, records, gaps):
    """An M1 history observation is usable as an explicit reference, never a new decision."""
    history = {k: r for k, r in records.items() if r["kind"] == "history.document"}
    checked = None
    if any(r["kind"] == "review" for r in records.values()):
        try:
            checked = check(repo, ref=commit)
        except LoreactorError as exc:
            # Later M3 artifacts can invalidate an M1 check. Use only historical citations.
            if exc.code != "CHECK_FAILED":
                raise
    try:
        return requirements(dict(operations=history, checked=checked))
    except (KeyError, TypeError, AttributeError, ValueError):
        gaps.append(dict(code="INVALID_FACT", scope="*", commit=commit))
        return {}


def _position(data):
    key = data.get("id")
    return dict(id=key, target=data.get("target", key), scope=data.get("scope"))


def _prior(row, available):
    refs, baseline = row["content"].get("supersedes", []), row["baseline"]
    require(names(refs) and len(refs) <= 1, "AMBIGUOUS_PREDECESSOR", refs=refs)
    # A journal baseline may be a snapshot digest rather than a business operation.
    if baseline in available or (baseline and not re.fullmatch(r"[a-f0-9]{64}", baseline)):
        require(not refs or baseline == refs[0], "AMBIGUOUS_PREDECESSOR", refs=refs, baseline=baseline)
        return baseline
    return refs[0] if refs else None


def _body(data):
    result = value(data)
    if data.get("status") == "retired":
        result["status"] = "retired"
    return result


def _related(rows, start):
    todo = list(start)
    visited, sources = set(), {}
    while todo:
        uid = todo.pop()
        if uid in visited:
            continue
        require(uid in rows, "MISSING_REFERENCE", missing=uid)
        visited.add(uid)
        row = rows[uid]
        todo.extend(row["refs"])
        for origin in row["sources"]:
            sources[canonical(origin)] = origin
    return sorted(visited), [sources[key] for key in sorted(sources)]


def _validated_parent(rows, key, available):
    """Verify the declared edge, including the decision's independent account."""
    row = rows[key]
    body = row["content"]
    if "merge_case" in body:
        require(key in valid_revisions(rows),"INCOMPLETE_RESOLUTION")
        parent = body["merge_base"]
    else:
        parent = _prior(row,available)
    decision = body.get("decision")
    if decision is not None:
        require(text(decision) and decision in row["refs"]
                and rows.get(decision, {}).get("kind") == "decision", "INVALID_DECISION")
        vote = rows[decision]["content"]
        require(vote.get("status") == body.get("status")
                and ("base" not in vote or vote["base"] == parent)
                and all(vote[k] == body.get(k) for k in ("id","scope","target") if k in vote),
                "DECISION_MISMATCH",decision=decision)
    if parent:
        prior = available.get(parent)
        require(prior is not None, "MISSING_PREDECESSOR", missing=parent)
        area, previous = _position(body), _position(prior)
        domains, wanted = scopes(previous["scope"]), scopes(area["scope"])
        require(previous["id"] == area["id"] and previous["target"] == area["target"]
                and wanted and (domains & {"project","*"} or wanted <= domains),
                "PREDECESSOR_MISMATCH",prior=parent)
    return parent


def _shared(rows, anchors):
    """Being present in both histories does not validate an inherited chain."""
    validated, invalid = {}, {}
    for key in anchors:
        if key not in rows or rows[key]["kind"] != "revision":
            continue
        try:
            validated[key] = _validated_parent(rows,key,anchors)
        except LoreactorError as exc:
            invalid[key] = exc
    return validated,invalid


def _shared_tip(item, revisions, anchors):
    """A branch can fork from one contributor before a later reconciliation."""
    todo = list(item["supersedes"])
    seen, boundary = set(), set()
    while todo:
        key = todo.pop()
        if key in seen:
            continue
        seen.add(key)
        if key in anchors:
            boundary.add(key)
        elif key in revisions:
            todo.extend(revisions[key].get("supersedes",[]))
    prior = item["merge_base"]
    if len(boundary)>1:
        boundary.discard(prior)
    require(len(boundary)<=1, "AMBIGUOUS_PREDECESSOR", refs=sorted(boundary))
    return next(iter(boundary),prior)


def _changes(commit, rows, new, anchors, gaps, *, git_base, unchanged):
    revisions = {uid: row["content"] for uid, row in rows.items() if uid in new
                 and row["kind"] == "revision" and row["content"].get("status") in ("confirmed", "retired")}
    evidence, covered = defaultdict(list), defaultdict(set)
    parents, invalid, combined = {}, {}, set()
    for key, row in rows.items():
        revision = row["content"].get("revision")
        if row["kind"] in ("criterion", "outcome", "evidence") and text(revision):
            evidence[revision].append(key)
    shared, disputed = _shared(rows, anchors)
    known = {**anchors, **revisions}
    for key, item in revisions.items():
        try:
            parent = parents[key] = _validated_parent(rows,key,known)
            if "merge_case" in item:
                parent = parents[key] = _shared_tip(item,revisions,anchors)
                for previous in item["supersedes"]:
                    if previous in revisions:
                        combined.add(previous)
                        covered[previous].update(scopes(item["scope"]))
                covered[key].update(item["except_scopes"])
            if parent in revisions:
                covered[parent].update(scopes(item.get("scope")))
        except LoreactorError as exc:
            invalid[key] = exc

    def follow(uid, area):
        chain, visited = [], set()
        current = uid
        while current in revisions:
            require(current not in visited, "CYCLIC_PREDECESSOR", missing=current)
            visited.add(current)
            chain.append(current)
            if current in invalid:
                raise invalid[current]
            parent = parents[current]
            if not parent:
                break
            current = parent
        if parent:
            chain.append(parent)
            # Retain a short net lineage, but verify the common endpoint back to its root.
            link = parent
            while link:
                require(link not in visited,"CYCLIC_PREDECESSOR",missing=link)
                visited.add(link)
                if link in disputed:
                    raise disputed[link]
                link = shared.get(link)
            replacements = [key for key, prior in shared.items() if prior == parent
                            and overlaps(area["scope"], anchors[key].get("scope"))]
            require(not replacements, "STALE_PREDECESSOR", prior=parent, newer=sorted(replacements))
        else:
            require(git_base, "NO_COMMON_PREDECESSOR")
            require(not any(_position(r)["target"] == area["target"] and r.get("id") == area["id"]
                            and overlaps(area["scope"], r.get("scope")) for r in anchors.values()
                            if not r.get("history")), "MISSING_PREDECESSOR")
        return parent, chain[::-1]

    changes, reached = [], set()
    for uid, data in sorted(revisions.items()):
        area = _position(data)
        domains = scopes(area["scope"])
        general = domains & {"project", "*"}
        if domains and (domains <= covered[uid] or covered[uid] & {"project", "*"}):
            continue
        if domains and not general and covered[uid]:
            area["scope"] = sorted(domains - covered[uid])
        try:
            require(text(area["id"]) and text(area["target"]) and domains
                    and not any(s.strip().lower() in ("?", "unknown", "tbd", "未知", "待定", "待确认")
                                for s in domains), "UNKNOWN_TARGET_OR_SCOPE")
            parent, lineage = follow(uid, area)
            reached.update(lineage)
            prior = anchors.get(parent, {})
            before, after = _body(prior), _body(data)
            require(after and (before or not parent), "UNKNOWN_REVISION_CONTENT")
            changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
            # Reaffirming an old participant's value is still an explicit choice.
            for step in lineage:
                if step in revisions and "merge_case" in revisions[step]:
                    vote = revisions[step].get("merge_vote")
                    if vote:
                        changed.update(rows[vote]["content"]["choices"])
            fields = sorted(changed)
            related, sources = _related(rows, [k for k in lineage if k != parent] + evidence[uid])
            original = _related(rows, [parent])[1] if parent in rows else prior.get("sources", [])
            proofs = sorted(k for k in evidence[uid] if rows[k]["kind"] == "evidence")
            output = changes if fields else unchanged
            output.append(dict(**area, op_id=uid, base=parent, before=before, after=after, fields=fields,
                                status=data["status"], lineage=lineage, related=related, sources=sources,
                                base_sources=original, evidence=proofs,
                                except_scopes=sorted(covered[uid]) if general else []))
        except LoreactorError as exc:
            gaps.append(dict(commit=commit, op_id=uid, **area, **exc.as_dict()))
            reached.add(uid)
    # A verified resolution cites all of its tips but has one comparison baseline.
    for key in combined:
        while key in revisions and key not in reached and key not in invalid:
            reached.add(key)
            key = parents.get(key)
    for uid in sorted(revisions.keys() - reached):
        gaps.append(dict(commit=commit, op_id=uid, **_position(revisions[uid]), code="UNRESOLVED_LINEAGE"))
    return changes


def three_way(repo, left, right=None, *, base=None):
    """Give two refs, or one merge whose parents supply the left and right refs."""
    versions = _anchors(repo, left, right, base)
    left, right, base = (versions[k] for k in ("left", "right", "base"))
    commits = sorted({left, right, base} - {None})
    markers = {c: marker(repo, c) for c in commits}
    projects = set(markers.values()) - {None}
    require(len(projects) <= 1, "PROJECT_MISMATCH")
    repositories = {c: markers[c] or repository_id(repo, c) for c in commits}
    if not projects and len(set(repositories.values())) == 1:
        projects.add(repositories[left])
    variants, gaps = defaultdict(dict), []
    seen = {c: _read(repo, c, variants, gaps) for c in commits}
    conflicts, operations, origins = [], {}, {}
    for uid, values in sorted(variants.items()):
        if len(values) > 1:
            conflicts.append(dict(code="OP_ID_CONFLICT", op_id=uid,
                                  variants=[values[k] for k in sorted(values)]))
        else:
            entry, = values.values()
            operations[uid], origins[uid] = entry["row"], entry["origins"]

    records, facts = {}, {}
    for c in commits:
        rows = records[c] = {uid: row for uid, row in operations.items() if uid in seen[c]}
        try:
            check_references(rows)
        except LoreactorError as exc:
            gaps.append(dict(commit=c, scope="*", **exc.as_dict()))
        facts[c] = _facts(repo, c, rows, gaps)
    common = records[left].keys() & records[right].keys()
    initial = set(records.get(base, {}))
    shared = common | initial
    for c in {left, right}:
        for uid in sorted(initial - seen[c]):
            gaps.append(dict(code="MISSING_BASE_OPERATION", commit=c, op_id=uid,
                             **_position(operations[uid]["content"])))
    anchors = {k: dict(row["content"], sources=row["sources"]) for k, row in operations.items()
               if k in shared and row["kind"] == "revision"
               and row["content"].get("status") in ("confirmed", "retired")}
    for key in sorted(facts[left].keys() & facts[right].keys() | facts.get(base, {}).keys()):
        if key in variants:
            gaps.append(dict(code="FACT_ID_CONFLICT", op_id=key, scope="*"))
            continue
        options = [facts[c][key] for c in commits if key in facts[c]]
        anchors[key] = min(options, key=lambda row: row["history"])
    if base is None and (versions["bases"] or not (common or anchors)):
        gaps.append(dict(code="AMBIGUOUS_MERGE_BASE" if versions["bases"] else "NO_COMMON_BASE",
                         scope="*", candidates=versions["bases"]))
    sides = {"left": left, "right": right}
    new = {side: sorted(records[c].keys() - shared) for side, c in sides.items()}
    unchanged = []
    changes = {side: _changes(c, records[c], set(new[side]), anchors, gaps,
                              git_base=base is not None, unchanged=unchanged)
               for side, c in sides.items()}
    return dict(rule=RULE, **versions, project=next(iter(projects), None), repositories=repositories,
                common=sorted(common),
                base_ids=sorted(initial), new=new, operations=operations, origins=origins, anchors=anchors,
                unchanged=sorted(unchanged,key=canonical), changes=changes, conflicts=conflicts, gaps=sorted(gaps, key=canonical))


def install(commands):
    parser = commands.add_parser("three-way", help="read two tips or a merge's ordered parents")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--left")
    mode.add_argument("--merge")
    parser.add_argument("--right")
    parser.add_argument("--base")

    def command(args):
        require(bool(args.left) == bool(args.right), "INVALID_COMPARISON")
        return three_way(".", args.merge or args.left, args.right, base=args.base)

    parser.set_defaults(run=command)
