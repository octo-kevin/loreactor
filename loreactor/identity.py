"""Repository identity and an explicit empty-project marker, independent of branch names."""
from pathlib import Path
import re
import subprocess

from .analysis import require
from .batches import SCHEMA
from .codec import digest, fields, loads, text
from .errors import LoreactorError
from .journal import local_path
from .snapshot import Entry, git, pin

PROJECT = ".loreactor/project.json"
FORMAT = "project/1"


def head(repo):
    try:
        return pin("HEAD",repo)
    except LoreactorError:
        branch = git(repo,"symbolic-ref","--quiet","HEAD",error="HEAD_UNAVAILABLE").decode().strip()
        result = subprocess.run(["git","--no-replace-objects","show-ref","--verify","--quiet",branch],
                                cwd=repo)
        require(branch.startswith("refs/heads/") and result.returncode == 1, "HEAD_UNAVAILABLE")
        return None


def decode_marker(raw):
    try:
        data = loads(raw)
    except LoreactorError as exc:
        raise LoreactorError("INCOMPATIBLE_PROJECT", path=PROJECT) from exc
    require(fields(data,("schema","id","records")) and data["schema"] == FORMAT
            and data["records"] == SCHEMA and text(data["id"]) and re.fullmatch("[a-f0-9]{32}",data["id"]),
            "INCOMPATIBLE_PROJECT", path=PROJECT, expected=[FORMAT,SCHEMA])
    return data["id"]


def marker(repo, commit):
    if not commit:
        return None
    raw = git(repo,"ls-tree","-z",commit,"--",PROJECT)
    if not raw:
        return None
    entry = Entry.parse(raw.rstrip(b"\0"))
    require(entry.mode == "100644" and entry.path == PROJECT,"INCOMPATIBLE_PROJECT",path=PROJECT)
    return decode_marker(git(repo,"cat-file","blob",entry.oid))


def repository_id(repo, commit):
    project = marker(repo,commit)
    if project:
        return project
    if commit:
        return digest(sorted(git(repo,"rev-list","--max-parents=0",commit).decode().split()))
    local = local_path(Path(repo),"project.json")
    require(local.is_file(),"PROJECT_NOT_INITIALIZED",remedy="project init")
    return decode_marker(local.read_bytes())
