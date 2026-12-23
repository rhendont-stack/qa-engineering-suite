"""Lists the settings in a project's GitHub Actions workflows that weaken its pipeline, as SARIF results of category
``pipeline`` with CWE references.

Usage: python3 workflow_scan.py --root DIR [--out PATH]
       python3 workflow_scan.py --copy-to-work

It reads every ``*.yml`` and ``*.yaml`` file directly in ``DIR/.github/workflows/`` (GitHub runs no other) with its own reader
for the block-style YAML that workflows are written in. Rules:

* ``unpinned-action`` (CWE-829): a step's or a job's ``uses`` that names an action or a reusable workflow by a tag or a branch
  (anything but a full 40-character commit SHA), or a ``docker://`` image without an ``@sha256:`` digest. A local action
  (``./path``) is not listed.
* ``pr-target-head-checkout`` (CWE-829): a workflow triggered by ``pull_request_target`` or ``workflow_run`` that checks out
  the pull request's code: a ``checkout`` action whose ``ref`` or ``repository`` reads the pull request head
  (``github.event.pull_request.head``, ``github.head_ref``, ``github.event.workflow_run.head_``, ``refs/pull/``), or a ``run``
  line that fetches or checks out a pull request. The result is at that line; the trigger's line is its related location.
* ``expression-in-run`` (CWE-94): a ``${{ }}`` expression inside a ``run`` script (or an ``actions/github-script``
  ``script``) that reads data another person controls: ``github.event`` fields other than numbers, ids and commit hashes,
  ``github.head_ref``, ``inputs``. GitHub writes the value into the script before the shell reads it.
* ``tests-allowed-to-fail`` (no CWE): ``continue-on-error: true`` on a step whose ``run`` holds a test command, or on a job
  whose steps run one; or a test command followed on its line by ``|| true``, ``|| :`` or ``|| exit 0``.
* ``secret-echoed`` (CWE-532): a ``run`` line that prints a secret: ``echo`` or ``printf`` of a variable that an ``env``
  entry in scope sets from ``secrets``, or of a ``${{ secrets.* }}`` expression; ``printenv`` or a bare ``env`` while a secret
  is in the environment.
* ``excessive-permissions`` (CWE-250): ``permissions: write-all``; a ``write`` scope at the workflow level, which every job
  gets; a ``write`` scope in a ``pull_request_target`` or ``workflow_run`` workflow; no ``permissions`` at the workflow level
  and none on a job, so the job gets the repository's default token permissions (approximate: the default depends on a
  repository setting this script cannot read).

Every result is a lead read from the files: what GitHub resolves at run time (a default branch, an organization's settings)
is decided elsewhere. ``properties.approximate`` is true where a result also rests on such a setting.

The reader. It reads block mappings, block sequences, plain and quoted single-line values, literal and folded block values,
comments, a leading ``---`` and flat single-line flow collections (``[a, b]``, ``{}``, ``{a: b}``). A line it cannot read
exactly is listed ``unreadable`` with its line number and reason, and nothing under it is read, never guessed: an anchor, an
alias, a tag, a merge key, a complex key, a duplicate key, a tab in the indentation, a quoted or plain value continued on
another line, ``: `` inside a plain value, a nested or unclosed flow collection, an explicit block indentation indicator, a
line indented where no value can start, a second document, a line over 4096 characters (checked before any pattern reads
it). A file over 1 MiB, a link, a file that is not regular or not UTF-8 is listed ``unreadable`` with its reason and no line;
a leading UTF-8 byte-order mark is dropped. The rules read only what the reader read, and each rule reads a line in one
pass, so the time a scan takes grows with the size of the files, never faster.

Paths are relative to the current directory when the file lies under it (run it from the project root), absolute otherwise.
``--out PATH`` writes SARIF 2.1.0 to a new file under ``.qa/work/release/`` or, inside a container run, ``/qa-evidence/``;
without it nothing is written. ``--copy-to-work`` writes a copy of this script and of the two modules it loads from its own folder
(``_workflow_rules.py``, ``_workflow_yaml.py``) to ``.qa/work/release/``, each named in the summary, for a container run's
``--input`` flags. Files are written by exclusive create through no link. Prints one JSON summary. Exit 0 when the
scan ran (results or not), 2 on bad arguments or a refused path. Standard library only; nothing it reads is run or followed.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import secrets
import stat
import sys
sys.dont_write_bytecode = True  # no compiled code beside the launcher or in _kernel/: the guard hook's pass-through needs none
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Sequence, Tuple


def _sibling(name: str) -> Any:
    """The module ``name`` from its own file beside this script, loaded by that file's location: no search of the import
    path is made, so no other entry of this folder and no module elsewhere stands in for the file the policy pins. It is
    registered under its name, so ``_workflow_rules`` finds ``_workflow_yaml`` already loaded."""
    where = os.path.join(os.path.dirname(os.path.realpath(__file__)), name + ".py")
    spec = importlib.util.spec_from_file_location(name, where)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_YAML = _sibling("_workflow_yaml")  # first: _workflow_rules imports it by name
_RULES = _sibling("_workflow_rules")
RULES, scan_workflow, Reader = _RULES.RULES, _RULES.scan_workflow, _YAML.Reader

VERSION = "0.1.0"
DRIVER = "qa-release-workflow-scan"
CATEGORY = "pipeline"
WORK_DIR = ".qa/work/release"
EVIDENCE_DIR = "/qa-evidence"
MAX_BYTES = 1024 * 1024
MAX_LINE = 4096
SIBLINGS = ("_workflow_rules.py", "_workflow_yaml.py")   # loaded from the script's own folder; --copy-to-work copies them too
# The test command, shared word for word with release_check.py (a test asserts it): a runner's word, or a build tool with a test
# goal later in the same command. test_command_end reads a line in one pass.
TEST_WORD = re.compile(
    r"\b(?:py\.test|pytest|unittest|nose2|tox|nox|jest|vitest|mocha|karma|ava|rspec|phpunit|ctest|"
    r"playwright\s+test|cypress\s+run|go\s+test|cargo\s+test|dotnet\s+test|swift\s+test|mix\s+test|rake\s+(?:test|spec)|"
    r"(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?test|make\s+(?:test|check))\b")
BUILD_TOOL = re.compile(r"\b(?:(mvnw?)|(gradlew?))\b")
BUILD_GOAL = {"mvn": re.compile(r"\b(?:test|verify)\b"), "gradle": re.compile(r"\b(?:test|check)\b")}
COMMAND_END = re.compile(r"[|;&\n]")


class Refused(Exception):
    pass


# --------------------------------------------------------------------------- writing without following links

def _no_link_on_the_way(root: Path, parts: Sequence[str]) -> None:
    here = root
    for part in parts:
        here = here / part
        try:
            mode = os.lstat(str(here)).st_mode
        except FileNotFoundError:
            os.mkdir(str(here), 0o755)
            mode = os.lstat(str(here)).st_mode
        if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
            raise Refused("%s is a link or not a directory" % "/".join(parts))


def write_new(text: str, data: bytes, root: Optional[Path] = None) -> str:
    """Write ``data`` to ``text``: a new file directly in ``/qa-evidence/`` (a container run), or under the skill's
    ``WORK_DIR`` through no link (a fresh temporary file by exclusive create, then a rename onto the name)."""
    root = (root or Path.cwd()).resolve()
    if os.path.isabs(text):
        pure = PurePosixPath(text)
        if str(pure.parent) != EVIDENCE_DIR or pure.name in ("", ".", ".."):
            raise Refused("an absolute --out must name a file directly in %s/" % EVIDENCE_DIR)
        mode = os.lstat(EVIDENCE_DIR).st_mode if os.path.lexists(EVIDENCE_DIR) else None
        if mode is None or stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
            raise Refused("%s is missing, a link or not a directory" % EVIDENCE_DIR)
        fd = os.open(text, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        return text
    parts = PurePosixPath(text).parts
    if parts[:3] != PurePosixPath(WORK_DIR).parts or len(parts) < 4 or any(p in ("..", ".") for p in parts):
        raise Refused("--out must name a file under %s/ or %s/" % (WORK_DIR, EVIDENCE_DIR))
    _no_link_on_the_way(root, parts[:-1])
    folder = root.joinpath(*parts[:-1])
    temporary = folder / (".%s.%s.tmp" % (parts[-1], secrets.token_hex(8)))
    fd = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        target = folder / parts[-1]
        if os.path.islink(str(target)):
            raise Refused("%s is a link" % text)
        os.replace(str(temporary), str(target))
    except BaseException:
        if os.path.lexists(str(temporary)):
            os.unlink(str(temporary))
        raise
    return "/".join(parts)


# --------------------------------------------------------------------------- shared with release_check.py, word for word

def utf8_text(data: bytes) -> Optional[str]:
    """``data`` as UTF-8 text without a leading byte-order mark, or None when it is not UTF-8."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return text[1:] if text.startswith("\ufeff") else text


