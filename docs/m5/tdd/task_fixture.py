"""Offline plan and specification setup. Does not execute tests from another task."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "m1/tdd"))
from support import RepoCase
from loreactor.planning import plan, review_plan
from loreactor.specification import spec
from loreactor.workspace import Workspace, event


def time_at(minute):
    return f"2026-12-27T18:{minute:02d}:00+08:00"


class TaskCase(RepoCase):
    def setUp(self):
        super().setUp()
        self.put("original.md", "7 days\n")
        self.commit()
        self.work = Workspace(self.repo)
        revision = event("r", "revision", dict(id="R01", scope="web", target="R01",
                                   status="confirmed", rules=["7 days"], criteria=["period"]))
        self.work.append([revision], expect=self.version())

    def version(self):
        return self.work.frame()["version"]

    def approved(self, keys=("a",), *, name="p", external=None):
        upstream = {k: ["item"] for k in (external or {})}
        tasks = []
        for key in keys:
            tasks.append(dict(id=key, stage="build", goal="Set the period", allow=["web.json"],
                              keep=["shared.json unchanged"], inputs=upstream, human=False, outputs=["item"],
                              criteria=[dict(id="R01", scope="web", revision="r", criterion="period")]))
            upstream = {key: ["item"]}
        page = plan(self.work, dict(expect=self.version(), op=name, batch=name+"-batch", tasks=tasks,
                    external=external or {}, milestones=[dict(id="build", goal="Configure time",
                    excludes=["deploy"], entry=[keys[0]], exit=[keys[-1]], outputs=["item"])]))
        review_plan(self.work, dict(expect=self.version(), op=name+"-approval", plan=name,
                    plan_version=page["plan_version"], approve=list(keys), rework=[], actor="owner",
                    reply="Apply to web only", at=time_at(0)))
        return page

    def declared(self, key="a", name="p", **links):
        return spec(self.work, dict(plan=name, task=key, outputs={"item": "selected period"}, links=links,
            red_green=[dict(id="T01", red="interval wrong", green="same as approved")],
            acceptance=[dict(id="A01", condition="period matches")]))["markdown"]

    def request(self, key="a", op="prep", plan="p", minute=1):
        return dict(op=op, plan=plan, task=key, expect=self.version(), at=time_at(minute),
                    path=f"specs/{key}.md")
