"""A reviewed local replacement is a recorded input. Business approval still requires review."""

from pathlib import Path
import runpy
import unittest

fixture = runpy.run_path(str(Path(__file__).with_name("M5-06.py")))
from loreactor import ci
from loreactor.work_cli import ACTIONS

AT = fixture["AT"]
SOURCE = "tools/example.py"


class Update(unittest.TestCase):
    def begin(self, path=SOURCE):
        self.path = path
        self.c = c = fixture["Contract"]()
        self.addCleanup(c.doCleanups)
        c.setUp()
        self.before = c.stage(path, "DAYS = 7\n")
        c.cli("work","collect",data=dict(op="original-ref",origin="repo",locator=path,
              context="first registration",purpose="reference",at=AT,version=self.before,
              requirements=["R51"],expect=c.read("work","resume")["version"]))
        c.commit_checked(c.seal())
        self.analyze(c.start,"old")
        self.parent = c.commit_checked(c.seal())
        self.after = c.stage(path,"DAYS = 14\n")
        self.request = dict(op="update",parent=self.parent,path=path,before=self.before,after=self.after,
                            expect=c.read("work","resume")["version"],actor="reviewer",at=AT,
                            proof="Reviewed the exact two files. Defer any business conclusion.")
        return c

    def analyze(self,base,key):
        c = self.c
        scan = c.read("legacy","scan",base)
        item, = [i for i in scan["items"] if i["new"] and i["new"]["path"]==self.path]
        ref = dict(before=base,key=item["key"],at=AT)
        material = c.cli("legacy","capture",data=dict(ref,expect=scan["version"],
                         requirements=["R51"],purpose="reference"))
        version = material["version"]
        for n,part in enumerate(item["fragments"]):
            info = c.cli("work","learn",data=dict(op=key+"-part-"+str(n),use=material["use"],at=AT,
                         expect=version,claim="implementation under test",position=self.path,
                         fragment=part["id"],conditions="this revision only"))
            version = info["version"]
        c.cli("legacy","review",data=dict(ref,expect=version,actor="reviewer",mode="retain",
              proof="Record behavior. The project requirement is decided separately.",decisions=[]))

    def review(self):
        self.assertTrue("review-update" in ACTIONS,"cannot review a tracked staged change")
        return self.c.cli("work","review-update",data=self.request)

    def blocked(self,*args):
        result = self.c.read("inspect-tree","--staged",*self.c.policy,*args,
                             error="TREE_CHECK_FAILED")["report"]
        return result["tree_check"]["problems"]

    def test_T01_same_path_is_reviewed_against_exact_staged_bytes(self):
        c = self.begin()
        self.assertEqual({p["code"] for p in self.blocked()},{"STALE_MATERIAL","UNREVIEWED_MATERIAL"})
        c.cli("work","collect",data=dict(op="wrong",origin="repo",locator=self.path,context="old",
              purpose="reference",at=AT,version=self.after,expect=self.request["expect"]),error="SOURCE_CHANGED")
        c.put(self.path,"DAYS = 99\n")
        self.assertEqual(self.review()["status"],"pending_review")
        batch = c.seal()
        self.assertEqual(c.inspect(*batch)["pending_updates"],[self.path])
        current = c.commit_checked(batch)
        self.assertEqual(c.git("rev-parse",current+":"+self.path),self.after)
        self.assertEqual((c.repo/self.path).read_text(),"DAYS = 99\n")

    def test_T02_unbound_or_outdated_reviews_cannot_be_issued(self):
        c = self.begin()
        self.assertTrue("review-update" in ACTIONS,"replacement proof has no validation path")
        for k,value,code in (("actor","","INVALID_UPDATE"),("proof"," ","INVALID_UPDATE"),
                             ("parent",c.start,"STALE_UPDATE"),("path","other","INVALID_UPDATE_PAIR"),
                             ("before",self.after,"INVALID_UPDATE_PAIR"),("after",self.before,"INVALID_UPDATE_PAIR")):
            with self.subTest(field=k):
                c.cli("work","review-update",data=dict(self.request,**{k:value}),error=code)
        self.assertEqual(c.read("work","resume")["version"],self.request["expect"])
        self.blocked()
        c.git("restore","--staged","--worktree","--",self.path)
        c.stage("tools/new.py","DAYS = 7\n")
        c.cli("work","review-update",data=dict(self.request,path="tools/new.py"),error="INVALID_UPDATE_PAIR")

    def test_T03_authorization_cannot_outlive_the_pair_or_cover_other_actions(self):
        c = self.begin("docs/example.py")
        self.review()
        batch = c.seal()
        self.blocked()
        c.inspect(*batch)
        c.stage(self.path,"DAYS = 30\n")
        self.assertTrue(self.blocked(*batch))
        c.git("restore","--staged","--worktree","--",self.path)
        self.assertTrue(self.blocked(*batch))
        (c.repo/self.path).unlink()
        (c.repo/self.path).symlink_to("external")
        c.git("add","--",self.path)
        self.assertTrue(self.blocked(*batch))
        c.git("restore","--staged","--worktree","--",self.path)
        c.stage(self.path,"DAYS = 14\n")
        c.stage("docs/unrelated.txt","a second source\n")
        self.assertTrue(self.blocked(*batch))
        c.git("restore","--staged","--","docs/unrelated.txt")
        c.inspect(*batch)
        c.git("commit","--only","--allow-empty","-qm","test-advance the local receiver")
        self.assertTrue(self.blocked(*batch))

    def test_T04_local_review_does_not_publish_or_release_a_later_commit(self):
        c = self.begin()
        self.review()
        held = c.commit_checked(c.seal())
        def check(ref):
            result = ci.check_commit(c.repo,repository="offline/example",base=c.start,
                                     commit=ref,watch=["docs"])
            self.assertTrue(ci.valid(result))
            return result
        blocked = check(held)
        self.assertNotEqual(blocked["status"],"passed")
        self.assertIn("UPDATE_REVIEW_REQUIRED",[p["code"] for p in blocked["problems"]])
        self.assertFalse(c.read("query","snapshot","--ref",held)["healthy"])
        self.assertTrue(self.blocked())
        self.analyze(self.parent,"new")
        final = c.commit_checked(c.seal())
        self.assertEqual(check(final)["status"],"passed")
        cold = c.base/"cold"
        c.git("clone","-q","--no-local",str(c.repo),str(cold))
        self.assertFalse((cold/".loreactor/local").exists())
        self.assertTrue(c.cli("query","snapshot","--ref",final,repo=cold)["healthy"])
        self.assertTrue(c.cli("inspect-tree","--ref",final,*c.policy,repo=cold)["passed"])
        self.assertFalse(c.cli("query","snapshot","--ref",held,repo=cold)["healthy"])


if __name__=="__main__":
    unittest.main(verbosity=2)