def test_command_end(text: str) -> Optional[int]:
    """Where the first test command on a line ends, or None. A build tool's command runs to the next ``|``, ``;``, ``&`` or line
    end and ends at its last test goal; once one of a kind finds no test goal there, the rest of that command is not searched
    again for that kind."""
    word = TEST_WORD.search(text)
    best = (word.start(), word.end()) if word else None
    searched = {"mvn": -1, "gradle": -1}
    for tool in BUILD_TOOL.finditer(text):
        if best is not None and tool.start() >= best[0]:
            break
        kind = "mvn" if tool.group(1) else "gradle"
        if tool.start() < searched[kind]:
            continue
        stop = COMMAND_END.search(text, tool.end())
        end = stop.start() if stop else len(text)
        last = None
        for last in BUILD_GOAL[kind].finditer(text, tool.end(), end):
            pass
        if last is not None:
            best = (tool.start(), last.end())
            break
        searched[kind] = end
    return best[1] if best else None


# --------------------------------------------------------------------------- files

def uri_of(path: Path) -> str:
    absolute = Path(os.path.abspath(str(path)))
    try:
        return absolute.relative_to(Path(os.path.abspath(os.getcwd()))).as_posix()
    except ValueError:
        return absolute.as_posix()


def workflow_files(root: Path, unreadable: List[Dict[str, Any]]) -> List[Path]:
    folder = root / ".github" / "workflows"
    for part in (root / ".github", folder):
        if os.path.islink(str(part)):
            unreadable.append({"path": uri_of(part), "line": None, "reason": "a link, not followed"})
            return []
    if not folder.is_dir():
        return []
    found = []
    real_root = os.path.realpath(str(root))
    for name in sorted(os.listdir(str(folder))):
        if not (name.endswith(".yml") or name.endswith(".yaml")):
            continue
        path = folder / name
        info = os.lstat(str(path))
        if stat.S_ISLNK(info.st_mode):
            unreadable.append({"path": uri_of(path), "line": None, "reason": "a link, not followed"})
        elif not stat.S_ISREG(info.st_mode):
            unreadable.append({"path": uri_of(path), "line": None, "reason": "not a regular file"})
        elif info.st_size > MAX_BYTES:
            unreadable.append({"path": uri_of(path), "line": None, "reason": "over 1 MiB"})
        elif os.path.commonpath([real_root, os.path.realpath(str(path))]) != real_root:
            unreadable.append({"path": uri_of(path), "line": None, "reason": "resolves outside the root"})
        else:
            found.append(path)
    return found


