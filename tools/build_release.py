"""Builds the release archives of one commit: a zip per released skill and ``SHA256SUMS``, their checksum list.

Usage: python3 -I tools/build_release.py --commit REV --out DIR [--root REPO]

Everything comes from the git objects of ``REV``, never from the working tree. A skill is released unless its
``metadata.maturity`` is ``held-back``. Its archive, ``<skill>-<version>.zip``, holds one folder named after the skill, with every
file of ``skills/<skill>/`` except ``evals/``, and the repository's ``LICENSE`` unless the skill has its own. The version is the
one all entries of the commit's marketplace share.

The same commit gives the same bytes on every machine and Python: members are sorted and stored uncompressed, with one fixed
date and the mode git records (0755 or 0644). The files are read with ``git ls-tree`` and ``git cat-file``, because ``git
archive`` applies attributes that a clone can set for itself. No git configuration but the repository's own is read, and git
starts no fetch.

Refused before anything is written: in a released skill, a link, a submodule, compiled code, a name with a character other than
ASCII letters, digits, ``.``, ``_`` and ``-``, and the names ``.``, ``..`` and ``.git``; two names, in one archive or of two
skills, that are equal without regard to case; a name that is both a file and a folder; and an output directory that already
holds a file this would write. Names that Windows reserves, or that end in a dot, are not refused.

An archive never replaces a file. The last step renames the finished list to ``SHA256SUMS``, so that name appears only when every
archive is complete; the rename would replace a ``SHA256SUMS`` that another process made during the build. Nothing is deleted, so
a build that failed half way needs a new output directory.

Prints one JSON object: ``ok``, ``commit``, ``version``, ``files`` (each archive with its skill, size and sha256) and
``held_back``; or ``ok: false`` with ``error`` and ``detail``. Exit 0 built, 2 usage, 3 refused.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Dict, List, NamedTuple, Set, Tuple

# ``-I`` ignores PYTHONPATH: use the kernel of the repository this script belongs to, whichever root it reads.
REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "shared" / "kernel"))

from qa import catalog  # noqa: E402

MARKETPLACE = ".claude-plugin/marketplace.json"
LICENCE = "LICENSE"
SUMS = "SHA256SUMS"
PARTIAL = SUMS + ".partial"
RELEASED, HELD_BACK = ("experimental", "stable"), "held-back"
MODES = {"100644": 0o100644, "100755": 0o100755}    # the regular files of a git tree, as zip members record them
DATE = (1980, 1, 1, 0, 0, 0)    # the earliest a zip can hold
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?")
PLAIN = re.compile(r"[A-Za-z0-9._-]+")
COMMIT = re.compile(r"[0-9a-f]{40,64}")
TIMEOUT = 300


class Refused(Exception):
    def __init__(self, error: str, detail: str, code: int = 3) -> None:
        super().__init__(detail)
        self.error, self.detail, self.code = error, detail, code


class Entry(NamedTuple):
    mode: str
    blob: str


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise Refused("usage", message, 2)


# --------------------------------------------------------------------------- the commit

def git(root: Path, *args: str, stdin: bytes = b"") -> "subprocess.CompletedProcess[bytes]":
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1",
               GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0")
    try:
        return subprocess.run(["git", "-C", str(root)] + list(args), env=env, input=stdin, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=TIMEOUT)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise Refused("git_failed", "git %s could not run: %s" % (args[0], type(exc).__name__))


def resolve(root: Path, rev: str) -> str:
    if rev.startswith("-"):
        raise Refused("usage", "--commit takes a revision, not an option", 2)
    opened = git(root, "rev-parse", "--git-dir")
    if opened.returncode != 0:    # no repository, one that belongs to another user, or a damaged configuration: git says which
        said = opened.stderr.decode("utf-8", "replace").strip().split("\n")[0]
        raise Refused("unreadable_repository", "git does not read %s as a repository: %s" % (root, said))
    found = git(root, "rev-parse", "--verify", "--quiet", rev + "^{commit}")
    commit = found.stdout.decode("ascii", "replace").strip()
    if found.returncode != 0 or not COMMIT.fullmatch(commit):    # a negated revision resolves to ``^<commit>``
        raise Refused("unknown_commit", "%r names no commit of %s" % (rev, root))
    return commit


def listing(root: Path, commit: str) -> Dict[str, Entry]:
    done = git(root, "ls-tree", "-r", "-z", "--full-tree", commit, "--", "skills", LICENCE, MARKETPLACE)
    if done.returncode != 0:
        raise Refused("git_failed", "git ls-tree failed for %s" % commit)
    entries = {}
    for line in done.stdout.decode("utf-8", "backslashreplace").split("\0"):
        if line:
            fields, path = line.split("\t", 1)
            entries[path] = Entry(fields.split(" ")[0], fields.split(" ")[2])
    return entries


def contents(root: Path, blobs: Set[str]) -> Dict[str, bytes]:
    """The bytes of each blob, as stored: no filter, conversion or attribute applies."""
    wanted = sorted(blobs)
    out = git(root, "cat-file", "--batch", stdin="".join(b + "\n" for b in wanted).encode("ascii")).stdout
    found, at = {}, 0
    for blob in wanted:
        end = out.find(b"\n", at)
        header = out[at:end].decode("ascii", "replace").split(" ")
        if end < 0 or len(header) != 3 or header[:2] != [blob, "blob"]:
            raise Refused("git_failed", "the repository does not hold object %s" % blob)
        size = int(header[2])
        found[blob], at = out[end + 1:end + 1 + size], end + 1 + size + 1
        if len(found[blob]) != size:
            raise Refused("git_failed", "git cat-file stopped inside object %s" % blob)
    return found


# --------------------------------------------------------------------------- what is released

def release_version(data: bytes) -> str:
    try:
        versions = [entry["version"] for entry in json.loads(data.decode("utf-8"))["plugins"]]
    except (ValueError, KeyError, TypeError, RecursionError):
        raise Refused("bad_version", "%s is not JSON that gives every entry a version" % MARKETPLACE)
    if not versions or any(not isinstance(v, str) for v in versions):
        raise Refused("bad_version", "%s has no entry, or one whose version is not text" % MARKETPLACE)
    if len(set(versions)) != 1:
        raise Refused("bad_version", "the entries of %s do not share one version: %s" % (MARKETPLACE, json.dumps(versions)))
    if not VERSION.fullmatch(versions[0]):
        raise Refused("bad_version", "%s is not a version" % json.dumps(versions[0]))
    return versions[0]


def skill_folders(entries: Dict[str, Entry]) -> Dict[str, Dict[str, Entry]]:
    """``{skill: {path inside its folder: entry}}``, without ``evals/``. A plain file directly in ``skills/`` is in no skill."""
    if "skills" in entries:
        raise Refused("not_a_folder", "the commit's skills is a file, a link or a submodule")
    skills: Dict[str, Dict[str, Entry]] = {}
    for path, entry in entries.items():
        parts = path.split("/", 2)
        if parts[0] != "skills" or (len(parts) == 2 and entry.mode in MODES):
            continue
        if len(parts) == 2:
            raise Refused("not_a_regular_file", "%s is a link or a submodule" % path)
        held = skills.setdefault(parts[1], {})
        if not parts[2].startswith("evals/"):
            held[parts[2]] = entry
    return skills


def maturity(skill: str, text: bytes) -> str:
    metadata = (catalog.parse_frontmatter(text.decode("utf-8", "replace")) or {}).get("metadata")
    value = metadata.get("maturity") if isinstance(metadata, dict) else None
    if value != HELD_BACK and value not in RELEASED:
        raise Refused("bad_skill", "skills/%s/SKILL.md has no known metadata.maturity" % skill)
    return str(value)


def check_paths(skill: str, files: Dict[str, Entry]) -> None:
    """Every member is a regular file, not compiled code, and its path holds only the names the module's docstring allows, so it
    unpacks inside the skill's folder."""
    for path, entry in sorted(files.items()):
        shown, parts = "skills/%s/%s" % (skill, path), [skill] + path.split("/")
        if entry.mode not in MODES:
            raise Refused("not_a_regular_file", "%s is a link or a submodule" % json.dumps(shown))
        if any(not PLAIN.fullmatch(part) or part.lower() in (".", "..", ".git") for part in parts):
            raise Refused("unsafe_path", "%s holds a name that is not plain" % json.dumps(shown))
        if "__pycache__" in parts or path.endswith((".pyc", ".pyo")):
            raise Refused("compiled_file", "%s is compiled code" % json.dumps(shown))


