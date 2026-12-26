"""M1-07. Time-bounded inputs and exact, recoverable historical decisions."""

import unittest

from support import RepoCase
from loreactor.errors import LoreactorError
from loreactor.journal import Journal


class Replay(RepoCase):
    def setUp(self):
        super().setUp()
        self.put("policy.md", "### R04 Split\n\nAgent may propose.\n")
        self.first = self.commit()
        self.put("policy.md", "### R04 Split\n\nTasks do not split a requirement.\n")
        self.second = self.commit()
        self.put("other.md", "### R09 Intake\n\nContinue.\n")
        self.end = self.commit()

    def test_T01_no_future_knowledge_and_no_implicit_approval(self):
        from loreactor.replay import replay
        frames = []
        result = replay(self.end, self.repo, observe=frames.append)
        self.assertEqual([f["commit"] for f in frames], [self.first, self.second, self.end])
        self.assertNotIn("Tasks do not", str(frames[0]))
        self.assertNotIn(self.end, str(frames[1]))
        self.assertIn("Agent may propose", str(frames[1]["knowledge"]))
        self.assertNotIn("Tasks do not", str(frames[1]["knowledge"]))
        self.assertEqual(result["commit"], self.end)
        self.assertTrue(result["complete"])
        self.assertEqual(result["channel"], "history")
        self.assertEqual([f["id"] for f in result["facts"]], ["R04", "R09"])
        first = result["facts"][0]
        self.assertEqual(first["status"], "recorded")
        self.assertEqual(first["source"]["commit"], self.second)
        self.assertIn("Tasks do not", str(first["value"]))
        self.assertIn("Agent may propose", str(Journal(self.repo).all()))
        self.assertEqual(self.cli("replay", "--ref", "HEAD"), result)

    def claims(self):
        notes = {}
        for commit, quote, value in ((self.first, "Agent may propose.", "agent"),
                                      (self.second, "Tasks do not split a requirement.", "human")):
            notes[commit] = [
                dict(action="claim", path="policy.md", line=3, quote=quote, target="R04.split",
                     scope=scope, claim=value, reason="explicit excerpt", affects=["R04", "R03"])
                for scope in ("web", "app")]
        return notes

    def test_T02_conflicts_keep_evidence_and_do_not_stop_later_steps(self):
        from loreactor.replay import replay
        notes = self.claims()
        notes[self.second].append(dict(action="gap", path="policy.md", line=3,
            quote="Tasks do not split a requirement.", target="R04.proof", scope="web",
            claim="no execution evidence", reason="missing", affects=["R04"]))
        result = replay(self.end, self.repo, notes=notes)
        self.assertEqual(len(result["steps"]), 3)
        self.assertEqual(len(result["issues"]), 3)
        self.assertEqual({i["state"] for i in result["issues"]}, {"open"})
        self.assertIn("R09", [f["id"] for f in result["facts"]])
        disputes = [i for i in result["issues"] if i["target"] == "R04.split"]
        self.assertEqual(len(disputes), 2)
        for issue in disputes:
            self.assertEqual([s["commit"] for s in issue["sources"]], [self.first, self.second])
            self.assertEqual(set(issue["affects"]), {"R03", "R04"})
            self.assertEqual(issue["claims"], ["agent", "human"])
        self.assertEqual(result["questions"], 0)

    def test_T02_an_unreadable_critical_attachment_stays_pending(self):
        from loreactor.replay import replay
        self.put("evidence.pdf", b"\xff\x00")
        source = self.commit()
        self.put("other.md", "### R09 Intake\n\nFinish.\n")
        last = self.commit()
        notes = {source: [dict(action="gap", path="evidence.pdf", target="R04.proof",
                               scope="all", claim="unreadable", reason="only evidence", affects=["R04"])]}
        report = replay(last, self.repo, notes=notes)
        self.assertTrue(report["complete"])
        self.assertEqual(report["issues"][0]["sources"][0]["version"],
                         self.git("rev-parse", source + ":evidence.pdf"))
        self.assertIn("Finish.", str(report["facts"]))

    def test_T02_attachments_remain_whole(self):
        from loreactor.replay import replay
        self.put("docs/specs/S-01.md", "# S-01 Plan\n\nR04、R09\n\n### R90 Example only")
        self.put("docs/reports/S-01.json", '{"task":"S-01","verdict":"accepted"}')
        end = self.commit()
        state = replay(end, self.repo)
        assets = [f for f in state["facts"] if f["kind"] == "attachment"]
        self.assertEqual([f["value"]["task"] for f in assets], ["S-01", "S-01"])
        self.assertEqual(assets[1]["value"]["requirements"], ["R04", "R09"])
        self.assertEqual(assets[0]["status"], "reported")
        self.assertNotIn("R90", [f["id"] for f in state["facts"]])

    def test_T03_only_the_documented_scope_and_versions_close(self):
        from loreactor.replay import replay
        notes = self.claims()
        self.put("decision", "confirmed for web only")
        final = self.commit()
        notes[final] = [dict(action="decision", path="decision", line=1,
             quote="confirmed for web only", target="R04.split", scope="web",
             claim="human", reason="approved for web", affects=["R04"],
             versions=[self.first, self.second])]
        result = replay(final, self.repo, notes=notes)
        issues = {item["scope"]: item for item in result["issues"]}
        self.assertEqual(issues["app"]["state"], "open")
        self.assertEqual(issues["web"]["state"], "resolved")
        self.assertEqual(issues["web"]["resolution"]["source"]["commit"], final)
        self.assertEqual(len(issues["web"]["sources"]), 2)
        notes[final][0]["versions"] = [self.first]
        mismatch = replay(final, self.repo, notes=notes, rule="test2")
        self.assertFalse(any(i["state"] == "resolved" for i in mismatch["issues"]))

    def test_T04_restart_only_after_commit_and_separate_rule_versions(self):
        from loreactor.replay import replay, history_state

        def crash(frame):
            if frame["commit"] == self.second:
                raise RuntimeError("interrupted")

        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            replay(self.end, self.repo, observe=crash)
        book = Journal(self.repo)
        initial = book.all()
        self.assertEqual(sum(r["kind"] == "history.step" for r in initial), 1)
        visited = []
        resumed = replay(self.end, self.repo, observe=visited.append)
        self.assertEqual([s["commit"] for s in visited], [self.second, self.end])
        self.assertEqual(history_state(book.all(), resumed["run"]), resumed)
        count = len(book.all())
        self.assertEqual(replay(self.end, self.repo), resumed)
        self.assertEqual(len(book.all()), count)
        candidate = replay(self.end, self.repo, rule="new")
        self.assertNotEqual(candidate["run"], resumed["run"])
        self.assertTrue(candidate["requires_review"])
        self.assertEqual(history_state(book.all(), resumed["run"]), resumed)
        self.assertEqual(book.all()[:len(initial)], initial)

    def test_T01_future_citation_is_refused_and_false_steps_are_not_saved(self):
        from loreactor.replay import replay
        bad = self.claims()
        bad[self.first][0]["quote"] = "Tasks do not split a requirement."
        with self.assertRaisesRegex(LoreactorError, "QUOTE_MISMATCH"):
            replay(self.end, self.repo, notes=bad)
        self.assertEqual(Journal(self.repo).all(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
