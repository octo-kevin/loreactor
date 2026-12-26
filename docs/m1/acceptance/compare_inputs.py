"""M1-09. An omitted change and two synthetic interpretation controls."""

import json
from unittest.mock import patch

from isolated import isolated
from loreactor.baseline import RULE as BASELINE_RULE, baseline
from loreactor.codec import digest
from loreactor.compare import compare, locate
from loreactor.journal import Journal
from loreactor.replay import RULE as REPLAY_RULE, replay
from loreactor.timeline import timeline


def audit(omit):
    with isolated("a6097ca") as (repo, tip):
        log = timeline(tip, repo)
        skipped = next(step for step in log["steps"] if step["commit"].startswith("2a8c271"))
        if omit:
            skipped["changes"] = []
        with patch("loreactor.replay.timeline", return_value=log):
            history = replay(tip, repo)
        end = baseline(tip, repo)
        diff = compare(history, end)
        locations = [locate(Journal(repo).all(), item) for item in diff["differences"]]
        counts = {}
        for dataset in (history, end):
            entries = dataset["facts"]
            counts[dataset["channel"]] = [
                sum(f["kind"] == k for f in entries) for k in ("requirement", "scenario")]
            counts[dataset["channel"]].append(sum(len(f["value"]["requirements"])
                                                   for f in entries if f["kind"] == "scenario"))
        assert counts["history"] == counts["baseline"] == [10, 23, 60]
        if omit:
            change, = diff["differences"]
            assert change["target"] == "R10" and change["kind"] == "stale"
            assert "父分支已提交的记录" in str(change["baseline"]["value"])
            assert len(locations[0]) == 1
        else:
            assert not diff["differences"]
        return {"commit": tip, "omitted": skipped["commit"] if omit else None,
                "inputs": diff["inputs"], "counts": counts, "operations": locations,
                "differences": diff["differences"], "advisories": len(diff["advisories"])}


def wording(value, judgment, reason, impact):
    def sample(channel, rule):
        fact = {"kind": "requirement", "id": "demo", "scope": "web", "status": "recorded",
                "value": {"rules": [rule]},
                "source": {"path": f"{channel}.md", "version": digest(rule),
                           "commit": "synthetic", "start": 1, "end": 1}}
        return {"channel": channel, "commit": "synthetic", "complete": True,
                "rule": REPLAY_RULE if channel == "history" else BASELINE_RULE,
                "facts": [fact], "gaps": []}

    old = sample("history", "只有复查通过，才允许解除阻止。")
    end = sample("baseline", value)
    item, = compare(old, end)["differences"]
    note = dict(id=item["id"], judgment=judgment, reason=reason, impact=impact)
    result, = compare(old, end, explanations=[note])["differences"]
    assert result["blocking"] and result["explanation"] == note
    return result


if __name__ == "__main__":
    pairs = [
        wording("解除阻止前，复查必须通过。", "equivalent",
                "两句均将通过复查列为必要条件，覆盖相同网页端范围。",
                "措辞变化未扩大许可。仍保留差异供复查。"),
        wording("复查未通过时也允许解除阻止。", "opposite",
                "第二句允许在必要条件不满足时放行，原句禁止这种放行。",
                "网页端可能带着未决冲突继续执行，应交由人类裁决。"),
    ]
    print(json.dumps({"clean": audit(False), "omission": audit(True), "synthetic": pairs},
                     ensure_ascii=False, indent=2))
