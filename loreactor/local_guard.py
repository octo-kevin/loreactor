"""Worktree-only safety metadata. Never infer unsaved work from an empty replacement DB."""
from contextlib import closing
from hashlib import sha256
import sqlite3
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile

from .codec import canonical, digest, loads
from .errors import LoreactorError
from .snapshot import git

_PENDING = """SELECT op_id,raw FROM operations o LEFT JOIN exports e USING(batch)
                               WHERE o.batch IS NULL OR e.state IN ('sealed','reserved')"""


def ignored(root):
    # Include SQLite auxiliaries and the temporary name used for atomic metadata writes.
    names = ["journal.sqlite3"+suffix for suffix in ("","-journal","-wal","-shm")]
    paths = [".loreactor/local/"+p for p in [*names,"pending.json","guard-tmp"]]
    seen = subprocess.run(["git","check-ignore","--stdin","-z"],cwd=root,
                          input=("\0".join(paths)+"\0").encode(),capture_output=True)
    if seen.returncode or set(seen.stdout.decode().split("\0")) - {""} != set(paths):
        raise LoreactorError("LOCAL_NOT_IGNORED",path=".loreactor/local",
                             remedy="protect the entire local directory and remove it from the index")


def _file(root):
    from .journal import local_path
    return local_path(root,"local","pending.json")


def read(root):
    path = _file(root)
    if not path.exists():
        return {}
    try:
        data = loads(path.read_bytes())
        if isinstance(data,dict) and all(isinstance(v,dict) and set(v)=={"owner","digest"}
                                         and isinstance(v["digest"],str) and len(v["digest"])==64
                                         and isinstance(v["owner"],dict)
                                         for v in data.values()):
            return data
    except (OSError,LoreactorError):
        pass
    raise LoreactorError("LOCAL_GUARD_DAMAGED",path=str(path))


def require_index(root, db_path):
    expected = read(root)
    present = db_path.is_file()
    if db_path.is_symlink():
        raise LoreactorError("UNSAFE_PATH")
    if db_path.exists() and (not present or db_path.stat().st_size == 0):
        raise LoreactorError("INDEX_UNREADABLE",path=str(db_path))
    if not expected:
        return
    if present:
        try:
            with closing(sqlite3.connect(db_path.as_uri()+"?mode=ro",uri=True)) as db:
                for key,raw in db.execute(_PENDING):
                    if key in expected and sha256(raw).hexdigest() == expected[key]["digest"]:
                        del expected[key]
        except (sqlite3.Error, TypeError) as exc:
            raise LoreactorError("INDEX_UNREADABLE",path=str(db_path)) from exc
    if expected:
        from .restore import inspect_ref
        try:
            committed = inspect_ref("HEAD",root)["operations"]
        except LoreactorError:
            committed = {}
        lost = sorted(k for k,pin in expected.items()
                      if k not in committed or digest(committed[k]) != pin["digest"])
        if lost:
            code = "LOCAL_INDEX_INCOMPLETE" if present else "LOCAL_INDEX_MISSING"
            raise LoreactorError(code,path=str(db_path),operations=lost,
                                 remedy="recover the original worktree index before resuming")


def owner(root, branch=None):
    from .journal import local_path
    marker = local_path(root,"project.json")
    project = sha256(marker.read_bytes()).hexdigest() if marker.is_file() else None
    tree = git(root,"rev-parse","--absolute-git-dir").strip()
    try:
        ref = ("refs/heads/" + branch if branch else
               os.fsdecode(git(root,"symbolic-ref","--quiet","HEAD").strip()))
    except LoreactorError:
        ref = None
    token = None
    if ref:
        path = Path(os.fsdecode(git(root,"rev-parse","--git-path","logs/"+ref).strip()))
        path = root / path
        # A renamed branch retains its own log. A new ref of the old name must not claim it.
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as stream:
                info = os.fstat(stream.fileno())
                token = digest([info.st_dev,info.st_ino,sha256(stream.readline()).hexdigest()])
    return dict(tree=sha256(tree).hexdigest(), project=project, log=token)


def matches(row, pin, current):
    if not pin:
        # Pre-guard operations are still scoped by their stored branch and ancestry.
        return True
    prior = pin["owner"]
    return (digest(row)==pin["digest"] and prior.get("tree")==current["tree"]
            and prior.get("project")==current["project"]
            and (prior.get("log")==current["log"] or (not row["head"] and not prior.get("log"))))


def track(root, db):
    """Persist before committing SQLite. A failed commit can leave a conservative warning."""
    current = read(root)
    latest = {}
    stamp = None
    for key,raw in db.execute(_PENDING):
        if key in current:
            latest[key] = current[key]
        else:
            stamp = stamp or owner(root)
            latest[key] = dict(digest=sha256(raw).hexdigest(),owner=stamp)
    if current == latest:
        return
    path = _file(root)
    with NamedTemporaryFile(dir=path.parent,prefix="guard-",delete=False) as out:
        out.write(canonical(latest)+b"\n")
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name,path)
