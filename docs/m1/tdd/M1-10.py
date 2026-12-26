"""M1-10. Scope decisions and follow-up checks to immutable combinations."""

import unittest

from support import RepoCase
from loreactor.baseline import baseline
from loreactor.replay import replay
from review_fixture import approval, begin, competing, pass_review
from loreactor.errors import LoreactorError
from loreactor.journal import Journal


class ReviewCases(RepoCase):
    def setUp(self):
        super().setUp()
        from loreactor import review
        self.api = review
        self.notes = competing(self.repo, self.git)
        self.book = Journal(self.repo)
        self.review = begin(self.repo, self.notes)

    def status(self, review=None):
        return self.api.evaluate(self.book.all(), review or self.review)

    def test_T01_two_positions_close_independently(self):
        before = self.status()
        self.assertEqual(len(before["unresolved"]), 2)
        self.assertFalse(before["approved"])
        first, second = before["unresolved"]
        receipt = pass_review(self.book, first)
        partial = self.status()
        self.assertEqual([d["op_id"] for d in partial["unresolved"]], [second["op_id"]])
        self.assertEqual(partial["resolved"][0]["recheck"], receipt)
        pass_review(self.book, second)
        complete = self.status()
        self.assertEqual(complete["unresolved"], [])
        self.assertEqual(complete["approved"][0]["id"], "R04")
        rows = {r["op_id"]: r for r in self.book.all()}
        for item in complete["resolved"]:
            self.assertIn(item["conflict"], rows[item["decision"]]["refs"])
            self.assertIn(item["decision"], rows[item["recheck"]]["refs"])

    def test_T02_later_old_base_proposal_requires_separate_review(self):
        for item in self.status()["unresolved"]:
            pass_review(self.book, item)
        self.put("later", "third")
        commit = self.commit()
        earlier = next(iter(self.notes.values()))[1]
        self.notes[commit] = [dict(earlier, path="later", line=1, quote="third", claim="third")]
        newer = begin(self.repo, self.notes)
        current = self.status(newer)
        self.assertEqual(len(current["resolved"]), 2)
        self.assertEqual(len(current["unresolved"]), 1)
        self.assertEqual(current["unresolved"][0]["scope"], "web")
        self.assertEqual(current["resolved"][0]["kept"], ["first", "second"])
        self.assertEqual(self.status()["unresolved"], [])

    def test_T03_unreadable_reference_vs_necessary_evidence(self):
        self.put("manual.pdf", b"\xff\x00")
        version = self.commit()
        ref = begin(self.repo, {})
        self.assertFalse(self.status(ref)["unresolved"])
        self.assertEqual(self.status(ref)["advisories"][0]["field"], "UNPARSED")
        self.put("follow-up", "more")
        self.commit()
        critical = {version: [dict(action="gap", path="manual.pdf", target="R04.proof",
                         scope="app", claim="missing", reason="only evidence", affects=["R04"])]}
        check = begin(self.repo, critical)
        problem, = self.status(check)["unresolved"]
        with self.assertRaisesRegex(LoreactorError, "EVIDENCE_REQUIRED"):
            self.api.decide(self.book, **approval(problem, "supply"))
        proof = {"path": "transcript", "version": "fixture-v2", "position": "p. 2"}
        decision = self.api.decide(self.book, **approval(problem, "supply", proof=proof))
        self.assertTrue(self.status(check)["unresolved"])
        self.api.recheck(self.book, decision, verdict="passed", reviewer="fixture", evidence="read p. 2")
        self.assertFalse(self.status(check)["unresolved"])

    def test_T04_reject_wrong_scope_version_or_inferred_approval(self):
        problem = self.status()["unresolved"][0]
        for edit in (dict(scope="other"), dict(versions=["old"]), dict(confirmation={"type": "guess"})):
            with self.assertRaises(LoreactorError):
                self.api.decide(self.book, **approval(problem, **edit))
        self.api.decide(self.book, **approval(problem))
        self.assertEqual(len(self.status()["unresolved"]), 2)
        count = len(self.book.all())
        self.assertEqual(begin(self.repo, self.notes), self.review)
        self.api.decide(self.book, **approval(problem))
        self.assertEqual(len(self.book.all()), count)
        self.assertEqual(pass_review(self.book, problem), pass_review(self.book, problem))
        self.assertEqual(len(self.book.all()), count + 1)

    def test_T04_explicit_history_choice_does_not_publish_the_other_value(self):
        history = replay("HEAD", self.repo, notes=self.notes)
        end = baseline("HEAD", self.repo)
        end["facts"][0]["value"]["rules"] = ["different"]
        review = self.api.begin(self.book, history, end)
        for item in self.status(review)["unresolved"]:
            if item["kind"] == "conflict":
                pass_review(self.book, item)
                continue
            decision = self.api.decide(self.book, **approval(item, "history"))
            self.api.recheck(self.book, decision, verdict="passed", reviewer="fixture", evidence="read original")
        approved, = self.status(review)["approved"]
        self.assertEqual(approved["value"]["rules"], ["second"])
        self.assertEqual(self.cli("review", "--id", review), self.status(review))

    def test_T04_different_decisions_for_separate_fields(self):
        history = replay("HEAD", self.repo, notes=self.notes)
        end = baseline("HEAD", self.repo)
        end["facts"][0]["value"].update(title="changed title", rules=["different"])
        review = self.api.begin(self.book, history, end)
        for issue in self.status(review)["unresolved"]:
            if issue["kind"] == "conflict":
                pass_review(self.book, issue)
                continue
            choice = "history" if issue["field"] == "title" else "baseline"
            decision = self.cli("decide", data=approval(issue, choice))["op_id"]
            self.cli("recheck", data=dict(decision=decision, verdict="passed", reviewer="fixture",
                                          evidence="checked the declared field"))
        approved, = self.status(review)["approved"]
        self.assertEqual(approved["value"], {"title": "Rule", "rules": ["different"]})
        self.assertEqual(len(approved["bases"]), 2)

    def test_T04_failed_recheck_cannot_be_erased_with_a_later_pass(self):
        item = self.status()["unresolved"][0]
        decision = self.api.decide(self.book, **approval(item))
        self.api.recheck(self.book, decision, verdict="failed", reviewer="fixture", evidence="incomplete")
        pass_review(self.book, item)
        self.assertEqual(self.status()["unresolved"][0]["reason"], "failed_recheck")

    def test_T04_explicit_correction_preserves_prior_decision_and_requires_new_check(self):
        item = self.status()["unresolved"][0]
        pass_review(self.book, item)
        old = self.status()["resolved"][0]["decision"]
        new = self.api.decide(self.book, **approval(item, "second", supersedes=old))
        self.assertEqual(len(self.status()["unresolved"]), 2)
        self.api.recheck(self.book, new, verdict="passed", reviewer="fixture", evidence="checked again")
        self.assertEqual(self.status()["resolved"][0]["kept"], ["second"])
        self.assertIn(old, [r["op_id"] for r in self.book.all()])


if __name__ == "__main__":
    unittest.main(verbosity=2)
