"""M1-12 A01. Read real checked records and inspect output, without publishing an entry."""

from hashlib import sha256
import json

from isolated import git, isolated
from loreactor.baseline import baseline
from loreactor.batches import export
from loreactor.journal import Journal
from loreactor.render import render
from loreactor.replay import replay
from loreactor.review import begin


def files(path):
    return {str(p.relative_to(path)): sha256(p.read_bytes()).hexdigest()
            for p in path.rglob("*.md")}


def audit():
    with isolated("8f6744c") as (repo, source):
        book = Journal(repo)
        begin(book, replay(source, repo), baseline(source, repo))
        export(book)
        git(repo, "add", "--", ".loreactor/records")
        git(repo, "commit", "-qm", "test-record isolated intake")
        head = git(repo, "rev-parse", "HEAD")
        target = repo.parent / "view"
        view = render(target, repo=repo, ref=head)
        first = files(target)
        render(target, repo=repo, ref=head)
        assert first == files(target)
        r04 = (target / view["pages"]["R04"]).read_text(encoding="utf-8")
        r10 = (target / view["pages"]["R10"]).read_text(encoding="utf-8")
        pending = (target / view["pending"]).read_text(encoding="utf-8")
        assert "仅指出不清楚时，先尝试澄清原需求" in r04 and "不会自动产生子需求" in r04
        assert "父分支已提交的记录" in r10 and "检查仍在进行、结果不可得" in r10
        assert "待验证" in r04 and "暂无关联的任务报告或成果版本" in r04
        assert pending.count("NO_PRODUCT_EVIDENCE") == 23
        assert all("docs/requirements.md" in page and source in page for page in (r04, r10))
        assert git(repo, "status", "--porcelain") == ""
        return {"source": source, "rule": view["rule"], "pages": sorted(view["pages"]),
                "files": len(first), "different_files_after_second_render": 0,
                "unverified": pending.count("NO_PRODUCT_EVIDENCE"),
                "sample": [next(line for line in body.splitlines() if match in line)
                           for body, match in ((r04, "仅指出不清楚"), (r10, "父分支已提交"),
                                               (r04, "待验证"), (r04, "依据　docs/requirements.md"))]}


if __name__ == "__main__":
    print(json.dumps(audit(), ensure_ascii=False, indent=2))