def read_text(path: Path) -> Optional[str]:
    fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            return None
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        return None
    return utf8_text(data)


def scan(root: Path) -> Dict[str, Any]:
    unreadable: List[Dict[str, Any]] = []
    results: List[Dict[str, Any]] = []
    read = 0
    for path in workflow_files(root, unreadable):
        uri = uri_of(path)
        try:
            text = read_text(path)
        except OSError as exc:
            unreadable.append({"path": uri, "line": None, "reason": "not opened: %s" % (exc.strerror or type(exc).__name__)})
            continue
        if text is None:
            unreadable.append({"path": uri, "line": None, "reason": "not a regular UTF-8 file of at most 1 MiB"})
            continue
        reader = Reader(text)
        try:
            doc = reader.document()
        except RecursionError:
            unreadable.append({"path": uri, "line": None, "reason": "nested too deeply"})
            continue
        unreadable += [{"path": uri, "line": line, "reason": reason} for line, reason in reader.unreadable]
        read += 1
        scan_workflow(uri, doc, results, test_command_end)
    unique = {(r["rule"], r["path"], r["line"]): r for r in results}
    ordered = sorted(unique.values(), key=lambda r: (r["path"], r["line"], r["rule"]))
    return {"results": ordered, "unreadable": unreadable, "files": read}


