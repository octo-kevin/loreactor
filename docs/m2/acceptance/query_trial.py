"""Reproduce the M2 handoff against a local M1.6 Git archive, offline."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from loreactor.activity import activity
from loreactor.codec import loads
from loreactor.journal import Journal
from loreactor.lookup import lookup
from loreactor.query_handoff import sample, verify
from loreactor.query_snapshot import snapshot
from loreactor.snapshot import git, pin

DOC = "docs/requirements.md"
TASK, TEST = "trial-old-task", "trial-old-test"
SAFE = ("read", "supplement", "review")
CONTROLLED = ("implement", "accept", "publish")


def local_archive(value):
    if not value or ":" in value or value.startswith(("//", "\\")):
        raise argparse.ArgumentTypeError("expected a local archive directory")
    path = Path(value).resolve()
    if not (path / ".git").is_dir():
        raise argparse.ArgumentTypeError("expected a local Git clone")
    return path


def mark(repo):
    index = git(repo, "ls-files", "--stage", "-z")
    return dict(head=pin("HEAD", repo), index=sha256(index).hexdigest())


def original(repo, row, revision, start, end):
    """Check cited ranges against Git objects, independently of the query renderer."""
    commit = pin(revision, repo)
    obj = git(repo, "rev-parse", commit + ":" + DOC).decode().strip()
    source = dict(commit=commit, path=DOC, version=obj, start=start, end=end)
    assert row["sources"] == [source] and row["scope"] == "project"
    lines = git(repo, "cat-file", "blob", obj).decode().splitlines()[start-1:end]
    assert lines[0] == f"### {row['id']} {row['title']}"
    return "\n".join(lines), [s.strip() for s in lines[1:] if s.strip()]


def compare(page, base, expected, *, ci=False):
    for key in ("commit", "original", "facts", "preview_rules", "preview_candidates"):
        assert page[key] == base[key], key
    assert page["second_import"] == 0
    if page is not base:
        assert page["restored"] == 0
    paths = Counter(map(tuple, page["review"]))
    wanted = Counter(expected)
    extra, missed = paths - wanted, wanted - paths
    assert not extra and not missed, (extra, missed)
    actions = dict.fromkeys(SAFE, True)
    actions.update(dict.fromkeys(CONTROLLED, not (ci or expected)))
    assert page["allowed"] == actions
    reasons = page["reasons"]
    reviews = [r for r in reasons if r["code"] == "UNREVIEWED_DEPENDENCY"]
    checks = [r for r in reasons if r["code"] == "CHECK_NOT_PASSED"]
    assert Counter(tuple(r["path"]) for r in reviews) == wanted
    assert len(reviews) + len(checks) == len(reasons) and len(checks) == int(ci)
    if ci:
        assert checks[0]["check"] == "ci" and checks[0]["expected"] == "gate/1"
        assert checks[0]["observed"] == []
    return dict(version=page["version"], chars=page["chars"], delta=page["chars"]-base["chars"],
                reviews=len(page["review"]), false_positive=extra.total(), false_negative=missed.total(),
                blocked=[k for k, allowed in page["allowed"].items() if not allowed],
                reasons=Counter(r["code"] for r in reasons))


def trial(repo, packet):
    initial = mark(repo)
    assert initial["head"] == packet["commit"] and not git(repo, "remote")
    assert not (repo / ".loreactor/local").exists()
    assert not git(repo, "status", "--porcelain")
    good, blocked = (packet["examples"][key] for key in ("allowed", "blocked"))
    base = sample(repo, policy=good)
    assert base["commit"] == initial["head"] and base["restored"] == 424
    frame = snapshot(repo, expect=base["version"])
    assert frame["healthy"] and not frame["local"] and len(frame["operations"]) == 424
    hits = lookup(frame, identifier="R04")
    current, = hits["current"]
    previous, = [r for r in hits["history"] if r["sources"][0]["commit"].startswith("b6d6890")]
    preview, = lookup(frame, identifier="R07")["current"]
    old = previous["ref"]
    now, rules = original(repo, current, "3e1a87f", 98, 116)
    past, _ = original(repo, previous, "b6d6890", 95, 111)
    _, preview_rules = original(repo, preview, "3e1a87f", 137, 145)
    fact, = base["facts"]
    assert fact["ref"] == current["ref"] and fact["area"] == "project"
    assert fact["sources"] == current["sources"] and fact["rules"] == rules
    assert base["original"] == now and "不会自动产生子需求" not in past
    assert "按 R03 拆分任务，都不会自动产生子需求。拆分方案经人类确认后生效。" in now
    assert base["preview_candidates"] == 108 and base["preview_rules"] == [preview_rules]
    assert base["chars"] > 0
    isolated = sample(repo, policy=blocked)
    assert isolated["version"] == base["version"]
    stages = dict(clean=compare(base, base, []), ci_only=compare(isolated, base, [], ci=True))

    # Disposable operations only. No business decisions, exports or Git writes.
    book = Journal(repo)
    shared = dict(id="R04", scope="project")
    drafts = [book.operation(f"trial-draft-{i}", "revision",
                             dict(shared, status="superseded", rules=[f"discarded {i}"]))
              for i in range(120)]
    assert book.append(drafts) == len(drafts)
    noisy = sample(repo, policy=good)
    stages["noise"] = compare(noisy, base, [])
    assert noisy["chars"] == base["chars"]

    # A projected fact is a semantic dependency, not a journal operation ID.
    work = dict(shared, target="trial-only-split", status="running")
    assert book.append([book.operation(TASK, "task", dict(work, depends=[old])),
                        book.operation(TEST, "test", dict(work, depends=[TASK]))]) == 2
    related = sample(repo, policy=good)
    expected = [(old, TASK), (old, TASK, TEST)]
    stages["dependency"] = compare(related, base, expected)
    assert related["chars"] > noisy["chars"]
    assert len({base["version"], noisy["version"], related["version"]}) == 3
    frame = snapshot(repo, expect=related["version"])
    assert frame["healthy"] and len(frame["local"]) == 122
    active, = activity(frame, "R04")["active"]
    assert active["op"] == TASK and active["local"] and active["scope"] == "project"
    both = sample(repo, policy=blocked)
    assert both["version"] == related["version"]
    stages["dependency_and_ci"] = compare(both, base, expected, ci=True)
    assert mark(repo) == initial and not git(repo, "status", "--porcelain")
    return dict(git=initial, restored=base["restored"], second_import=base["second_import"],
                source_path=DOC, sources={k: dict(ref=r["ref"], **r["sources"][0])
                    for k, r in (("R04", current), ("R04_old", previous), ("R07", preview))},
                preview_candidates=base["preview_candidates"], noise=len(drafts),
                active=active["op"], paths=related["review"], stages=stages)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=local_archive)
    archive = parser.parse_args().archive
    if not __debug__:
        parser.error("run without Python optimization to enable acceptance assertions")
    for key in list(os.environ):
        if key.startswith("GIT_"):
            del os.environ[key]
    os.environ.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                      GIT_ALLOW_PROTOCOL="file", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1")
    tool = mark(ROOT)
    packet = loads((ROOT / "docs/m2/query-handoff.json").read_bytes())
    verify(packet, ROOT)
    with TemporaryDirectory() as folder:
        repo = Path(folder) / "trial"
        git(folder, "clone", "-q", "--no-local", "--no-recurse-submodules", "--", str(archive), str(repo))
        git(repo, "remote", "remove", "origin")
        result = trial(repo, packet)
    assert mark(ROOT) == tool
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
