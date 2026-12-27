"""M1-20 offline behavior checks."""

import importlib
import unittest
from support import ROOT, RepoCase
from coverage_intake import setup_case, seal, scoped_grant
from loreactor.batches import export
from loreactor.review import decide, recheck
from review_fixture import approval


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.coverage_gate")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.coverage_gate":
                raise
            self.fail("missing implementation: " + error.name)

    def test_T01_legacy_and_index_only(self):
        book,body = setup_case(self)
        seal(self,book)
        legacy=self.cli("check","--staged","--legacy")
        self.assertEqual(legacy["rule"],"check/2")
        self.assertIn("COVERAGE_REQUIRED",self.errors())
        first=self.api.attach(book,**dict(body,audit=None))
        seal(self,book)
        self.assertIn("COVERAGE_BLOCKED",self.errors())
        self.api.attach(book,**body,supersedes=first["id"])
        export(book)
        self.assertIn("COVERAGE_BLOCKED",self.errors())
        seal(self,book)
        self.assertEqual(self.cli("check","--staged")["rule"],"check/3")

    def errors(self):
        data=self.cli("check","--staged",error="CHECK_FAILED")
        return [p["code"] for p in data["problems"]]

    def test_T02_scoped_decision_and_recheck(self):
        book,body=setup_case(self,warning=True,twice=True)
        first=self.api.attach(book,**body)
        n=len(book.all())
        self.assertEqual(first,self.api.attach(book,**body))
        self.assertEqual(n,len(book.all()))
        self.assertEqual(len(first["conflicts"]),2)
        for count,conflict in enumerate(first["conflicts"]):
            decision=decide(book,**approval(conflict,choice="first"))
            seal(self,book)
            self.assertEqual(self.errors().count("COVERAGE_UNRESOLVED"),2-count)
            recheck(book,decision,verdict="passed",reviewer="fixture",evidence="scope inspected")
            seal(self,book)
            if count==0:
                self.assertEqual(self.errors().count("COVERAGE_UNRESOLVED"),1)
        self.assertEqual(len(self.cli("check","--staged")["coverage"]["resolved"]),2)

    def test_T03_new_intake_blocks_and_keeps_existing_view(self):
        book,body=setup_case(self,warning=True)
        receipt=self.api.attach(book,**body)
        seal(self,book)
        out=self.base/"views"
        out.mkdir()
        page=out/"index.md"
        page.write_bytes(b"unchanged")
        result=self.cli("render","--staged","--output",str(out),error="CHECK_FAILED")
        self.assertEqual(page.read_bytes(),b"unchanged")
        problem=next(p for p in result["problems"] if p["code"]=="COVERAGE_UNRESOLVED")
        self.assertIn("R10",problem["affects"])
        self.assertEqual(len(problem["sources"]),2)
        self.assertTrue(receipt["conflicts"])

    def test_T04_match_commit_and_index_without_db(self):
        book,body=setup_case(self)
        self.api.attach(book,**body)
        seal(self,book)
        stage=self.cli("check","--staged")
        tip=self.commit()
        fresh=self.base/"fresh"
        self.git("clone","-q","--no-local",str(self.repo),str(fresh))
        before=self.git("status","--porcelain",repo=fresh)
        checked=self.cli("check","--ref",tip,repo=fresh)
        self.assertEqual((stage["binding"],stage["coverage"]),(checked["binding"],checked["coverage"]))
        self.assertFalse((fresh/".loreactor/local").exists())
        self.assertEqual(self.git("status","--porcelain",repo=fresh),before)
        self.put("policy.md","changed")
        self.git("add","--","policy.md")
        self.assertIn("SOURCE_CHANGED",self.errors())

    def test_T05_scope_and_reference_warnings(self):
        book,body=setup_case(self,attachment=True)
        self.api.attach(book,**body,grants=[scoped_grant(body)])
        seal(self,book)
        result=self.cli("check","--staged")
        self.assertTrue(result["coverage"]["warnings"])
        self.assertEqual([(r["owner"],r["point"]) for r in result["coverage"]["grants"]],[("R10","global")])
        out=self.base/"view"
        views=self.cli("render","--staged","--output",str(out))
        for name,expected in (("R03","待核准"),("R10","已核准")):
            text=(out/views["pages"][name]).read_text()
            self.assertIn(expected+" · global",text)
            self.assertIn("policy.md",text)
            self.assertIn("待验证",text)
        self.assertIn("reference.bin",(out/views["pending"]).read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
