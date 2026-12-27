"""M4-12 offline behavior checks."""

import importlib
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import ROOT, RepoCase
from loreactor.workspace import Workspace, event
from loreactor.query_snapshot import snapshot
from loreactor.errors import LoreactorError
from datetime import datetime, timezone
from unittest.mock import patch
from loreactor import cross
from loreactor.ci import check_commit
from loreactor.codec import canonical, loads


class Contract(RepoCase):
    def setUp(self):
        super().setUp()
        try:
            self.api = importlib.import_module("loreactor.team_view")
        except ModuleNotFoundError as error:
            if error.name != "loreactor.team_view":
                raise
            self.fail("missing implementation: " + error.name)

        self.put("spec.md", "sample\n")
        self.commit()
        self.work = Workspace(self.repo)

        self.policy=cross.directory(self.repo)
        self.policy.mkdir(exist_ok=True)
        self.config=dict(schema="cross/1",parent="refs/heads/"+self.branch,
                         repository="sample/handbook",checks=[])
        self.set_policy()

    def set_policy(self):
        (self.policy/"checks.json").write_bytes(canonical(self.config))

    def rev(self,key,value,scope="web",prior=None,owner="R7",status="confirmed"):
        source={"path":"spec.md","version":self.git("rev-parse","HEAD:spec.md"),
                "commit":self.git("rev-parse","HEAD")}
        return event(key,"revision",dict(id=owner,scope=scope,target="period",status=status,
                     rules=[value],criteria=["range","copy"],supersedes=[prior] if prior else []),
                     sources=[source],baseline=prior)

    def append(self,*rows,commit=True):
        self.work.append(rows,expect=self.work.frame()["version"],seal=commit)
        if commit:
            return self.commit()

    def build(self,**args):
        return self.api.rebuild(self.repo,**args)

    def page(self,report,scope="web",owner="R7"):
        page,=[p for p in report["view"]["pages"] if p["id"]==owner and p["scope"]==scope]
        return page

    def test_T01_independent_changes_have_two_origins_in_both_parent_orders(self):
        start=self.append(self.rev("w0","30"),self.rev("m0","30","mobile"))
        self.git("checkout","-q","-b",self.branch_name("mobile"))
        mobile=self.append(self.rev("m1","14","mobile","m0"),
                           self.rev("trial","88","mobile","m1",status="proposed"))
        self.git("checkout","-q",self.branch)
        web=self.append(self.rev("w1","7",prior="w0"))
        self.git("merge","-q","--no-ff","-m","test-combine independent samples",mobile)
        result=self.build(publish=True)
        self.assertTrue(result["published"])
        for area,ref,value in (("web","w1","7"),("mobile","m1","14")):
            page=self.page(result,area)
            self.assertEqual(page["status"],"current")
            fact,=page["facts"]
            self.assertEqual((fact["ref"],fact["rules"]),(ref,[value]))
            self.assertEqual(fact["origin"]["sources"][0]["commit"],start)
        self.assertIn("trial",[p["op"] for p in self.page(result,"mobile")["candidates"]])
        reverse=self.git("commit-tree",self.git("rev-parse","HEAD^{tree}"),"-p",mobile,"-p",web,
                         "-m","test-exchange receiving side in a sample")
        self.git("branch",self.branch_name("reverse"),reverse)
        self.config["parent"]="refs/heads/"+self.branch_name("reverse")
        self.set_policy()
        other=self.build()
        for area in ("web","mobile"):
            a,b=self.page(result,area),self.page(other,area)
            for name in ("facts","tasks","candidates","status"):
                self.assertEqual(a[name],b[name])

    def test_T02_dispute_keep_common_and_publish_only_unaffected_scope(self):
        old=self.append(self.rev("base","30"),self.rev("m0","30","mobile"))
        self.build(publish=True)
        self.append(self.rev("one","7",prior="base"),self.rev("two","10",prior="base"),
                    self.rev("v1","91",owner="Other"),self.rev("v2","92",owner="Other"),
                    self.rev("m1","14","mobile","m0"))
        view=self.build(publish=True)
        self.assertTrue(view["published"])
        held=self.page(view)
        self.assertEqual((held["status"],held["selected"]),("held",old))
        self.assertEqual([v["ref"] for v in held["facts"]],["base"])
        self.assertTrue(held["reasons"])
        self.assertEqual(held["disputes"][0]["heads"],["one","two"])
        self.assertFalse(held["allowed"]["publish"])
        unknown=self.page(view,owner="Other")
        self.assertEqual((unknown["status"],unknown["facts"]),("gap",[]))
        self.assertEqual(self.page(view,"mobile")["facts"][0]["rules"],["14"])

    def test_T02_abort_between_render_and_publication(self):
        base=self.append(self.rev("base","30"))
        old=self.build(publish=True)
        dest=Path(old["path"])
        raw=dest.read_bytes()
        files=list(dest.parent.iterdir())
        self.append(self.rev("new","7",prior="base"))
        with patch.object(self.api.os,"replace",side_effect=OSError):
            with self.assertRaises(OSError):
                self.build(publish=True)
        self.assertEqual(dest.read_bytes(),raw)
        self.assertEqual(list(dest.parent.iterdir()),files)
        render=self.api.reading
        def change(data):
            output=render(data)
            self.config["repository"]="other/handbook"
            self.set_policy()
            return output
        with patch.object(self.api,"reading",side_effect=change):
            with self.assertRaises(LoreactorError):
                self.build(publish=True)
        self.assertEqual(dest.read_bytes(),raw)
        self.assertEqual(list(dest.parent.iterdir()),files)
        self.assertEqual(loads(raw)["view"]["commit"],base)

    def test_T03_clean_clone_recreates_index_and_missing_proof_without_sources(self):
        src=self.append(self.rev("rule","7"),
             event("T1","task",dict(id="R7",target="display",scope="web",depends=["rule"],
                   boundary={"keep":["config"]}),refs=["rule"]),
             event("proof","evidence",dict(id="R7",scope="web",revision="rule",criterion="range",
                   proof="report#range",status="verified"),refs=["rule"]))
        first=self.build(publish=True)
        self.assertIn("copy",first["reading"])
        card=self.page(first)
        self.assertEqual(card["facts"][0]["missing"],["copy"])
        self.assertIn("T1",[t["op"] for t in card["tasks"]])
        self.assertEqual(first["digest"],self.build(publish=True)["digest"])
        self.assertFalse(self.git("status","--porcelain"))
        clone=self.base/"other"
        self.git("clone","-q","--no-local",str(self.repo),str(clone))
        location=cross.directory(clone)
        location.mkdir()
        (location/"checks.json").write_bytes(canonical(self.config))
        snap=snapshot(clone,ref=src)
        second=self.cli("team-view","--publish",repo=clone)
        self.assertEqual(second["view"],first["view"])
        self.assertEqual(Path(second["path"]).read_bytes(),Path(first["path"]).read_bytes())
        self.assertEqual(snap,snapshot(clone,ref=src))
        self.assertFalse(self.git("status","--porcelain",repo=clone))
        self.assertFalse((clone/".loreactor/local/journal.sqlite3").exists())
        self.assertEqual(len(self.cli("project","open",repo=clone)["visible"]),3)
        self.assertEqual(self.cli("team-view",repo=clone)["digest"],first["digest"])
        self.cli("team-view","--rule","team/unknown",repo=clone,error="UNSUPPORTED_TEAM_RULE")

    def test_T04_branch_local_and_reprocessing_do_not_rewrite_a_team_fact(self):
        old=self.append(self.rev("approved","30"))
        self.append(event("next","proposal",dict(id="R7",scope="web",status="proposed",target="period",
                    rule="skill/2",after={"rules":["12"]}),refs=["approved"]))
        topic=self.base/"topic"
        self.git("worktree","add","-qb",self.branch_name("topic"),str(topic))
        self.append(self.rev("local","7",prior="approved"),commit=False)
        official=self.build(publish=True)
        same=self.cli("team-view","--publish",repo=topic)
        self.assertNotEqual(same["path"],official["path"])
        self.assertEqual(same["digest"],official["digest"])
        self.assertNotIn('"local"',canonical(official["view"]).decode())
        page=self.page(official)
        self.assertEqual([f["ref"] for f in page["facts"]],["approved"])
        option,=page["candidates"]
        self.assertEqual((option["op"],option["after"],option["rule"]),("next",{"rules":["12"]},"skill/2"))
        self.assertEqual(self.page(self.build(ref=old))["candidates"],[])
        self.cli("team-view","--ref",old,"--publish",error="NOT_RECEIVING_TIP")
        self.assertEqual(self.cli("query","preview","R7")["current"][0]["ref"],"local")

    def test_T02_failed_ci_cannot_replace_last_trusted_or_use_unrelated_commit(self):
        baseline=self.git("rev-parse","HEAD")
        old=self.append(self.rev("base","30"))
        initial=check_commit(self.repo,repository=self.config["repository"],commit=old,name="knowledge",base=baseline)
        self.assertEqual(initial["status"],"passed")
        self.config.update(checks=[dict(name="knowledge",rule=initial["rule"],max_age=300)])
        self.set_policy()
        ok={k:initial[k] for k in ("project","rule","name","commit","repository")}
        ok.update(status="passed",observed_at=datetime.now(timezone.utc).isoformat(),run="11",report=initial)
        def check(rows):
            (self.policy/"status.json").write_bytes(canonical(dict(schema="observations/1",runs=rows)))
        check([ok])
        first=self.build(publish=True)
        path=Path(first["path"])
        raw=path.read_bytes()
        failed=self.append(self.rev("new","14",prior="base"))
        waiting={k:v for k,v in dict(ok,status="pending",commit=failed,run="12").items() if k!="report"}
        for state in ("failed","pending","cancelled","unavailable"):
            check([ok,dict(waiting,status=state)])
            view=self.build(publish=True)
            self.assertFalse(view["published"])
            self.assertEqual(path.read_bytes(),raw)
            self.assertEqual(self.page(view)["selected"],old)
            self.assertEqual(self.page(view)["facts"][0]["ref"],"base")
            self.assertEqual(self.page(view)["status"],"held")
        check([waiting])
        self.assertFalse(self.build(publish=True)["published"])
        self.assertEqual(path.read_bytes(),raw)
        self.cli("team-view","--publish",error="TEAM_VIEW_RESTRICTED")
        next_report=check_commit(self.repo,repository=self.config["repository"],commit=failed,name="knowledge",base=baseline)
        check([dict(ok,commit=failed,run="13",report=next_report)])
        unlocked=self.build(publish=True)
        self.assertTrue(unlocked["published"])
        self.assertEqual(self.page(unlocked)["facts"][0]["ref"],"new")
        self.assertNotEqual(path.read_bytes(),raw)

    def test_T03_snapshot_is_shared_within_one_build_only(self):
        self.append(self.rev("base","30"),self.rev("independent","8",owner="R8"))
        with patch.object(cross,"snapshot",wraps=snapshot) as received:
            result=self.build(publish=True)
            self.assertLessEqual(received.call_count,1)
        self.assertEqual(len(result["view"]["pages"]),2)
        self.append(self.rev("correction","9",prior="base"))
        self.assertEqual(self.page(self.build())["facts"][0]["rules"],["9"])

    def test_T04_retire_and_read_history_without_reactivating_the_old_fact(self):
        old=self.append(self.rev("base","30"))
        self.build(publish=True)
        self.append(self.rev("end","30",prior="base",status="retired"))
        current=self.page(self.build())
        self.assertEqual(current["status"],"retired")
        self.assertEqual(current["retired"],["end"])
        self.assertEqual(current["facts"],[])
        self.assertFalse(current["allowed"]["implement"])
        self.assertEqual(self.page(self.build(ref=old))["facts"][0]["rules"],["30"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
