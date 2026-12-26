"""M1-06. Validate one Agent extraction without running any supplied material."""

import copy
import hashlib
import unittest

from support import RepoCase


class Extraction(RepoCase):
    def version(self, text):
        self.put("paper", text)
        commit = self.commit()
        return dict(id="paper", kind="reference", path="paper", commit=commit,
                    version=self.git("rev-parse", "HEAD:paper"), time="known", state="read")

    def point(self, line=1, quote="limit 30", conditions="web"):
        return dict(id="limit", requirement="R01", purpose="check default",
                    claim="limit 30", conditions=conditions,
                    position=dict(start=line, end=line, quote=quote))

    def extract(self, source, *points, error=None, **kwargs):
        return self.cli("extract", data=dict(source=source, points=points, **kwargs), error=error)

    def test_T01_check_each_quote_against_its_blob(self):
        source = self.version("limit 30\nallow export\n")
        first = self.point()
        second = dict(self.point(2, "allow export"), id="export", requirement="R02",
                      claim="allow export", purpose="check output")
        out = self.extract(source, first, second)
        self.assertEqual(out["source"], source)
        self.assertEqual([k["requirement"] for k in out["knowledge"]], ["R01", "R02"])
        self.assertEqual(out["knowledge"][1]["position"], second["position"])
        for key in ("position", "purpose", "conditions", "requirement"):
            broken = copy.deepcopy(first)
            del broken[key]
            self.extract(source, broken, error="INVALID_EXTRACTION")
        self.extract(source, self.point(2), error="QUOTE_MISMATCH")
        self.extract(dict(source, version="0"*40), first, error="ENTRY_MISMATCH")
        self.extract(source, dict(first, accepted=True), error="INVALID_EXTRACTION")

    def test_T02_references_do_not_prove_delivery(self):
        source = self.version("limit 30\n")
        script = self.extract(dict(source, kind="script"), self.point())
        self.assertEqual(script["knowledge"][0]["role"], "expected")
        for kind, state in (("link", "unvisited"), ("attachment", "unparsed")):
            ref = dict(id="f", kind=kind, path="https://example.invalid/x", state=state,
                       version=None, time="unknown")
            out = self.extract(ref, gap="no reader")
            self.assertEqual((out["source"], out["knowledge"], out["gap"]), (ref, [], "no reader"))
            self.extract(ref, self.point(), gap="no reader", error="INVALID_EXTRACTION")
        self.extract(dict(source, state="partial"), self.point(), error="INVALID_EXTRACTION")
        self.extract(dict(source, kind="script"), dict(self.point(), role="observed"),
                     error="INVALID_EXTRACTION")

    def test_T03_meaning_excludes_layout_but_includes_conditions(self):
        a = self.extract(self.version("limit 30\n"), self.point())
        b = self.extract(self.version("\nlimit 30\n"), self.point(2))
        c = self.extract(self.version("limit 30 on mobile\n"), self.point(1, "limit 30 on mobile", "mobile"))
        old, moved, revised = (item["knowledge"][0] for item in (a, b, c))
        self.assertNotEqual(a["source"]["version"], b["source"]["version"])
        self.assertNotEqual(old["position"], moved["position"])
        self.assertEqual(old["meaning"], moved["meaning"])
        self.assertNotEqual(moved["meaning"], revised["meaning"])
        self.assertEqual((moved["conditions"], revised["conditions"]), ("web", "mobile"))

    def test_T04_unknown_time_and_inference_remain_separate(self):
        text = "limit 30"
        source = dict(id="quote", kind="quote", path="chat#1", state="read", time="unknown",
                      version=hashlib.sha256(text.encode()).hexdigest())
        out = self.extract(source, self.point(), content=text)
        self.assertNotIn("content", out)
        self.assertEqual(out["knowledge"][0]["use"], "reconcile_only")
        self.assertEqual(out["knowledge"][0]["role"], "user_words")
        inferred = self.extract(self.version(text), dict(self.point(), inference=True))
        self.assertEqual(inferred["knowledge"][0]["use"], "reconcile_only")
        self.extract(source, self.point(), content="different", error="SOURCE_MISMATCH")
        self.extract(source, self.point(), content=text, accepted=True, error="INVALID_EXTRACTION")


if __name__ == "__main__":
    unittest.main(verbosity=2)
