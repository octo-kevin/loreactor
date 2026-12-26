"""Replay structured changes on Loreactor's mainline, without switching branches."""

import unittest

if __package__:
    from .verify_model import ROOT, git, read_sections
else:
    from verify_model import ROOT, git, read_sections


BASELINE = "a6097cab68b4"
PATH = "docs/requirements.md"


def records(commit):
    """This fixture covers numbered sections, scenarios and their associations."""
    sections, cases, _ = read_sections(git(ROOT, "show", f"{commit}:{PATH}"))
    rows = {("requirement", key, text) for key, text in sections.items()}
    for given, expected, refs in cases:
        rows.add(("scenario", given, expected))
        for ref in refs.split("、"):
            rows.add(("link", ref, given, expected))
    return rows


def mainline_changes():
    log = git(ROOT, "log", "--first-parent", "--reverse", "--format=%H", BASELINE, "--", PATH)
    previous = set()
    for commit in log.splitlines():
        current = records(commit)
        yield commit, previous - current, current - previous
        previous = current


def replay(changes):
    active = set()
    for _, removed, added in changes:
        active.difference_update(removed)
        active.update(added)
    return active


class ReplayExperiment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.changes = list(mainline_changes())
        cls.baseline = records(BASELINE)

    def test_empty_start_reaches_the_baseline(self):
        self.assertEqual(len(self.changes), 7)
        self.assertEqual(replay([]), set())
        active = replay(self.changes)
        self.assertEqual(active, self.baseline)
        for kind, count in (("requirement", 10), ("scenario", 23), ("link", 60)):
            self.assertEqual(sum(row[0] == kind for row in active), count)

    def test_equal_counts_can_hide_a_stale_rule(self):
        incomplete = replay(c for c in self.changes if not c[0].startswith("2a8c271"))
        self.assertEqual(len(incomplete), len(self.baseline))
        missing = self.baseline - incomplete
        stale = incomplete - self.baseline
        for difference in (missing, stale):
            self.assertEqual([row[:2] for row in difference], [("requirement", "R10")])
        self.assertIn("父分支已提交的记录", next(iter(missing))[2])


if __name__ == "__main__":
    unittest.main(verbosity=2)
