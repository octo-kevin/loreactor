"""M1-07 A01 and A02. Exercise a fixed Git history without reading any baseline."""

from unittest.mock import patch

from isolated import git, isolated
from loreactor.journal import Journal
from loreactor.replay import replay


def revisions(repo, name):
    return [f for row in Journal(repo).all() if row["kind"] == "history.document"
            for f in row["content"]["revisions"] if f["id"] == name]


def original():
    with isolated("8f6744c") as (repo, commit):
        frames = []
        state = replay(commit, repo, observe=frames.append)
        steps = git(repo, "rev-list", "--first-parent", "--reverse", commit).splitlines()
        assert state["complete"] and [f["commit"] for f in frames] == steps
        for i, frame in enumerate(frames):
            assert all(k["source"]["commit"] in steps[:i] for k in frame["knowledge"])
        history = revisions(repo, "R04")
        assert [r["source"]["commit"][:7] for r in history] == ["cac2356", "b6d6890", "aaf05b2"]
        assert all("默认保留一个需求点" not in str(r) for r in history[:2])
        assert "不会自动产生子需求" in str(history[2])
        assert "计划仍需人类确认" in str(revisions(repo, "R03")[-1])
        print("A01", len(steps), "steps", len(state["coverage"]), "sources")
        for r in history:
            source = r["source"]
            print(r["id"], source["commit"][:7], source["path"], source["start"], source["end"])
        assert git(repo, "status", "--porcelain") == ""


def interrupted(stop):
    with isolated("8f6744c") as (repo, commit):
        notes = {}
        path = "docs/requirements.md"
        for ref, number, claim in (("cac2356", 63, "synthetic-a"), ("b6d6890", 97, "synthetic-b")):
            revision = git(repo, "rev-parse", ref)
            quote = git(repo, "show", f"{revision}:{path}").splitlines()[number-1]
            notes[revision] = [dict(action="claim", target="R04.demo", scope="fixture",
                                    claim=claim, path=path, line=number, quote=quote,
                                    reason="test-only disagreement", affects=["R04"])]
        visited = []

        def observe(frame):
            if stop and frame["commit"].startswith("aaf05b2"):
                raise InterruptedError
            visited.append(frame["commit"])

        with patch("builtins.input", side_effect=AssertionError("unexpected human prompt")):
            try:
                result = replay(commit, repo, notes=notes, observe=observe)
            except InterruptedError:
                stop = False
                result = replay(commit, repo, notes=notes, observe=observe)
            assert result["questions"] == 0 and result["complete"]
            assert len(result["issues"]) == 1 and result["issues"][0]["state"] == "open"
            assert visited == git(repo, "rev-list", "--reverse", "--first-parent", commit).splitlines()
            return result, Journal(repo).all()


if __name__ == "__main__":
    original()
    full = interrupted(False)
    resumed = interrupted(True)
    assert full == resumed
    print("A02 identical", len(full[1]), "operations,", len(full[0]["issues"]), "open, 0 prompts")