def check_distinct(paths: List[str]) -> None:
    """No two files or folders among ``<skill>/<path>`` have one name without regard to case, and none is both. The skill's folder
    is the first name, so this holds for the archives' own names too."""
    seen: Dict[str, str] = {}
    for path in paths:
        parts = path.split("/")
        for depth in range(1, len(parts) + 1):
            name = "/".join(parts[:depth])
            exact = name if depth == len(parts) else name + "/"
            other = seen.setdefault(name.lower(), exact)
            if other != exact:
                raise Refused("unsafe_path", "skills/%s and skills/%s have one name on some file systems" % (other, exact))


def archive(skill: str, files: Dict[str, Entry], blobs: Dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as target:
        for path in sorted(files):
            info = zipfile.ZipInfo("%s/%s" % (skill, path), DATE)
            info.create_system = 3    # Unix, so that the mode below is read, wherever this runs
            info.external_attr = MODES[files[path].mode] << 16
            target.writestr(info, blobs[files[path].blob])
    return buffer.getvalue()


# --------------------------------------------------------------------------- the build

def write_new(path: Path, data: bytes) -> None:
    with open(str(path), "xb") as handle:    # never an existing file, nor what a link points to
        handle.write(data)


def write_release(out: Path, archives: List[Tuple[str, bytes]], sums: bytes) -> None:
    """The archives, then the list under another name, which becomes ``SHA256SUMS`` in one step."""
    present = [name for name in [name for name, _ in archives] + [SUMS, PARTIAL] if os.path.lexists(str(out / name))]
    if present:
        raise Refused("output_exists", "%s already holds %s" % (out, ", ".join(present)))
    try:
        out.mkdir(parents=True, exist_ok=True)
        for name, data in archives:
            write_new(out / name, data)
        write_new(out / PARTIAL, sums)
        os.rename(str(out / PARTIAL), str(out / SUMS))
    except OSError as exc:
        raise Refused("write_failed", "%s: the build in %s is incomplete" % (exc.strerror or type(exc).__name__, out))


def build(root: Path, rev: str, out: Path) -> Dict[str, object]:
    commit = resolve(root, rev)
    entries = listing(root, commit)
    for name, error in ((MARKETPLACE, "bad_version"), (LICENCE, "no_licence")):
        if name not in entries or entries[name].mode not in MODES:
            raise Refused(error, "the commit holds no %s" % name)
    skills = skill_folders(entries)
    for skill, files in sorted(skills.items()):
        if "SKILL.md" not in files or files["SKILL.md"].mode not in MODES:
            raise Refused("bad_skill", "%s holds no SKILL.md" % json.dumps("skills/" + skill))
    texts = contents(root, {entries[MARKETPLACE].blob} | {files["SKILL.md"].blob for files in skills.values()})
    version = release_version(texts[entries[MARKETPLACE].blob])
    held = sorted(s for s, files in skills.items() if maturity(s, texts[files["SKILL.md"].blob]) == HELD_BACK)
    released = sorted(set(skills) - set(held))
    if not released:
        raise Refused("no_skills", "the commit releases no skill")
    for skill in released:
        skills[skill].setdefault(LICENCE, entries[LICENCE])
        check_paths(skill, skills[skill])
    check_distinct(["%s/%s" % (skill, path) for skill in released for path in sorted(skills[skill])])
    blobs = contents(root, {entry.blob for skill in released for entry in skills[skill].values()})
    archives, listed = [], []
    for skill in released:
        data = archive(skill, skills[skill], blobs)
        name = "%s-%s.zip" % (skill, version)
        archives.append((name, data))
        listed.append({"name": name, "skill": skill, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    listed.sort(key=lambda item: str(item["name"]))
    write_release(out, archives, "".join("%s  %s\n" % (item["sha256"], item["name"]) for item in listed).encode("ascii"))
    return {"ok": True, "commit": commit, "version": version, "files": listed, "held_back": held}


def main(argv: List[str]) -> int:
    parser = Parser(prog="build_release.py", description="Builds one archive per released skill and their checksum list.")
    parser.add_argument("--commit", required=True, metavar="REV")
    parser.add_argument("--out", required=True, type=Path, metavar="DIR")
    parser.add_argument("--root", default=REPO, type=Path, metavar="REPO")
    try:
        args = parser.parse_args(argv)
        summary = build(args.root, args.commit, args.out)
    except Refused as refusal:
        print(json.dumps({"ok": False, "error": refusal.error, "detail": refusal.detail}, sort_keys=True))
        return refusal.code
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
