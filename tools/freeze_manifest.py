"""Fixes the graders, harness, scenarios, answer keys and targets of the benchmark by a hash manifest, so that none of them
can be adjusted after the paid runs that they grade have been seen.

Usage: python3 -I tools/freeze_manifest.py (--write PATH | --check PATH) [--root <repository>]

``benchmark/freeze.json`` is ``{"files": {<path>: <sha256>}, "plugin_evals": <sha256>, "rounds": [...]}``. ``files`` holds every
file under ``benchmark/graders/``, ``benchmark/harness/``, ``benchmark/scenarios/`` and ``benchmark/answer-keys/``, and the
files ``benchmark/targets.json``, ``tools/run_skill_eval.py``, ``tools/run_plugin_eval.py`` and ``tools/build_evals.py``: the
modules that grade and run a benchmark, and every file those modules load from ``benchmark/`` or ``tools/``. It holds as well every file under
``fixtures/`` (the scenario projects) and ``shared/policies/severity-rubric.json`` (the rubric the audit grader scores severity with): both decide a
measured number. The rest of ``shared/`` stays out. Every held-out prompt table, ``skills/*/evals/heldout-*.json``, is
listed too (R57): ``run_plugin_eval.py --held-out`` measures with one. ``plugin_evals`` is one digest over every file under
``skills/*/evals/plugin/`` (case prompts, graders and prompt tables), each covered by its path and its bytes. The kernel (the
rest of ``shared/``, and ``skills/*/scripts``) is the product under test and is not listed, and neither is any other file under
``skills/``. Paths are POSIX, relative to the repository and sorted. Interpreter caches (``__pycache__``, ``*.pyc``),
``.DS_Store`` and the ``results/`` folder of a local evaluation run (never part of the cases) are not covered. A link or any
other file that is not a regular file among the covered paths is refused, by name, and so are a link among the directories above a covered path (6a-P7) and a
file name that is not UTF-8 (6a-L175).

``--write PATH`` writes the manifest of the repository. When PATH already holds a well-formed manifest, its ``rounds`` list is kept
as it is: this tool never invents a round. ``--check PATH`` prints one line per difference (``changed:``, ``missing:``, ``added:``;
the plugin cases, covered by one digest, as ``changed: skills/*/evals/plugin``), and a line ``<path>: bad_manifest: <detail>`` for a
manifest that is not well formed, which includes more than two loophole rounds. A loophole round is recorded by hand:
``{"round", "files", "rule", "location", "input_class", "regraded"}`` (``round`` a number from 1, ``files`` and ``regraded`` lists
of strings, the others strings; 6a-L176), then ``--write`` again.

Exit 0 ok, 1 problems, 2 usage, 3 refused (a link or another file that is not a regular file among the covered paths or above
them, or a name that is not UTF-8).
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

FROZEN: Tuple[str, ...] = (
    "benchmark/graders",
    "benchmark/harness",
    "benchmark/scenarios",
    "benchmark/answer-keys",
    "benchmark/targets.json",
    "fixtures",
    "shared/policies/severity-rubric.json",
    "tools/run_skill_eval.py",
    "tools/run_plugin_eval.py",
    "tools/build_evals.py",
)
PLUGIN_EVALS_GLOB = "skills/*/evals/plugin"
PLUGIN_EVALS_LABEL = "skills/*/evals/plugin"
HELD_OUT_NAMES = "heldout-*.json"      # a held-out prompt table, directly under a skill's ``evals/`` (R57)
MAX_ROUNDS = 2
ROUND_KEYS = {"round", "files", "rule", "location", "input_class", "regraded"}
MANIFEST_KEYS = ("files", "plugin_evals", "rounds")
SKIPPED_DIRS = {"__pycache__"}
SKIPPED_FILES = {".DS_Store"}
RESULTS = "results"  # a local evaluation run's output, beside the cases and git-ignored
SHA256 = re.compile(r"^[0-9a-f]{64}$")


class Refused(Exception):
    """A covered path is a link or another file that is not a regular file."""


def _skipped_file(name: str) -> bool:
    return name in SKIPPED_FILES or name.endswith(".pyc")


def _walk(repo: Path, rel: str, skip_results: bool = False) -> List[str]:
    """Every regular file at or under repo/rel, as sorted POSIX paths; a missing path is an empty list for the caller to judge."""
    path = repo / rel
    try:
        mode = os.lstat(str(path)).st_mode
    except (FileNotFoundError, NotADirectoryError):
        return []
    if stat.S_ISREG(mode):
        return [rel]
    if not stat.S_ISDIR(mode):
        raise Refused("%s is not a regular file or a directory" % rel)
    found: List[str] = []
    for name in sorted(os.listdir(str(path))):
        try:
            name.encode("utf-8")
        except UnicodeEncodeError:                 # 6a-L175: a name that is not UTF-8 is refused by its folder, never a traceback
            raise Refused("%s holds a file name that is not UTF-8" % rel) from None
        child = rel + "/" + name
        if name in SKIPPED_DIRS and not _is_link(repo / child):
            continue
        if _skipped_file(name) and not _is_link(repo / child):
            continue
        if skip_results and name == RESULTS and stat.S_ISDIR(os.lstat(str(repo / child)).st_mode):
            continue
        child_mode = os.lstat(str(repo / child)).st_mode
        if stat.S_ISDIR(child_mode):
            found += _walk(repo, child)
        elif stat.S_ISREG(child_mode):
            found.append(child)
        else:
            raise Refused("%s is a link or not a regular file" % child)
    return found


def _parents(repo: Path, rel: str) -> None:
    """Refuses a link among the directories above ``rel`` (6a-P7): the walk lstat-checks ``rel`` and what is under it, and a link
    above it would lead the manifest to files outside the repository. A parent that does not exist ends the check."""
    parts = rel.split("/")
    for depth in range(1, len(parts)):
        parent = "/".join(parts[:depth])
        try:
            mode = os.lstat(str(repo / parent)).st_mode
        except (FileNotFoundError, NotADirectoryError):
            return
        if stat.S_ISLNK(mode):
            raise Refused("%s is a link among the directories above %s" % (parent, rel))


def _is_link(path: Path) -> bool:
    return stat.S_ISLNK(os.lstat(str(path)).st_mode)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(str(path), "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _skill_names(repo: Path) -> List[str]:
    """The names directly under skills/, sorted; empty when there is no such folder."""
    skills = repo / "skills"
    _parents(repo, "skills/x")
    if not skills.is_dir():
        return []
    names = sorted(os.listdir(str(skills)))
    for name in names:
        try:
            name.encode("utf-8")
        except UnicodeEncodeError:
            raise Refused("skills holds a file name that is not UTF-8") from None
    return names


def held_out_files(repo: Path) -> List[str]:
    """Every held-out prompt table, skills/*/evals/heldout-*.json (R57), sorted. The other files of ``evals/`` are not covered."""
    paths: List[str] = []
    for skill in _skill_names(repo):
        folder = "skills/%s/evals" % skill
        _parents(repo, folder + "/x")
        if not (repo / folder).is_dir():
            continue
        for name in sorted(os.listdir(str(repo / folder))):
            if not fnmatch.fnmatchcase(name, HELD_OUT_NAMES):
                continue
            try:
                name.encode("utf-8")
            except UnicodeEncodeError:
                raise Refused("%s holds a file name that is not UTF-8" % folder) from None
            paths += _walk(repo, folder + "/" + name)
    return sorted(set(paths))


def frozen_files(repo: Path) -> List[str]:
    """Every frozen file, the held-out prompt tables included, sorted. A frozen path that does not exist is not listed (``--check``
    then reports it as missing)."""
    paths: List[str] = []
    for rel in FROZEN:
        _parents(repo, rel)
        paths += _walk(repo, rel)
    paths += held_out_files(repo)
    return sorted(set(paths))


def plugin_eval_files(repo: Path) -> List[str]:
    """Every file under skills/*/evals/plugin/ (the ``results/`` folder of a local run left out), sorted."""
    paths: List[str] = []
    for name in _skill_names(repo):
        _parents(repo, "skills/%s/evals/plugin" % name)
        paths += _walk(repo, "skills/%s/evals/plugin" % name, skip_results=True)
    return sorted(set(paths))


def plugin_evals_digest(repo: Path, paths: Sequence[str]) -> str:
    """One digest over the files: each is covered by the length of its path, its path, the length of its bytes and its bytes."""
    digest = hashlib.sha256()
    for rel in paths:
        data = (repo / rel).read_bytes()
        name = rel.encode("utf-8")
        digest.update(b"%d:" % len(name) + name + b"%d:" % len(data) + data)
    return digest.hexdigest()


def manifest(repo: Path) -> Dict[str, Any]:
    """The manifest of the repository, without a rounds entry beyond an empty list. Raises Refused for a link."""
    repo = Path(repo)
    files = {rel: _sha256(repo / rel) for rel in frozen_files(repo)}
    return {"files": files, "plugin_evals": plugin_evals_digest(repo, plugin_eval_files(repo)), "rounds": []}


def malformed(doc: Any) -> List[str]:
    """What is wrong with a loaded manifest, one detail per entry; empty when it is well formed."""
    if not isinstance(doc, dict) or set(doc) != set(MANIFEST_KEYS):
        return ["expected exactly files (object), plugin_evals (sha256) and rounds (list)"]
    problems: List[str] = []
    files = doc["files"]
    if not isinstance(files, dict) or not all(isinstance(k, str) and isinstance(v, str) and SHA256.match(v) for k, v in files.items()):
        problems.append("files must map each path to a sha256 digest")
    elif not files:
        problems.append("files is empty")
    if not isinstance(doc["plugin_evals"], str) or not SHA256.match(doc["plugin_evals"]):
        problems.append("plugin_evals must be a sha256 digest")
    rounds = doc["rounds"]
    if not isinstance(rounds, list):
        problems.append("rounds must be a list")
    else:
        for index, item in enumerate(rounds):
            if not isinstance(item, dict) or set(item) != ROUND_KEYS:
                problems.append("rounds[%d] must hold exactly %s" % (index, ", ".join(sorted(ROUND_KEYS))))
            elif not _round_typed(item):
                problems.append("rounds[%d] must give round as a number from 1, files and regraded as lists of strings, and rule, "
                                "location and input_class as strings" % index)
        if len(rounds) > MAX_ROUNDS:
            problems.append("too_many_rounds: %d rounds are recorded and at most %d are allowed" % (len(rounds), MAX_ROUNDS))
    return problems


def _round_typed(item: Dict[str, Any]) -> bool:
    """Whether a round entry's values have their types (6a-L176): ``round`` an int from 1 (not a bool), ``files`` and
    ``regraded`` lists of strings, ``rule``, ``location`` and ``input_class`` strings."""
    strings = lambda value: isinstance(value, list) and all(isinstance(v, str) for v in value)      # noqa: E731
    return type(item["round"]) is int and item["round"] >= 1 and strings(item["files"]) and strings(item["regraded"]) \
        and all(isinstance(item[key], str) for key in ("rule", "location", "input_class"))


def load(path: Path) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """(manifest, problems): the manifest is None when it cannot be read or is not well formed."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, ["the manifest does not exist"]
    except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
        return None, ["the manifest cannot be read as JSON"]
    problems = malformed(doc)
    return (None if problems else doc), problems


