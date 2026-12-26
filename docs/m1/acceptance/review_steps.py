"""M1-10 A01. Show the independent scopes in a synthetic worktree."""

import json
import sys

from isolated import ROOT

sys.path.insert(0, str(ROOT / "docs/m1/tdd"))
from support import RepoCase
from review_fixture import begin, competing, pass_review
from loreactor.journal import Journal
from loreactor.review import evaluate


def simulate():
    demo = RepoCase()
    demo.setUp()
    trace = []
    try:
        notes = competing(demo.repo, demo.git)
        book = Journal(demo.repo)
        review = begin(demo.repo, notes)

        def capture(label):
            state = evaluate(book.all(), review)
            trace.append({"step": label, "blocked": sorted(i["scope"] for i in state["unresolved"]),
                          "available": sorted({"app", "web"} - {i["scope"] for i in state["unresolved"]}),
                          "approved": [i["id"] for i in state["approved"]],
                          "retained": {i["scope"]: i["kept"] for i in state["resolved"]},
                          "evidence": sorted([i["history"]["claims"] for i in state["unresolved"]])})
            return state["unresolved"]

        first, second = sorted(capture("initial"), key=lambda i: i["scope"])
        pass_review(book, first)
        capture("partial")
        pass_review(book, second)
        capture("checked")
        demo.put("proposal", "third")
        commit = demo.commit()
        earlier = next(iter(notes.values()))[1]
        notes[commit] = [dict(earlier, path="proposal", line=1, quote="third", claim="third")]
        review = begin(demo.repo, notes)
        capture("new_from_old_base")
        assert [i["blocked"] for i in trace] == [["app", "web"], ["web"], [], ["web"]]
        assert trace[3]["retained"]["web"] == ["first", "second"]
        return trace
    finally:
        demo.doCleanups()


if __name__ == "__main__":
    print(json.dumps({"synthetic": simulate()}, indent=2))
