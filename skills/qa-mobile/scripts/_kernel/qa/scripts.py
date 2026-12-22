"""The suite's own static scripts, run through the kernel's execution path and recorded (``qa script run``, deviation 110).

Six scripts the skills ship read a project's files and write one report under ``.qa/work/``; they run nothing they read.
``shared/policies/static-scripts.json``, which ``tools/vendor_kernel.py`` writes from the shipped files, pins each one: its
skill, its name, the sha256 of every file it runs (a script that loads a sibling file lists that file too), and which of
its options take a path it reads (``path_options``) or a file it writes (``out_options``), as its own parser names them,
and the ``category`` its runs are recorded in: the one its container leg declares, so the results of one scan on the host
and in a container land in one category, and a host run that declares the SARIF it writes is decided by it (FND-038).

``resolve`` turns a skill, a script name and the script's arguments into a ``SuiteScript``, or refuses:

* ``unknown_script``: the policy lists no such name for the skill, or the running launcher is not that skill's;
* ``script_hash_mismatch``: a listed file beside the launcher is missing, not a regular file, or not the pinned bytes;
* ``script_path_outside_workspace``: a path the script would read resolves, links followed, outside the workspace root;
* ``script_output_outside_work``: a file it would write resolves, links followed, outside ``.qa/work/``.

The scripts are found from the running launcher, never from the workspace: beside it when it is the skill's own
(``<skill>/scripts/qa.py``), or under ``skills/<skill>/scripts/`` of the repository a source checkout's kernel belongs to.

How the arguments are read. Relative paths resolve against the workspace root, where the script runs. The value of a
listed option, given as ``--opt VALUE`` or ``--opt=VALUE``, is checked as that option's kind; an abbreviation the script's
parser would accept for a listed option counts as that option. A word that is not an option (every word after a bare
``--`` included) is checked as a path the script reads: no script here takes another kind of operand, so this errs
towards refusal. Any other option is left to the script, which refuses what it does not define.

The argv is the kernel's: this interpreter in isolated mode (``-I``: no ``PYTHON*`` variable, user site directory or
script directory on its path), ``-X pycache_prefix=`` with ``CACHE_TOKEN``, the pinned script's absolute path, then the
arguments as given, with no shell. ``execution.execute`` refuses a request that is not exactly what a fresh ``resolve``
gives, and hashes the files again immediately before it starts the process (``changed``). At that point, and only at
that position, ``spawn_argv`` puts in place of the token a new, empty directory made for the run: the interpreter reads
and writes bytecode only there, never a cache file beside the pinned files, which no pin covers. No argument is changed.
A pinned script that loads a sibling loads it by its file location, never by a search of ``sys.path``.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence

from . import ci, resource_dir, schema
from .canonical import loads, sha256_bytes
from .errors import QaError
from .workspace import Workspace, read_limited

# QaError codes raised here: the four REFUSALS, invalid_command (arguments that are not text), policy_invalid, plus
# invalid_json / schema_invalid from reading and validating the policy.

REFUSALS = ("unknown_script", "script_hash_mismatch", "script_path_outside_workspace", "script_output_outside_work")
ACTIVITY = "static-analysis"
POLICY = "static-scripts.json"
_SCHEMA = "static-scripts.schema.json"
_MAX_FILE_BYTES = 4 * 2 ** 20  # a script is a few dozen KiB; anything near this is not one of them
_PATH, _OUT = "path", "out"
CACHE_TOKEN = "{run-cache}"  # in the argv as composed and recorded; spawn_argv puts the run's own empty directory there
_CACHE_OPTION = "pycache_prefix="
_CACHE_AT = 3   # where "pycache_prefix=" + CACHE_TOKEN sits in the argv
_ARGS_AT = 5    # where the script's own arguments start: interpreter, -I, -X, the cache option, the script


class SuiteScript(NamedTuple):
    skill: str
    name: str
    path: Path               # the script beside the running launcher, absolute
    files: Dict[str, str]    # every file it runs: its name beside the script -> the sha256 the policy pins
    argv: List[str]          # as composed: [interpreter, "-I", "-X", "pycache_prefix=" + CACHE_TOKEN, path, *arguments]
    category: str = "functional"  # the policy's: the category its runs are recorded in


def load_policy() -> List[dict]:
    """The policy's entries, checked against its schema; each (skill, name) once, and each name among its own files."""
    doc = loads((resource_dir("policies") / POLICY).read_bytes())
    schema.validate(doc, _SCHEMA)
    pairs = [(entry["skill"], entry["name"]) for entry in doc["scripts"]]
    if len(set(pairs)) != len(pairs) or any(entry["name"] not in entry["files"] for entry in doc["scripts"]):
        raise QaError("policy_invalid", "static-scripts.json must list each skill's script once, among its own files")
    return doc["scripts"]


def scripts_directory(skill: str) -> Optional[Path]:
    """Where ``skill``'s scripts are, from the running launcher alone; None when that launcher is another skill's."""
    launcher = ci.running_launcher()
    if launcher is None:
        return None
    if launcher.parent.name == "scripts":  # an installed skill: <skill>/scripts/qa.py beside <skill>/scripts/_kernel/
        return launcher.parent if launcher.parent.parent.name == skill else None
    return launcher.parent.parent.parent / "skills" / skill / "scripts"  # the source checkout: shared/launcher/qa.py