def differences(repo: Path, doc: Dict[str, Any]) -> List[str]:
    """One line per changed, missing and added path, and one for the plugin cases when their digest differs."""
    now = manifest(repo)
    lines: List[str] = []
    for rel in sorted(doc["files"]):
        if rel not in now["files"]:
            lines.append("missing: %s" % rel)
        elif now["files"][rel] != doc["files"][rel]:
            lines.append("changed: %s" % rel)
    lines += ["added: %s" % rel for rel in sorted(set(now["files"]) - set(doc["files"]))]
    if now["plugin_evals"] != doc["plugin_evals"]:
        lines.append("changed: %s (the combined digest of the plugin cases differs)" % PLUGIN_EVALS_LABEL)
    return lines


def check(repo: Path, path: Path) -> Tuple[int, List[str]]:
    """(paths frozen, problem lines) of the repository against the manifest at path. Raises Refused for a link."""
    doc, problems = load(path)
    if doc is None:
        return 0, ["%s: bad_manifest: %s" % (path, detail) for detail in problems]
    return len(doc["files"]), problems + differences(repo, doc)


def write(repo: Path, path: Path) -> Dict[str, Any]:
    """Writes the manifest at path, keeping the rounds of a manifest already there. Raises ValueError when that one is not well formed."""
    path = Path(path)
    doc = manifest(repo)
    if path.exists():
        old, problems = load(path)
        if old is None:
            raise ValueError("%s is not a well-formed manifest (%s): not overwritten, so that no round is lost" % (path, "; ".join(problems)))
        doc["rounds"] = old["rounds"]
    text = json.dumps(doc, indent=2) + "\n"
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(str(temporary), str(path))
    return doc


