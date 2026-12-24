"""Shared helpers of the codebase-intelligence scripts: git access that never writes, the list of repository files, and
the fingerprint that decides whether a map is still fresh. Standard library only.

git runs only through the vendored kernel's ``gitinfo`` session, the neutralised session every skill reads git through:
the repository's own configuration is data, and nothing it names (an fsmonitor, a hook, a filter, a diff driver, a
textconv, a transport) runs. Where that session cannot neutralise the configuration, git does not run, and ``REFUSED``
says why."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
sys.dont_write_bytecode = True  # no compiled code beside the launcher or in _kernel/: the guard hook's pass-through needs none
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.realpath(__file__))
KERNEL = os.path.join(HERE, "_kernel")
if not os.path.isdir(KERNEL):  # run from the source tree, before the kernel is vendored
    KERNEL = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "shared", "kernel")
if not sys.path or sys.path[0] != KERNEL:
    sys.path.insert(0, KERNEL)  # first: this directory holds qa.py, the launcher, which would shadow the kernel package
if "qa" in sys.modules and not hasattr(sys.modules["qa"], "__path__"):
    del sys.modules["qa"]  # the launcher module, not the package

from qa import gitinfo  # noqa: E402
from qa.canonical import bounded_int  # noqa: E402

SKIPPED_DIRS = frozenset({".git", ".qa", ".claude", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", "target", "build",
                          "dist", ".tox", ".gradle", ".idea", ".pytest_cache", ".mypy_cache", "vendor"})
LOCKFILES = frozenset({"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock", "Pipfile.lock", "Cargo.lock",
                       "go.sum", "gradle.lockfile", "composer.lock", "Gemfile.lock"})
LANGUAGES = {".py": "python", ".js": "javascript", ".mjs": "javascript", ".cjs": "javascript", ".jsx": "javascript",
             ".ts": "typescript", ".tsx": "typescript", ".java": "java", ".kt": "kotlin", ".go": "go", ".rs": "rust",
             ".rb": "ruby", ".php": "php", ".cs": "csharp"}
MAX_FILE_BYTES = 1 << 20
PARSE_ERRORS = (SyntaxError, ValueError, RecursionError, MemoryError)  # all that ast and json raise on text they cannot read
MAX_FILES = 20000


def language_of(path: str) -> Optional[str]:
    return LANGUAGES.get(os.path.splitext(path)[1].lower())


HASH_CAP = 32 << 20
_READ_OPTS = ["-c", "core.quotepath=off"]  # paths as they are, not octal-quoted, in the outputs read without -z
REFUSED: List[str] = []  # why git was not run, when the repository's config could not be neutralised


def git(root: Path, args: List[str], binary: bool = False):
    """Output of a read-only git command, or None when git is missing, the directory is not a repository, or it fails. It
    runs only through the kernel's neutralised session; when that session refuses the repository's configuration, git does
    not run and ``REFUSED`` says so."""
    try:
        session = gitinfo.session(Path(root))
        if session is None:
            return None
        done = session.run(_READ_OPTS + list(args))
    except gitinfo.Unavailable as exc:
        REFUSED.append("git was not run: the repository's configuration could not be neutralised%s"
                       % (" (%s)" % exc if str(exc) else ""))
        return None
    if done.returncode != 0:
        return None
    return done.stdout if binary else done.stdout.decode("utf-8", "replace")


def head(root: Path) -> Optional[str]:
    out = git(root, ["rev-parse", "--verify", "HEAD"])
    value = out.strip() if out else ""
    return value if len(value) == 40 and all(c in "0123456789abcdef" for c in value) else None


def excluded(path: str) -> bool:
    return path.split("/", 1)[0] in (".qa", ".claude") or any(p in SKIPPED_DIRS for p in path.split("/")[:-1])


def _listing(root: Path):
    root = Path(root)
    listed = git(root, ["ls-files", "-z", "--cached", "--others", "--exclude-standard"], binary=True)
    if listed is not None:
        names = [os.fsdecode(n) for n in listed.split(b"\0") if n]
    else:
        names = []
        for here, dirs, found in os.walk(str(root)):
            dirs[:] = sorted(d for d in dirs if d not in SKIPPED_DIRS and not os.path.islink(os.path.join(here, d)))
            rel = os.path.relpath(here, str(root))
            names += [os.path.normpath(os.path.join(rel, f)).replace(os.sep, "/") for f in found]
    keep: List[str] = []
    bad: List[str] = []
    for name in sorted(set(names)):
        try:
            name.encode("utf-8")
        except UnicodeEncodeError:
            if not excluded(name):
                bad.append(name)
            continue
        if not excluded(name) and _lstat(root, name) is not None:
            keep.append(name)
    return keep[:MAX_FILES], bad


def files(root: Path) -> List[str]:
    """Sorted POSIX paths of the regular files of the repository: tracked plus untracked and not ignored when it is a git
    repository, else every file below ``root``. Never ``.qa/``, ``.claude/`` or dependency and build trees, symlinks, or
    names that are not valid UTF-8 (see ``undecodable``)."""
    return _listing(root)[0]


def undecodable(root: Path) -> List[str]:
    """The names of repository files that are not valid UTF-8, with ``\\x`` escapes for the bad bytes: no script reads them."""
    return [os.fsencode(n).decode("ascii", "backslashreplace") for n in _listing(root)[1]]


def _lstat(root: Path, rel: str, limit: Optional[int] = None):
    """The ``lstat`` of a regular file that lies inside ``root`` (no symlink in the way), else None."""
    try:
        full = os.path.join(str(root), rel)
        info = os.lstat(full)
        if not stat.S_ISREG(info.st_mode) or (limit is not None and info.st_size > limit):
            return None
        if os.path.realpath(full) != os.path.join(os.path.realpath(str(root)), os.path.normpath(rel)):
            return None
        return info
    except (OSError, ValueError):
        return None


def read_text(root: Path, rel: str, limit: int = MAX_FILE_BYTES) -> Optional[str]:
    """The text of a regular file inside ``root`` (never a symlink or a special file), or None for a binary, an oversized
    or an unreadable one."""
    if _lstat(root, rel, limit) is None:
        return None
    try:
        with open(os.path.join(str(root), rel), "rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return None
    if len(data) > limit or b"\0" in data:
        return None
    return data.decode("utf-8", "replace")


def read_manifest(root: Path, rel: str, limitations: List[str]) -> Any:
    """The JSON of a ``package.json``, or None with the file and why it says nothing added to ``limitations``."""
    text = read_text(root, rel)
    if text is None:
        limitations.append("%s: not read (binary or larger than %d bytes)" % (rel, MAX_FILE_BYTES))
        return None
    try:
        return json.loads(text, parse_int=bounded_int)
    except PARSE_ERRORS as exc:
        limitations.append("%s: not parsed (%s)" % (rel, type(exc).__name__))
        return None


def _changed(root: Path) -> Optional[List[str]]:
    out = git(root, ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignore-submodules=all"], binary=True)
    if out is None:
        return None
    fields = [os.fsdecode(f) for f in out.split(b"\0") if f]
    paths: List[str] = []
    skip = False
    for field in fields:
        if skip:  # the origin of a rename or copy
            skip = False
            continue
        code, path = field[:2], field[3:]
        if "R" in code or "C" in code:
            skip = True
        if not excluded(path):
            paths.append(path)
    return sorted(set(paths))


def _fingerprint(root: Path, name: str) -> bytes:
    """What stands for one changed path in the tree fingerprint, without ever following a link or reading a special file:
    the digest of a regular file's content, the target string of a symlink, else a marker of its type and size."""
    full = os.path.join(str(root), name)
    try:
        info = os.lstat(full)
    except (OSError, ValueError):
        return b"missing"
    if stat.S_ISLNK(info.st_mode):
        try:
            return b"link:" + hashlib.sha256(os.fsencode(os.readlink(full))).digest()
        except OSError:
            return b"link:unreadable"
    if not stat.S_ISREG(info.st_mode):
        return b"special:%o" % stat.S_IFMT(info.st_mode)
    if info.st_size > HASH_CAP:
        return b"large:%d" % info.st_size
    if _lstat(root, name) is None:
        return b"outside"
    try:
        digest = hashlib.sha256()
        with open(full, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        return digest.digest()
    except OSError:
        return b"missing"


def tree_state(root: Path) -> Dict[str, object]:
    """``{"commit", "dirty", "tree"}``: the commit (None outside git), whether the working tree differs from it (outside
    ``.qa/`` and ``.claude/``), and a ``sha256:`` fingerprint of the commit plus the content of every changed file. Without
    git the fingerprint covers every file."""
    root = Path(root)
    commit = head(root)
    changed = _changed(root) if commit else None
    digest = hashlib.sha256()
    digest.update(("commit:%s\n" % commit).encode())
    names = changed if changed is not None else files(root)
    for name in names:
        digest.update(b"%s\0" % os.fsencode(name))
        digest.update(_fingerprint(root, name))
    return {"commit": commit, "dirty": bool(changed) if changed is not None else False, "tree": "sha256:" + digest.hexdigest()}
