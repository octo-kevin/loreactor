"""Two disputed locations. All approvals below are synthetic fixture data."""

from loreactor.baseline import baseline
from loreactor.journal import Journal
from loreactor.replay import replay


def competing(repo, git):
    notes = {}
    for text in ("first", "second"):
        (repo / "policy.md").write_text("### R04 Rule\n\n" + text + "\n", encoding="utf-8")
        git("add", "--", "policy.md")
        git("commit", "-qm", "test-record opposing claims")
        commit = git("rev-parse", "HEAD")
        notes[commit] = [dict(action="claim", path="policy.md", line=3, quote=text,
                              target="R04.split", scope=scope, claim=text, reason="fixture",
                              affects=["R04"]) for scope in ("app", "web")]
    return notes


def begin(repo, notes):
    from loreactor.review import begin
    history = replay("HEAD", repo, notes=notes)
    return begin(Journal(repo), history, baseline("HEAD", repo))


def approval(problem, choice="coexist", **changes):
    values = dict(conflict=problem["op_id"], scope=problem["scope"], versions=problem["versions"],
                  choice=choice, reason="fixture decision",
                  confirmation={"by": "fixture reviewer", "source": "fixture#decision",
                                "quote": "approve this version and scope", "type": "human"})
    values.update(changes)
    return values


def pass_review(book, problem):
    from loreactor.review import decide, recheck
    decision = decide(book, **approval(problem))
    return recheck(book, decision, verdict="passed", reviewer="fixture", evidence="compared both claims")