# --------------------------------------------------------------------------- output

def sarif(found: Dict[str, Any]) -> Dict[str, Any]:
    rules = [{"id": rule, "shortDescription": {"text": info["text"]},
              "properties": {"category": CATEGORY, "cwe": info["cwe"], "tags": [CATEGORY] + info["cwe"]}} for rule, info in RULES.items()]
    results = []
    for r in found["results"]:
        item = {"ruleId": r["rule"], "level": "warning", "message": {"text": r["message"]},
                "locations": [{"physicalLocation": {"artifactLocation": {"uri": r["path"]}, "region": {"startLine": r["line"]}}}],
                "properties": {"category": CATEGORY, "cwe": r["cwe"], "approximate": r["approximate"]}}
        if r["related"]:
            item["relatedLocations"] = [{"id": n, "physicalLocation": {"artifactLocation": {"uri": r["path"]}, "region": {"startLine": line}}}
                                        for n, line in enumerate(r["related"])]
        results.append(item)
    notes = [{"level": "warning", "message": {"text": "unreadable: %s%s: %s" % (u["path"], ":%d" % u["line"] if u["line"] else "", u["reason"])}}
             for u in found["unreadable"]]
    return {"version": "2.1.0", "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
            "runs": [{"tool": {"driver": {"name": DRIVER, "version": VERSION, "rules": rules}},
                      "invocations": [{"executionSuccessful": True, "toolExecutionNotifications": notes}],
                      "results": results,
                      "properties": {"category": CATEGORY, "unreadable": found["unreadable"], "files": found["files"]}}]}


def listed(found: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [{"rule": r["rule"], "at": "%s:%d" % (r["path"], r["line"]), "cwe": r["cwe"], "approximate": r["approximate"],
             "related": ["%s:%d" % (r["path"], line) for line in r["related"]], "message": r["message"]} for r in found["results"]]


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root")
    parser.add_argument("--out")
    parser.add_argument("--copy-to-work", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.copy_to_work:
            if args.root or args.out:
                raise Refused("--copy-to-work takes no other option")
            data = Path(__file__).read_bytes()
            written = write_new(WORK_DIR + "/workflow_scan.py", data)
            siblings = []
            for name in SIBLINGS:   # the two modules the script loads from its own folder: each file written is named
                part = (Path(__file__).resolve().parent / name).read_bytes()
                siblings.append({"written": write_new("%s/%s" % (WORK_DIR, name), part), "sha256": sha256(part),
                                 "input": "/work/.qa-input/release/" + name})
            print(json.dumps({"ok": True, "written": written, "sha256": sha256(data), "siblings": siblings,
                              "input": "/work/.qa-input/release/workflow_scan.py"}, sort_keys=True))
            return 0
        if not args.root:
            raise Refused("--root DIR is required")
        root = Path(args.root)
        mode = os.lstat(str(root)).st_mode if os.path.lexists(str(root)) else None
        if mode is None or stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
            raise Refused("--root must be a directory that is not a link")
        found = scan(root)
        data = (json.dumps(sarif(found), indent=1, sort_keys=True) + "\n").encode("utf-8")
        written = write_new(args.out, data) if args.out else None
    except (Refused, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc) if isinstance(exc, Refused) else "%s: %s" % (type(exc).__name__, exc)},
                         sort_keys=True))
        return 2
    by_rule: Dict[str, int] = {}
    for item in found["results"]:
        by_rule[item["rule"]] = by_rule.get(item["rule"], 0) + 1
    print(json.dumps({"ok": True, "files": found["files"], "results": len(found["results"]), "by_rule": by_rule, "listed": listed(found),
                      "unreadable": found["unreadable"], "out": written, "sha256": sha256(data) if written else None}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
