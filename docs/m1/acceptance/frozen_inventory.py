"""M1-08 A01. Audit the independent inventory directly against the one Git tree."""

import json
import re

from isolated import git, isolated
from loreactor.baseline import baseline
from loreactor.codec import digest


def verify(repo, commit):
    result = baseline(commit, repo)
    files = {name: git(repo, "rev-parse", f"{commit}:{name}")
             for name in git(repo, "ls-tree", "-r", "--name-only", commit).splitlines()}
    assert {item["path"]: item["version"] for item in result["inputs"]} == files
    assert len(files) == len(result["coverage"]) == 13
    docs = {name: git(repo, "show", f"{commit}:{name}").splitlines()
            for name in ("docs/requirements.md", "docs/design-principles.md")}
    required = {f"R{i:02}" for i in range(1, 11)}
    principles = {f"P{i:02}" for i in range(1, 11)}
    assert set(result["approval"]) == principles
    expected_links = set()
    original_cases = {}
    for i, line in enumerate(docs["docs/requirements.md"], 1):
        if re.search(r"\| R\d\d(?:、R\d\d)* \|$", line):
            _, given, expected, links, _ = line.split("|")
            original_cases[i] = (given.strip(), expected.strip())
            expected_links.update((i, name) for name in links.strip().split("、"))
    found_links, checked_cases, tracked = set(), {}, []
    for item in result["facts"]:
        source = item["source"]
        name, data = item["id"], item["value"]
        assert source["version"] == files[source["path"]] and source["commit"] == commit
        number = source["start"]
        lines = docs[source["path"]][number-1:source["end"]]
        if item["kind"] == "scenario":
            assert item["status"] == "expected"
            checked_cases[number] = (data["given"], data["expected"])
            found_links.update((number, req) for req in data["requirements"])
            label = data["given"]
        else:
            assert lines[0] == "### " + name + " " + data["title"]
            content = [s.strip() for s in lines[1:] if s.strip()]
            if item["kind"] == "principle":
                principles.remove(name)
                assert item["status"] == "adopted"
                decision = result["approval"][name]
                origin = docs[decision["path"]][decision["start"]-1]
                assert "已采纳" in origin and "P01–P10" in origin
                assert data["rules"] == [s for s in content if s.startswith("**约定**")]
            else:
                required.remove(name)
                assert data["rules"] == content and item["status"] == "recorded"
            label = data["title"]
        tracked.append({"id": name, "status": item["status"], "title": label,
                        "path": source["path"], "lines": [number, source["end"]],
                        "requirements": data.get("requirements", []), "value_digest": digest(data)})
    assert not required and not principles
    assert len(checked_cases) == 23 and checked_cases == original_cases
    assert len(found_links) == 60 and found_links == expected_links
    assert len(result["gaps"]) == 23 and all(g["code"] == "NO_PRODUCT_EVIDENCE" for g in result["gaps"])
    assert all(item["role"] in ("script", "reference") for item in result["coverage"]
               if item["path"].startswith("docs/research/"))
    assert not (repo / ".loreactor").exists()
    assert git(repo, "status", "--porcelain") == ""
    return {"commit": commit, "rule": result["rule"], "coverage": result["coverage"],
            "records": tracked, "unverified_scenarios": len(result["gaps"]),
            "references": len(result["references"]), "snapshot_digest": digest(result)}


if __name__ == "__main__":
    with isolated("8f6744c") as (repo, commit):
        print(json.dumps(verify(repo, commit), ensure_ascii=False, indent=2))