def main(argv: List[str]) -> int:
    sys.stdout.reconfigure(errors="backslashreplace")
    args = list(argv)
    root: Optional[Path] = None
    if "--root" in args:
        at = args.index("--root")
        if at + 1 >= len(args):
            print("usage: freeze_manifest.py (--write PATH | --check PATH) [--root <repository>]")
            return 2
        root = Path(args[at + 1])
        del args[at:at + 2]
    if len(args) != 2 or args[0] not in ("--write", "--check"):
        print("usage: freeze_manifest.py (--write PATH | --check PATH) [--root <repository>]")
        return 2
    repo = root if root is not None else Path(__file__).resolve().parents[1]
    if not repo.is_dir():
        print("freeze_manifest.py: not a directory: %s" % repo)
        return 2
    mode, target = args[0], Path(args[1])
    try:
        if mode == "--check":
            frozen, problems = check(repo, target)
            for line in problems:
                print(line)
            print("%d path(s) frozen, %d problem(s)" % (frozen, len(problems)))
            return 1 if problems else 0
        doc = write(repo, target)
    except Refused as error:
        print("freeze_manifest.py: refused: %s" % error)
        return 3
    except ValueError as error:
        print("freeze_manifest.py: %s" % error)
        return 1
    print(json.dumps({"written": str(target), "files": len(doc["files"]), "plugin_evals": doc["plugin_evals"],
                      "rounds": len(doc["rounds"])}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