def _found_hash(path: Path) -> Optional[str]:
    """The sha256 of the regular file at ``path``, read through no link at its last component; None when there is none."""
    try:
        return sha256_bytes(read_limited(path, _MAX_FILE_BYTES))
    except OSError:
        return None


def changed(script: SuiteScript) -> List[str]:
    """The files of ``script`` whose bytes beside it no longer hash to the pin, in name order."""
    return sorted(name for name, digest in script.files.items() if _found_hash(script.path.parent / name) != digest)


def recorded(script: SuiteScript) -> dict:
    """The execution record's ``suite_script`` block."""
    return {"skill": script.skill, "name": script.name, "files": dict(script.files)}


def resolve(ws: Workspace, skill: str, name: str, args: Sequence[str]) -> SuiteScript:
    """The pinned script ``name`` of ``skill`` with ``args``, every check above passed; refuses otherwise."""
    args = list(args)
    if not all(isinstance(arg, str) for arg in args):
        raise QaError("invalid_command", "a script's arguments are text")
    entry = next((e for e in load_policy() if e["skill"] == skill and e["name"] == name), None)
    directory = scripts_directory(skill) if entry is not None else None
    if entry is None or directory is None:
        raise QaError("unknown_script", "static-scripts.json lists no such script for this skill, or the running launcher "
                                        "is not this skill's", skill=skill, name=name)
    script = SuiteScript(skill, name, directory / name, dict(entry["files"]), [], entry["category"])
    differing = changed(script)
    if differing:
        raise QaError("script_hash_mismatch", "a file of this script is missing or differs from the pinned one; nothing ran",
                      skill=skill, name=name, files=differing)
    _check_arguments(ws, entry, args)
    return script._replace(argv=[sys.executable, "-I", "-X", _CACHE_OPTION + CACHE_TOKEN, str(script.path)] + args)


def check(ws: Workspace, script: object) -> None:
    """Refuses ``script`` unless a fresh ``resolve`` of its skill, name and arguments gives exactly it."""
    if not isinstance(script, SuiteScript) or not isinstance(script.argv, list) or len(script.argv) < _ARGS_AT:
        raise QaError("unknown_script", "a suite script is what the kernel composes from static-scripts.json")
    again = resolve(ws, script.skill, script.name, script.argv[_ARGS_AT:])
    if tuple(again) != tuple(script):
        raise QaError("unknown_script", "the request is not the script the kernel composes from static-scripts.json",
                      skill=script.skill, name=script.name)


def spawn_argv(script: SuiteScript, cache_dir: str) -> List[str]:
    """The argv that starts: ``script.argv`` with ``cache_dir``, the new empty directory made for this run, in place of
    ``CACHE_TOKEN`` at the cache option's own position. Nothing else is replaced, so an argument that holds the token's
    text is passed as given."""
    argv = list(script.argv)
    if len(argv) < _ARGS_AT or argv[_CACHE_AT] != _CACHE_OPTION + CACHE_TOKEN:
        raise QaError("unknown_script", "a suite script is what the kernel composes from static-scripts.json")
    argv[_CACHE_AT] = _CACHE_OPTION + cache_dir
    return argv


def _inside(path: str, directory: str) -> bool:
    try:
        return os.path.commonpath([directory, path]) == directory
    except ValueError:
        return False


def _resolved(root: str, value: str) -> Optional[str]:
    try:
        return os.path.realpath(os.path.join(root, value))
    except (OSError, ValueError):  # a NUL, or a path the system cannot take
        return None


def _option_kinds(kinds: Dict[str, str], word: str) -> List[str]:
    """The kinds of the listed options ``word`` (an option name, without ``=VALUE``) names, exactly or abbreviated."""
    return sorted({kind for option, kind in kinds.items()
                   if option == word or (word.startswith("--") and len(word) > 2 and option.startswith(word))})


def _check_arguments(ws: Workspace, entry: dict, args: List[str]) -> None:
    root = os.path.realpath(str(ws.root))
    work = os.path.realpath(str(ws.path("work")))
    kinds = dict.fromkeys(entry["path_options"], _PATH)
    kinds.update(dict.fromkeys(entry["out_options"], _OUT))

    def check_value(kind: str, value: str, index: int, option: Optional[str]) -> None:
        where = _resolved(root, value)
        if kind == _OUT and (where is None or not _inside(where, root) or not _inside(where, work) or where == work):
            raise QaError("script_output_outside_work", "a file the script writes must resolve, links followed, under "
                                                        ".qa/work/; nothing ran", argument=index, option=option)
        if kind == _PATH and (where is None or not _inside(where, root)):
            raise QaError("script_path_outside_workspace", "a path the script reads must resolve, links followed, inside "
                                                           "the workspace root; nothing ran", argument=index, option=option)

    index, operands_only = 0, False
    while index < len(args):
        word = args[index]
        if operands_only or word == "-" or not word.startswith("-"):
            check_value(_PATH, word, index, None)
        elif word == "--":
            operands_only = True
        else:
            name, equals, attached = word.partition("=")
            wanted = _option_kinds(kinds, name)
            if wanted and not equals:
                if index + 1 == len(args):
                    break  # the option has no value: the script refuses it, and nothing is read or written
                index += 1
                attached = args[index]
            for kind in wanted:
                check_value(kind, attached, index, name)
        index += 1
