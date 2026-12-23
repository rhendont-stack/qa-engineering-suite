"""Runs one skill's ``claude plugin eval`` cases on an exported copy of the suite, under the evaluation ledger's budget
and a stage cap.

Usage: python3 -I tools/run_plugin_eval.py --skill NAME [--case GLOB] [--runs N] --model MODEL [--judge-model MODEL]
       --budget-usd N --ledger PATH --stage NAME --stage-cap-usd N --out DIR [--commit REV] [--with-plugin DIR]...
       [--held-out FILE]

The wrapper refuses to run (exit 3, ``key_reachable_by_read_tools``) on a host where a process's environment can be read
as a file (a procfs-class filesystem, ``environ_exposed``), before anything is exported: the CLI gives its runs the key
through the environment, where a run holding read tools could reach it. Only macOS with no procfs root counts as a host
without one, and nothing a caller passes, sets or writes changes the check.

The plugin under test is a ``git archive`` export of ``REV`` (default ``HEAD``) at ``<tmp>/qa-engineering-suite/``, never
the working tree, so the plugin's name is the suite's. The export is staged before the run, in scratch only:

- the skill's cases (``skills/<skill>/evals/plugin/``, without ``prompts.json`` or any ``results/``) are copied to
  ``plugin-evals/<skill>/`` at the export's root, which is passed as ``--eval-dir``. The CLI refuses an eval directory
  inside the plugin's ``skills/`` (a loaded component directory) and refuses an absolute one, so the cases cannot sit
  under ``skills/`` or outside the export;
- every ``skills/*/evals/`` is then removed from the export, so a loaded skill's directory holds no case, grader or
  harness material;
- each staged case's ``runs:`` is set to ``--runs``: the CLI makes ``--runs`` runs but reports the frontmatter's count as
  ``runsPerCase``, and a result whose ``runsPerCase`` differs from ``--runs`` is recorded as ``runs_mismatch``;
- ``.claude-plugin/plugin.json`` is written as ``{"name": "qa-engineering-suite"}`` when the export has none: without a
  root manifest the CLI resolves no plugin from the export (deviation 99).

Held-out prompts: ``--held-out heldout-<name>.json`` runs that table instead of the skill's own cases. The table is read from
the export, at ``skills/<skill>/evals/``, holds ``{"skill", "trigger", "near_miss"}``, and is rendered to
``plugin-evals/<skill>/`` by the export's own ``tools/build_evals.py``, which renders the skill's own cases too, so both kinds
are graded alike and both come from ``REV``. That file is code of the commit under test: it runs in a process of its own (``-I``),
with ``clean_env`` and so without the key. A table or a ``tools/build_evals.py`` that is absent or a link, a table that is not well
formed, and a ``tools/build_evals.py`` that fails or answers anything but cases is a usage error (exit 2) before any ledger line.
``held_out``, in the ``start`` and ``end`` lines, in ``summary.json`` and in the printed summary, names the table, or is null.

Collision runs: each ``--with-plugin DIR`` (repeatable) stages another collection's skill text beside the suite. ``DIR``
must lie strictly under the repository's ``.superpowers/collisions/``, with no symbolic link in its path or anywhere inside
it, and hold a ``skills/*/SKILL.md``; whatever lies at a path it stages must be a regular file with one link; its staged name is the
folder's name up to any ``@`` and must be a plugin name other than the suite's and the other collections', letter case
aside. Otherwise the run is refused with the reason (exit 2) before anything is exported, so no ledger line is
written. Each collection is read once, before the export: only its regular files
``skills/*/SKILL.md`` and ``skills/*/references/*.md`` are copied, to ``plugin-evals/_with/<name>/`` of the export, with a
generated ``.claude-plugin/plugin.json`` (``{"name": "<name>"}``); nothing of it runs, and nothing is written to the
repository. Each staged case's ``prompt.md`` frontmatter gets ``plugins:``, naming the export's root (the suite) and
each collection, relative to the case. The ``end`` line's ``with_plugins`` records each one's name, source (its path from
the repository root), file count and ``sha256`` (``collection_digest``).

``check_cases`` refuses the run (exit 3) when any case of the skill, selected by the glob or not, grants ``Bash``,
``Write``, ``Edit``, ``NotebookEdit``, ``WebFetch``, ``WebSearch``, an ``mcp__`` tool, or a grant it cannot read
(``unreadable_grant``), in ``prompt.md``'s frontmatter or in ``case.yaml``, and when the eval directory holds a symbolic
link. A ``prompt.md`` whose frontmatter it cannot delimit, one with an ``allowed_tools`` line outside its frontmatter, a
case file that is not UTF-8, and any line that names the grant key in a form other than the plain ``allowed_tools:``
line (another YAML key form, a byte-order mark before it) count as grants it cannot read. The CLI passes the key to its
children through the environment, so a case must not be able to run or send anything.

Every ``claude`` call gets an environment built from scratch: ``PATH``, a temporary ``HOME`` and ``CLAUDE_CONFIG_DIR``,
``DISABLE_TELEMETRY=1`` and ``CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1``, plus ``ANTHROPIC_API_KEY`` from the caller's
environment for the paid call only (the ``--help`` probe gets no key). Nothing else is copied from the caller.

The budget authority is the ledger (``--ledger``), shared with ``tools/run_skill_eval.py`` and read under its exclusive
lock: a ``start`` line before the run and an ``end`` line the moment it finishes, before any evidence is written. A
``start`` with no ``end``, or an ``end`` with an unknown cost, refuses every later run. Under the same lock, before the
``start`` line, the stage cap is checked: what the stage has spent (``stage_spend``: the cost of every ``end`` line
whose ``stage`` is ``--stage``) plus the run's ``projection`` must not pass ``--stage-cap-usd``. Otherwise, and when the stage's spend or a
case's kind has no projection, the run is refused (exit 3, ``stage_cap_reached``). The run's cap (``--max-cost-usd``) is
the smaller of the budget left over the whole ledger and the stage cap less the stage's spend. The projection is an estimate, not
a bound: per case, ``--runs`` times the larger of ``CASE_PROJECTION_USD`` for its kind and the stage's measured unit for that
kind (``stage_units``: the largest ``cost_usd`` per case and run among the stage's ``end`` lines whose cases are all of the
kind). The bound is ``--max-cost-usd``, which the wrapper enforces on each invocation. No invocation starts in the quiet window
(``run_skill_eval.QUIET_WINDOW``): it is refused (exit 3, ``quiet_window``) before any ledger line. The cost is the result's
``costUsd`` (judge calls included); a missing or unreadable ``costUsd``, a missing result and an interrupted run are
recorded as unknown, never as 0. The ``end`` line carries ``stage``.

Verdicts come from each run's grader results, never from the result's ``casesPassed``, which counts every case scoring at
least ``--threshold`` (0 here). A grader whose name starts with ``OBSERVE_PREFIX`` (``90-observe-``) only records what
else the run loaded: it is left out of the verdict, and reported in ``observed`` (each run and case of ``summary.json``,
each case of the printed summary). When the CLI skipped a run's paid graders, the run is ``fail`` if a grader that costs nothing
(``unpaid_graders``: one of ``UNPAID_TYPES``) has ``passed: false``, and ``skipped`` otherwise (a skipped grader is not a passed
one); such a grader whose ``passed`` is absent or not a boolean measured nothing, and is a shape problem.
Any other run is ``pass`` when it has other graders and every one of them passed, and ``fail`` otherwise; the three are counted
apart. A result value of an unexpected JSON type is recorded in the ``end`` line's ``shape_problems`` and makes the status
``failed``. A selected case the result does not hold, and a result case that was not selected, are named in
``runs_mismatch`` with the cases whose run count differs. A run the CLI reports as stopped at its case's own
``max_turns`` is graded as usual and counted in the ``end`` line's ``max_turns_stops``; any other run error makes the
status ``failed``.

Whatever the result holds, a paid run's ``end`` line is written: a result the JSON reader gives up on (nesting included)
counts as missing, an amount too large for a float as unknown, values are copied from the result only down to
``REDACT_DEPTH`` levels, and an error while the record is built leaves a minimal ``end`` line with an unknown cost
(``record_error``). Every byte string the wrapper writes or prints (ledger lines, files under ``DIR``, stdout, stderr)
passes ``redact_bytes`` after its final encoding. SIGTERM, and SIGHUP unless the caller set it to be ignored, end the
run as an interrupt does; while the ``end`` line is written and ``DIR`` is scanned, SIGTERM, SIGINT and SIGHUP are held
and delivered afterwards.

``DIR`` must resolve, symbolic links included, under the repository's ``.superpowers/`` and never under ``skills/``, and
must not already hold a result. It receives ``result.json`` and ``results/`` (the CLI's), ``cli-stdout.txt``,
``cli-stderr.txt``, ``summary.json`` and ``costs.jsonl`` (the ``end`` line again). Once the CLI has returned, every file under
``DIR`` is scanned on every path, the ledger failure and any exception included, and the key's forms (``redact_bytes``) are
replaced by the marker. Symbolic links are not followed; they are named on stderr on every path too. A directory the scan
cannot list and a file it cannot read, redact or write back are named on stderr and in the printed summary's ``unscanned``,
and the scan goes on past them.

``summary.json`` holds ``run_id``, ``skill``, ``held_out``, ``status``, ``cost_usd``, ``verdicts`` (the runs of each verdict) and
``cases``. Each case has ``name``, ``runs_per_case`` (as the CLI reports it), ``runs``, the counts ``passes``, ``fails`` and
``skipped``, and ``observed`` (per observation, the runs in which it passed). Each run has ``verdict``, ``passed``, ``error``,
``cost_usd``, ``judge_cost_usd``, ``duration_seconds``, ``turns``, ``skipped_paid_graders``, ``observed`` (per observation, whether
it passed) and ``graders`` (the CLI's grader results).

Exit codes: 0 the run finished and was recorded with status ``ok``; 1 it was recorded with another status (``failed``,
``partial``, ``runs_mismatch``, ``timeout``, ``interrupted``), its evidence was not fully saved, or a path under ``DIR``
was left unscanned; 2 bad arguments; 3 refused (a host whose process environments are files, a forbidden or unreadable
grant, a symbolic link among the cases, a CLI without an essential flag, no key, the budget or the stage cap reached, or
an unknown recorded cost).
"""
from __future__ import annotations

import argparse
import contextlib
import fnmatch
import hashlib
import importlib.util
import io
import json
import math
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import unicodedata
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple


def _load_harness() -> Any:
    path = Path(__file__).resolve().parent / "run_skill_eval.py"
    spec = importlib.util.spec_from_file_location("qa_run_skill_eval", str(path))
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


_harness = _load_harness()
Ledger = _harness.Ledger
Refused = _harness.Refused
check_budget = _harness.check_budget
run_cap = _harness.run_cap
redact_bytes = _harness.redact_bytes
redact = _harness.redact
now_utc = _harness.now_utc
MARKER = _harness.MARKER
in_quiet_window = _harness.in_quiet_window

REPO = Path(__file__).resolve().parent.parent
PLUGIN_NAME = "qa-engineering-suite"
CASES_ROOT = "plugin-evals"
DEFAULT_JUDGE = "claude-haiku-5-5"
KEY_VAR = "ANTHROPIC_API_KEY"
WALL_TIMEOUT = 7200
FORBIDDEN_TOOLS = frozenset({"Bash", "Write", "Edit", "NotebookEdit", "WebFetch", "WebSearch"})
# The flags without which a run could publish, overspend or wait on a prompt: the CLI's help must list each.
ESSENTIAL_FLAGS = ("--no-publish", "--max-cost-usd", "--trust-plugin", "--eval-dir", "--output-dir", "--json")
SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
STAGE_NAME = _harness.STAGE_NAME
TOOL_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*\Z")
GRANT_LINE = re.compile(r"^(\s*)allowed_tools\s*:\s*(.*?)\s*$")
# A line names the grant key when, once YAML's ``\x``, ``\u`` and ``\U`` escapes are decoded and the line is
# NFKC-folded, it holds the key's two words joined by ``_``, ``-`` or nothing, in any case. Read this broadly on
# purpose, so that any spelling a YAML reader could take as the key is seen; a line holding it that ``GRANT_LINE`` does
# not read is refused.
YAML_ESCAPE = re.compile(r"\\(x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8})")
GRANT_KEY = re.compile(r"allowed[_-]?tools", re.IGNORECASE)
# A line break escaped inside a double-quoted YAML scalar, with the next line's leading blanks (YAML drops both).
ESCAPED_BREAK = re.compile(r"\\(?:\r\n|[\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029])[ \t]*")
# Line breaks other than LF that ``str.splitlines`` honours (YAML's CR among them): a frontmatter holding one is refused.
OTHER_LINE_BREAKS = "\r\v\f\x1c\x1d\x1e\x85\u2028\u2029"
# The run error the CLI reports when a run stops at its case's own ``max_turns``: the run is still graded as usual.
TURN_LIMIT = re.compile(r"\A(?:exit \d+: )?Reached maximum number of turns \(\d+\)\Z")
# A floor for what one run of a case costs, in USD, by the case's kind (its folder name up to the first ``-``): an estimate
# from milestone 5a, not a bound (13 single cases cost more). ``projection`` takes the larger of it and the stage's measured unit.
CASE_PROJECTION_USD = {"trigger": 0.10, "near": 0.10, "boundary": 0.20}
# Where a procfs-class filesystem sits when a host has one (Linux; FreeBSD's Linux compatibility layer).
PROC_ROOTS = ("/proc", "/compat/linux/proc")
# How deep ``redact_value`` copies a value: a list or object below this depth is replaced by ``DEEPER``.
REDACT_DEPTH = 32
DEEPER = "[NESTED DEEPER THAN %d LEVELS: NOT COPIED]" % REDACT_DEPTH
# The signals held while the end line is written and the output is scanned, and delivered again afterwards.
HELD_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
# A grader whose name starts with this records what else a run loaded (``tools/build_evals.py`` renders them from a trigger
# entry's ``observe``): ``verdicts`` reports it apart and never counts it in the run's verdict.
OBSERVE_PREFIX = "90-observe-"
# The grader types the CLI decides without a model call. Any other type, and one that cannot be read, may be a paid one.
UNPAID_TYPES = ("regex", "tool_used", "tool_order", "file_exists")
GRADER_TYPE = re.compile(r"^type:[ \t]*([a-z_]+)[ \t]*$", re.M)
# Where a collection staged by ``--with-plugin`` must lie (under the repository), and where the export holds it.
COLLISIONS = (".superpowers", "collisions")
WITH_ROOT = "_with"
# The only files of a collection that are staged: its skills' text. Nothing that could run (hooks, servers, scripts,
# agents, manifests) is copied.
STAGED_SKILL_TEXT = re.compile(r"skills/[^/]+/SKILL\.md\Z|skills/[^/]+/references/[^/]+\.md\Z")
PLUGIN_NAME_RULE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
# The name of a held-out prompt table, directly under a skill's ``evals/``.
HELD_OUT_NAME = re.compile(r"heldout-[a-z0-9]+(?:-[a-z0-9]+)*\.json\Z")


class Refusal(Refused):
    """A refusal whose ``kind`` the printed summary names as its ``status``."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


# -- output -----------------------------------------------------------------------------------------------------------

def write_out(data: bytes, key: str = "", stream: Any = None) -> None:
    """Writes ``data`` to ``stream`` (stdout by default) once it has passed ``redact_bytes``: straight to the stream's
    byte buffer, so no encoding comes after the redaction. A stream without one gets the text as ASCII with backslash
    escapes, redacted after that encoding, which no stream encoding changes."""
    stream = sys.stdout if stream is None else stream
    stream.flush()
    buffer = getattr(stream, "buffer", None)
    if buffer is None:
        shown = data.decode("utf-8", "replace").encode("ascii", "backslashreplace")
        stream.write(redact_bytes(shown, key).decode("ascii"))
        stream.flush()
    else:
        buffer.write(redact_bytes(data, key))
        buffer.flush()


def emit(text: str, key: str = "", stream: Any = None) -> None:
    """``text`` and a newline, encoded as UTF-8, through ``write_out``."""
    write_out((text + "\n").encode("utf-8", "backslashreplace"), key, stream)


def usage_error(message: str) -> "SystemExit":
    emit("error: " + message, "", sys.stderr)       # the caller's own arguments and paths, never text from the CLI
    return SystemExit(2)


QUIET_MESSAGE = "quiet_window: no paid call starts between 23:20 and 00:00 local time"


def refuse(message: str, kind: Optional[str] = None, key: str = "") -> int:
    shown = {"refused": message}
    if kind:
        shown["status"] = kind
    emit(json.dumps(shown, sort_keys=True), key)
    emit("refused: %s" % message, key, sys.stderr)
    return 3


# -- the host ---------------------------------------------------------------------------------------------------------

def environ_exposed() -> bool:
    """Whether a process's environment may be readable as a file on this host (a procfs-class filesystem). It fails
    closed: only macOS with no root of ``PROC_ROOTS`` counts as a host without one; every other platform, and any host
    where such a root exists, counts as exposed."""
    if sys.platform != "darwin":
        return True
    return any(os.path.lexists(root) for root in PROC_ROOTS)


# -- the cases --------------------------------------------------------------------------------------------------------

def _unreadable(where: str, detail: str) -> Refusal:
    return Refusal("unreadable_grant",
                   "%s: unreadable_grant: %s; refusing a grant that cannot be read" % (where, detail))


def _frontmatter(text: str) -> str:
    if not text.startswith("---\n"):
        return ""
    end = text.find("\n---", 3)
    return text[4:end + 1] if end >= 0 else ""


def _prompt_head(text: str, where: str) -> str:
    """A ``prompt.md``'s frontmatter, for the grant check: the lines between an opening ``---`` line and the first later
    line that starts with ``---``, which must be exactly ``---`` (where ``_frontmatter`` ends it too). Raises
    ``Refusal`` (``unreadable_grant``) for a file that opens with anything else delimiter-like (other line endings, a
    byte-order mark or blank lines first), for a frontmatter that is never closed, and for an ``allowed_tools`` line
    outside the frontmatter: a grant the check cannot place cannot be shown to be safe."""
    lines = text.split("\n")
    head: List[str] = []
    rest = lines
    if text.startswith("---\n"):
        for number in range(1, len(lines)):
            if lines[number].startswith("---"):
                if lines[number] != "---":
                    raise _unreadable(where, "the frontmatter's closing line is not a plain ---")
                head, rest = lines[1:number], lines[number + 1:]
                break
        else:
            raise _unreadable(where, "the frontmatter is never closed")
        if any(mark in line for line in head for mark in OTHER_LINE_BREAKS):
            raise _unreadable(where, "the frontmatter holds a line break other than LF")
    elif text.lstrip("\ufeff \t\r\n").startswith("---"):
        raise _unreadable(where, "the file opens with a frontmatter delimiter the check cannot read")
    if any(GRANT_LINE.match(line) for line in "\n".join(rest).splitlines()):
        raise _unreadable(where, "an allowed_tools line outside the frontmatter")
    return "\n".join(head) + "\n"


def _case_text(path: Path, where: str) -> str:
    """The file's text exactly as the CLI reads it: no newline translation, so other line endings stay visible."""
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, ValueError) as exc:
        raise _unreadable(where, "the file cannot be read as UTF-8 text (%s)" % type(exc).__name__)


def _names_grant_key(line: str) -> bool:
    """Whether ``line`` names the grant key in any spelling a YAML reader could take as it (see ``GRANT_KEY``)."""
    def decode(match: "re.Match[str]") -> str:
        try:
            return chr(int(match.group(1)[1:], 16))
        except (ValueError, OverflowError):
            return match.group(0)

    return GRANT_KEY.search(unicodedata.normalize("NFKC", YAML_ESCAPE.sub(decode, line))) is not None


def _grants(text: str, where: str) -> List[str]:
    """Every ``allowed_tools`` entry in a YAML text: an inline list, a block list or a single scalar, on a line
    ``GRANT_LINE`` reads. It fails closed: a value it cannot parse, any other line that names the grant key
    (``_names_grant_key``: other YAML key forms, a byte-order mark before it), and a line that does so once an escaped
    line break joins it to the next, raise ``Refusal`` (``unreadable_grant``), because an unread grant cannot be shown
    to be safe."""
    lines = text.splitlines()
    for number, line in enumerate(lines, 1):
        if not GRANT_LINE.match(line) and _names_grant_key(line):
            raise _unreadable(where, "line %d names allowed_tools in a form the grant check does not parse" % number)
    if any(_names_grant_key(line) for line in set(ESCAPED_BREAK.sub("", text).splitlines()) - set(lines)):
        raise _unreadable(where, "a line joined to the next by an escaped line break names allowed_tools")
    found: List[str] = []
    for number, line in enumerate(lines):
        match = GRANT_LINE.match(line)
        if not match:
            continue
        indent, value = len(match.group(1)), match.group(2)
        if value.startswith("["):
            if not value.endswith("]"):
                raise _unreadable(where, "allowed_tools is not a one-line list")
            found += [item.strip().strip("'\"") for item in value[1:-1].split(",") if item.strip()]
        elif value:
            found.append(value.strip("'\""))
        else:
            for following in lines[number + 1:]:
                if not following.strip():
                    continue
                if len(following) - len(following.lstrip()) <= indent and not following.lstrip().startswith("- "):
                    break
                if not following.lstrip().startswith("- "):
                    raise _unreadable(where, "allowed_tools holds a line that is not a list item")
                found.append(following.lstrip()[2:].strip().strip("'\""))
    return found


def _is_case(path: Path) -> bool:
    return path.is_dir() and ((path / "prompt.md").is_file() or (path / "case.yaml").is_file())


def check_cases(eval_dir: Path, case_glob: Optional[str]) -> List[Path]:
    """The case folders under ``eval_dir`` whose name matches ``case_glob`` (all of them for None), sorted. Raises
    ``Refused`` when any case, selected or not, grants a forbidden tool or a grant that cannot be read, or when the
    directory holds a symbolic link."""
    selected: List[Path] = []
    for root, dirs, files in os.walk(str(eval_dir), followlinks=False):
        base = Path(root)
        for name in dirs + files:
            if (base / name).is_symlink():
                raise Refused("%s: a symbolic link in the eval directory; refusing" % (base / name).relative_to(eval_dir))
        if base == eval_dir or not _is_case(base):
            continue
        rel = str(base.relative_to(eval_dir))
        texts = []
        if (base / "prompt.md").is_file():
            where = rel + "/prompt.md"
            texts.append((_prompt_head(_case_text(base / "prompt.md", where), where), where))
        if (base / "case.yaml").is_file():
            texts.append((_case_text(base / "case.yaml", rel + "/case.yaml"), rel + "/case.yaml"))
        for text, where in texts:
            for grant in _grants(text, where):
                tool = grant.split("(", 1)[0].strip()
                if tool in FORBIDDEN_TOOLS or tool.startswith("mcp__") or not TOOL_NAME.match(tool):
                    raise Refused("%s grants %s; the evaluation CLI gives its runs the key through the environment, so "
                                  "only read-only tools may be granted" % (where, grant))
        if case_glob is None or fnmatch.fnmatchcase(base.name, case_glob):
            selected.append(base)
    return sorted(selected)


def _set_key(case_dir: Path, key: str, line: str) -> None:
    """Sets the case's top-level ``key`` to ``line`` (the whole ``key: value`` line) in ``prompt.md``'s frontmatter (which
    wins over ``case.yaml``), or in ``case.yaml`` when the case has no ``prompt.md``."""
    prompt, case = case_dir / "prompt.md", case_dir / "case.yaml"
    existing = re.compile(r"(?m)^%s\s*:.*$" % re.escape(key))
    if prompt.is_file():
        text = prompt.read_text(encoding="utf-8")
        head = _frontmatter(text)
        if not head and not text.startswith("---\n"):
            text = "---\n%s\n---\n%s" % (line, text)
        elif existing.search(head):
            text = "---\n" + existing.sub(lambda _m: line, head, count=1) + text[4 + len(head):]
        else:
            text = "---\n%s\n%s" % (line, text[4:])
        prompt.write_text(text, encoding="utf-8")
    elif case.is_file():
        text = case.read_text(encoding="utf-8")
        if existing.search(text):
            text = existing.sub(lambda _m: line, text, count=1)
        else:
            text = text.rstrip("\n") + "\n" + line + "\n"
        case.write_text(text, encoding="utf-8")


def set_runs(case_dir: Path, runs: int) -> None:
    """Sets the case's ``runs:`` to ``runs`` (see ``_set_key``)."""
    _set_key(case_dir, "runs", "runs: %d" % runs)


def set_plugins(case_dir: Path, export_root: Path, names: Sequence[str]) -> None:
    """Sets the case's ``plugins:`` to the export's root (the suite) and each staged collection
    (``plugin-evals/_with/<name>``), each relative to the case. The key replaces the default, the nearest enclosing plugin,
    so the suite is named first to stay loaded."""
    folders = [export_root] + [export_root / CASES_ROOT / WITH_ROOT / name for name in names]
    relative = [os.path.relpath(str(folder), str(case_dir)).replace(os.sep, "/") for folder in folders]
    _set_key(case_dir, "plugins", "plugins: " + json.dumps(relative))


# -- the stage cap ----------------------------------------------------------------------------------------------------

def _kind(case: Path) -> str:
    return Path(case).name.split("-", 1)[0]


def stage_units(lines: Sequence[Dict[str, Any]], stage: str) -> Dict[str, float]:
    """Per case kind, the largest ``cost_usd / (len(cases) * runs)`` among the ``end`` lines of ``stage`` whose cases are all
    of that kind (a case's kind is its name up to the first ``-``). Lines with an unknown or unreadable cost, no cases or no
    runs are skipped."""
    units: Dict[str, Decimal] = {}
    for line in lines:
        if line.get("event") != "end" or line.get("stage") != stage:
            continue
        names, runs = line.get("cases"), line.get("runs")
        cost = None if line.get("cost_unknown") else _amount(line.get("cost_usd"))
        if (cost is None or not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names)
                or isinstance(runs, bool) or not isinstance(runs, int) or runs <= 0):
            continue
        kinds = {n.split("-", 1)[0] for n in names}
        if len(kinds) != 1:
            continue
        unit = Decimal(repr(cost)) / (len(names) * runs)
        kind = kinds.pop()
        if kind not in units or unit > units[kind]:
            units[kind] = unit
    return {kind: float(unit) for kind, unit in units.items()}


def projection(cases: Sequence[Path], runs: int, units: Mapping[str, float]) -> float:
    """What the run is projected to cost: per case, ``runs`` times the larger of ``CASE_PROJECTION_USD`` for its kind and
    ``units`` (the stage's measured unit, ``stage_units``) for it. An estimate, not a bound. Raises ``Refusal``
    (``stage_cap_reached``) for a case of a kind with no projection, which cannot be shown to fit the stage cap."""
    total = Decimal(0)
    for case in cases:
        kind = _kind(case)
        if kind not in CASE_PROJECTION_USD:
            raise Refusal("stage_cap_reached", "stage_cap_reached: %s is a case of kind %r, which has no projection in "
                          "CASE_PROJECTION_USD, so the run's projection cannot be made" % (Path(case).name, kind))
        total += runs * max(Decimal(repr(CASE_PROJECTION_USD[kind])), Decimal(repr(units.get(kind, 0))))
    return float(total)


def stage_spend(ledger_lines: Sequence[Mapping[str, Any]], stage: str) -> Optional[float]:
    """What the stage has cost: the sum of ``cost_usd`` over every ``end`` line whose ``stage`` is ``stage``, or None
    when any of them has an unknown cost (``cost_unknown``, or a ``cost_usd`` that is not a finite amount of at least
    0)."""
    total = Decimal(0)
    for line in ledger_lines:
        if line.get("event") != "end" or line.get("stage") != stage:
            continue
        cost = None if line.get("cost_unknown") else _amount(line.get("cost_usd"))
        if cost is None:
            return None
        total += Decimal(repr(cost))
    return float(total)


def check_stage(ledger_lines: Sequence[Mapping[str, Any]], stage: str, projected: float, cap: float) -> float:
    """What is left of the stage cap ``cap`` once the stage's spend is taken off. Raises ``Refusal``
    (``stage_cap_reached``) when that spend is unknown, or when it plus ``projected`` passes ``cap``."""
    spend = stage_spend(ledger_lines, stage)
    if spend is None:
        raise Refusal("stage_cap_reached", "stage_cap_reached: stage %s holds a run of unknown cost, so its spend "
                      "cannot be shown under the stage cap of %.4f USD; a person must look before more runs"
                      % (stage, cap))
    if round(spend + projected, 6) > cap:
        raise Refusal("stage_cap_reached", "stage_cap_reached: %.4f USD spent in stage %s and %.4f USD projected for "
                      "this run pass the stage cap of %.4f USD" % (spend, stage, projected, cap))
    return float(Decimal(repr(cap)) - Decimal(repr(spend)))


# -- the export -------------------------------------------------------------------------------------------------------

def _git_env(home: Path) -> Dict[str, str]:
    return {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(home)}


def export(rev: str, target: Path, home: Path) -> str:
    """Extracts ``git archive`` of ``rev`` into ``target``; returns the commit. ``SystemExit(2)`` for a bad revision."""
    if rev.startswith("-"):
        raise usage_error("--commit must name a revision")
    found = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--verify", "--quiet", rev + "^{commit}"],
                           env=_git_env(home), capture_output=True, text=True, timeout=60)
    if found.returncode != 0:
        raise usage_error("--commit %s is not a commit of %s" % (rev, REPO))
    sha = found.stdout.strip()
    archive = subprocess.run(["git", "-C", str(REPO), "archive", "--format=tar", sha], env=_git_env(home),
                             capture_output=True, timeout=300)
    if archive.returncode != 0:
        raise usage_error("git archive failed for %s" % sha)
    target.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(archive.stdout), mode="r:") as tar:
        if hasattr(tarfile, "data_filter"):     # 3.12+, and the security releases of earlier versions
            tar.extractall(str(target), filter="data")
        else:
            tar.extractall(str(target))
    return sha


# Run with ``-I -c`` and the arguments ROOT SKILL TABLE: what ROOT's own tools/build_evals.py makes of TABLE, as JSON.
RENDER = """
import importlib.util, json, sys
from pathlib import Path
root, skill = Path(sys.argv[1]), sys.argv[2]
spec = importlib.util.spec_from_file_location("qa_build_evals", str(root / "tools" / "build_evals.py"))
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
table, skills = json.loads((root / sys.argv[3]).read_text(encoding="utf-8")), builder.catalog_skills(root)
problems = ["the export has no catalog"] if skills is None else builder.table_problems(table, skill, skills, held_out=True)
print(json.dumps({"problems": problems, "cases": {} if problems else builder.render_cases(table)}))
"""
RENDER_TIMEOUT = 60
CASE_FILE = re.compile(r"[A-Za-z0-9][\w.-]*(?:/[A-Za-z0-9][\w.-]*)+\Z")


def held_out_cases(export_root: Path, skill: str, name: str) -> Dict[str, str]:
    """``{path under the eval directory: text}`` of the cases of the export's held-out table ``name``, rendered by the
    export's ``tools/build_evals.py`` in a process of its own (``RENDER``), which gets no key and whose answer is data.
    ``SystemExit(2)`` when either file is absent or a link, the table is not well formed, or that process fails or answers
    anything else; the message quotes no prompt."""
    path = export_root / "skills" / skill / "evals" / name
    where = "skills/%s/evals/%s" % (skill, name)
    if path.is_symlink() or not path.is_file():
        raise usage_error("%s is not a regular file of the export" % where)
    source = export_root / "tools" / "build_evals.py"
    if source.is_symlink() or not source.is_file():
        raise usage_error("tools/build_evals.py is not a regular file of the export")
    try:
        json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise usage_error("%s: not readable JSON (%s)" % (where, type(exc).__name__))
    failed = "the export's tools/build_evals.py cannot render %s: " % where
    with tempfile.TemporaryDirectory(prefix="qa-plugin-eval-render-") as home:
        try:                                   # -B: the export holds the commit's files only
            done = subprocess.run([sys.executable, "-I", "-B", "-c", RENDER, str(export_root), skill, where], cwd=home,
                                  env=clean_env(Path(home), Path(home)), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, timeout=RENDER_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise usage_error(failed + type(exc).__name__)
    if done.returncode != 0:
        raise usage_error(failed + "it ended with exit code %d" % done.returncode)
    try:
        answer = json.loads(done.stdout.decode("utf-8"))
        problems, cases = answer["problems"], answer["cases"]
        fits = (isinstance(problems, list) and isinstance(cases, dict) and bool(problems or cases)
                and all(CASE_FILE.match(rel) and isinstance(text, str) for rel, text in cases.items()))
    except (ValueError, KeyError, TypeError, RecursionError):
        fits = False
    if not fits:
        raise usage_error(failed + "its answer is not a set of case files")
    if problems:
        raise usage_error("%s: %s" % (where, "; ".join(str(problem) for problem in problems)))
    return cases


def unpaid_graders(cases: Path) -> Dict[str, Set[str]]:
    """Per case folder under ``cases``, the names of its ``graders/*.md`` whose frontmatter states a type of ``UNPAID_TYPES``.
    A file that is a link, cannot be read or states no such type is left out: nothing shows that it costs nothing."""
    found: Dict[str, Set[str]] = {}
    for path in sorted(cases.glob("*/graders/*.md")):
        try:
            text = "" if path.is_symlink() or not path.is_file() else path.read_bytes().decode("utf-8")
        except (OSError, ValueError):
            continue
        types = GRADER_TYPE.findall(_frontmatter(text))
        if len(types) == 1 and types[0] in UNPAID_TYPES:
            found.setdefault(path.parent.parent.name, set()).add(path.stem)
    return found


def stage(export_root: Path, skill: str, held_out: Optional[str] = None) -> Dict[str, Any]:
    """Copies the skill's cases (or renders those of its ``held_out`` table) to ``plugin-evals/<skill>/``, removes every
    ``skills/*/evals/`` and writes the root manifest when there is none. ``SystemExit(2)`` when the skill has no plugin eval
    cases, or no such held-out table. ``unpaid`` in what it returns is ``unpaid_graders`` of the staged cases."""
    source = export_root / "skills" / skill / "evals" / "plugin"
    if not source.is_dir() or source.is_symlink():
        raise usage_error("skills/%s/evals/plugin is not in the export: no such skill, or it has no plugin eval cases" % skill)
    cases = export_root / CASES_ROOT / skill
    if held_out is None:
        shutil.copytree(str(source), str(cases), symlinks=True, ignore=shutil.ignore_patterns("prompts.json", "results"))
    else:
        for name, text in held_out_cases(export_root, skill, held_out).items():
            target = cases / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text.encode("utf-8"))
    removed = sorted(export_root.glob("skills/*/evals"))
    for directory in removed:
        if directory.is_symlink() or not directory.is_dir():
            directory.unlink()
        else:
            shutil.rmtree(str(directory))
    manifest = export_root / ".claude-plugin" / "plugin.json"
    written = not manifest.exists()
    if written:
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({"name": PLUGIN_NAME}) + "\n", encoding="utf-8")
    return {"cases": cases, "eval_dir": "%s/%s" % (CASES_ROOT, skill), "evals_removed": len(removed),
            "manifest_written": written, "unpaid": unpaid_graders(cases)}


class _NotStaged(Exception):
    """Why an allow-listed file cannot be staged."""


def _single_file_bytes(path: str) -> bytes:
    """The bytes of ``path``, one regular file with one link, read without following a link; ``_NotStaged`` for anything
    else: what a staged file holds reaches a model's context, so it must be the collection's own and nobody else's."""
    if not stat.S_ISREG(os.lstat(path).st_mode):           # checked before opening: opening a device can have effects
        raise _NotStaged("is not a regular file")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    try:
        opened = os.fstat(fd)                              # the file that is read, whatever the path names by now
        if not stat.S_ISREG(opened.st_mode):
            raise _NotStaged("is not a regular file")
        if opened.st_nlink > 1:
            raise _NotStaged("has more than one link")
        chunks = []
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
    finally:
        os.close(fd)


def collection_digest(files: Mapping[str, bytes]) -> str:
    """SHA-256 over, for each staged file in sorted path order, its path, a NUL byte, the SHA-256 hex digest of its bytes
    and a newline."""
    total = hashlib.sha256()
    for rel in sorted(files):
        total.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(files[rel]).hexdigest().encode("ascii") + b"\n")
    return total.hexdigest()


def read_collection(given: str) -> Dict[str, Any]:
    """The skill text of a collection given to ``--with-plugin``, read once, before anything is exported: ``name`` (the
    folder's name up to any ``@``), ``source`` (its path from the repository root), ``files`` (``{relative path: bytes}``
    of each regular file matching ``STAGED_SKILL_TEXT``) and ``sha256`` (``collection_digest``). ``SystemExit(2)``, with
    the reason, unless every rule holds: the folder lies strictly under the repository's ``.superpowers/collisions/``; no
    component of its path is a symbolic link (its absolute and resolved paths are the same); nothing inside it is a
    symbolic link, staged or not; it can be listed and read; each entry matching ``STAGED_SKILL_TEXT`` is a regular file with
    one link, so a folder at such a path is refused, not passed over; it holds a ``skills/*/SKILL.md``; and its name is a
    plugin name other than the suite's, letter case aside.
    Downloaded content is data: no file of it is run, and only skill text is copied."""
    def refused(reason: str) -> SystemExit:
        return usage_error("--with-plugin %s: %s" % (given, reason))

    absolute, real = os.path.abspath(given), os.path.realpath(given)
    if unicodedata.normalize("NFC", absolute) != unicodedata.normalize("NFC", real):
        raise refused("a symbolic link in its path; a collection is staged only from a path with no link in it")
    if not _inside(Path(real), REPO.joinpath(*COLLISIONS)):
        raise refused("the folder must lie strictly under the repository's %s/" % "/".join(COLLISIONS))
    if not os.path.isdir(real):
        raise refused("is not a folder")
    name = os.path.basename(real).split("@", 1)[0]
    if not PLUGIN_NAME_RULE.match(name) or ".." in name:
        raise refused("its staged name %r (the folder's name up to any '@') is not a plugin name: letters, digits, '.', "
                      "'_' or '-', starting with a letter or digit" % name)
    if name.casefold() == PLUGIN_NAME.casefold():
        raise refused("its staged name is the suite's own plugin name")
    unlisted: List[str] = []
    files: Dict[str, bytes] = {}
    try:
        for base, dirs, names in os.walk(real, onerror=lambda exc: unlisted.append(str(exc.filename)), followlinks=False):
            for entry in sorted(dirs + names):
                rel = os.path.relpath(os.path.join(base, entry), real).replace(os.sep, "/")
                if os.path.islink(os.path.join(base, entry)):
                    raise refused("%s inside it is a symbolic link; a collection is staged only when it holds none" % rel)
                if STAGED_SKILL_TEXT.match(rel):
                    try:
                        files[rel] = _single_file_bytes(os.path.join(base, entry))
                    except _NotStaged as exc:
                        raise refused("%s inside it %s; a collection is staged only when each of its skill files is one "
                                      "regular file with one link" % (rel, exc))
    except OSError as exc:
        raise refused("cannot be read (%s)" % type(exc).__name__)
    if unlisted:
        raise refused("a folder inside it cannot be listed")
    if not any(rel.endswith("/SKILL.md") for rel in files):
        raise refused("it holds no skills/*/SKILL.md that is a regular file")
    repo = unicodedata.normalize("NFC", str(REPO)).rstrip(os.sep)
    source = unicodedata.normalize("NFC", real)[len(repo) + 1:].replace(os.sep, "/")
    return {"name": name, "source": source, "files": files, "sha256": collection_digest(files)}


def stage_with(export_root: Path, collections: Sequence[Mapping[str, Any]]) -> None:
    """Writes each collection's staged files to ``plugin-evals/_with/<name>/`` of the export, beside the cases and outside
    the suite's ``skills/``, with a generated ``.claude-plugin/plugin.json`` that names it. Only the export (scratch) is
    written."""
    for item in collections:
        base = export_root / CASES_ROOT / WITH_ROOT / item["name"]
        for rel, data in sorted(item["files"].items()):
            target = base / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        manifest = base / ".claude-plugin" / "plugin.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({"name": item["name"]}) + "\n", encoding="utf-8")


def with_record(collections: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """What the end line records of each staged collection: its name, source, file count and digest."""
    return [{"name": c["name"], "source": c["source"], "files": len(c["files"]), "sha256": c["sha256"]} for c in collections]


# -- the CLI ----------------------------------------------------------------------------------------------------------

def clean_env(home: Path, config_dir: Path, key: Optional[str] = None) -> Dict[str, str]:
    """The whole environment of a ``claude`` call: nothing is copied from the caller but ``PATH`` (and the key, when
    given). The paid call gets the key here only on a host ``environ_exposed`` clears: ``_main`` refuses everywhere else
    before this is reached."""
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(home), "CLAUDE_CONFIG_DIR": str(config_dir),
           "DISABLE_TELEMETRY": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    if key is not None:
        env[KEY_VAR] = key
    return env


def missing_flags(exe: str, home: Path, config_dir: Path) -> List[str]:
    try:
        shown = subprocess.run([exe, "plugin", "eval", "--help"], env=clean_env(home, config_dir), stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=120)
        text = shown.stdout + shown.stderr
    except (OSError, subprocess.TimeoutExpired):
        text = ""
    return [flag for flag in ESSENTIAL_FLAGS if not re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(flag), text)]


def build_command(exe: str, export_root: Path, skill: str, args: argparse.Namespace, cap: str) -> List[str]:
    out = Path(args.out)
    command = [exe, "plugin", "eval", str(export_root), "--eval-dir", "%s/%s" % (CASES_ROOT, skill), "--ablation", "none",
               "--runs", str(args.runs), "--model", args.model, "--judge-model", args.judge_model, "--threshold", "0",
               "--no-publish", "--trust-plugin", "--json", str(out / "result.json"), "--output-dir", str(out / "results"),
               "--max-cost-usd", cap]
    if args.case:
        command += ["--case", args.case]
    return command


# -- the result -------------------------------------------------------------------------------------------------------

def _amount(value: Any) -> Optional[float]:
    """A cost or duration: a finite number of at least 0, as a float; else None, an integer too large for a float
    included."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) and number >= 0 else None


def _millis(seconds: Optional[float]) -> Optional[int]:
    if seconds is None:
        return None
    millis = seconds * 1000
    return int(round(millis)) if math.isfinite(millis) else None


def read_result(path: Path) -> Optional[Dict[str, Any]]:
    """The CLI's result, or None when it is missing or cannot be read; text the JSON reader gives up on, nesting deeper
    than it allows included, is unreadable."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError, MemoryError):
        return None
    return doc if isinstance(doc, dict) else None


def verdicts(doc: Dict[str, Any], unpaid: Optional[Mapping[str, Set[str]]] = None) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Per case: each run's grader results and verdict, and the result's shape problems. A grader whose name starts with
    ``OBSERVE_PREFIX`` is an observation: it is left out of the verdict, and the run's ``observed`` maps its name to
    whether it passed; the case's ``observed`` maps each such name to the number of its runs in which it passed. A run whose
    paid graders the CLI skipped is ``fail`` when a grader that ``unpaid`` (``unpaid_graders``) names for its case has ``passed:
    false``, a measured fail, and ``skipped`` otherwise. Any other run is ``pass`` when it has graders other than observations and
    every one of those passed, and ``fail`` otherwise. ``casesPassed`` and the CLI's own run ``passed`` are not used. A ``cases``,
    ``arms``, ``with``, run, ``graders`` or ``skippedPaidGraders`` value of an unexpected JSON type, or such an unpaid grader's
    ``passed`` that is not a boolean, is left out and named
    in the shape problems, which the run records as a failure; this never raises on a parsed JSON document."""
    shown: List[Dict[str, Any]] = []
    odd: List[str] = []
    cases = doc.get("cases")
    if not isinstance(cases, list):
        odd.append("cases is not a list")
        cases = []
    for i, case in enumerate(cases):
        if not isinstance(case, dict):
            odd.append("cases[%d] is not an object" % i)
            continue
        free = (unpaid or {}).get(case["name"], set()) if isinstance(case.get("name"), str) else set()
        arms = case.get("arms")
        made = arms.get("with") if isinstance(arms, dict) else None
        if not isinstance(made, list):
            odd.append("cases[%d].arms.with is not a list" % i)
            made = []
        runs = []
        for j, run in enumerate(made):
            where = "cases[%d].arms.with[%d]" % (i, j)
            if not isinstance(run, dict):
                odd.append(where + " is not an object")
                continue
            listed = run.get("graders")
            if not isinstance(listed, list):
                odd.append(where + ".graders is not a list")
                listed = []
            graders = [g for g in listed if isinstance(g, dict)]
            if len(graders) != len(listed):
                odd.append(where + ".graders holds a value that is not an object")
            skipped = run.get("skippedPaidGraders")
            if not (skipped is None or isinstance(skipped, bool)):
                odd.append(where + ".skippedPaidGraders is not a boolean")
            observed: Dict[str, bool] = {}
            deciding = []
            for grader in graders:
                name = grader.get("name")
                if isinstance(name, str) and name.startswith(OBSERVE_PREFIX):
                    observed[name] = grader.get("passed") is True
                else:
                    deciding.append(grader)
            if skipped is True:                     # a skipped grader is not a passed grader, nor a failed one
                measured = [g for g in deciding if isinstance(g.get("name"), str) and g["name"] in free]
                odd += ["%s: the grader %s's passed is not a boolean" % (where, g["name"]) for g in measured
                        if not isinstance(g.get("passed"), bool)]
                verdict = "fail" if any(g.get("passed") is False for g in measured) else "skipped"
            elif deciding and all(g.get("passed") is True for g in deciding):
                verdict = "pass"
            else:
                verdict = "fail"
            runs.append({"verdict": verdict, "passed": verdict == "pass", "error": run.get("error"),
                         "cost_usd": run.get("costUsd"), "judge_cost_usd": run.get("judgeCostUsd"),
                         "duration_seconds": run.get("durationSeconds"), "turns": run.get("turns"),
                         "skipped_paid_graders": skipped, "observed": observed, "graders": graders})
        names = sorted({name for r in runs for name in r["observed"]})
        shown.append({"name": case.get("name"), "runs_per_case": case.get("runsPerCase"), "runs": runs,
                      "passes": sum(1 for r in runs if r["verdict"] == "pass"),
                      "fails": sum(1 for r in runs if r["verdict"] == "fail"),
                      "skipped": sum(1 for r in runs if r["verdict"] == "skipped"),
                      "observed": {name: sum(1 for r in runs if r["observed"].get(name)) for name in names}})
    return shown, odd


def runs_differ(cases: Sequence[Dict[str, Any]], runs: int, selected: Sequence[str]) -> List[str]:
    """The cases that do not match the run asked for: each result case whose ``runsPerCase`` differs from ``runs`` or
    that made more runs, then each ``selected`` case the result does not hold, then each result case that was not
    selected (the end line's ``cases`` and the stage projection come from the selection). A result case whose name is
    not a string is named by its index."""
    names = [c["name"] if isinstance(c["name"], str) else "cases[%d]" % i for i, c in enumerate(cases)]
    differ = [name for name, c in zip(names, cases) if c["runs_per_case"] != runs or len(c["runs"]) > runs]
    differ += [name for name in selected if name not in names]
    differ += [name for name in names if name not in selected and name not in differ]
    return differ


def redact_value(value: Any, key: str, depth: int = 0) -> Any:
    """A copy of ``value`` with the key's forms replaced in every string it holds, keys of objects included. A list or
    object nested deeper than ``REDACT_DEPTH`` is replaced by ``DEEPER``, so neither this copy nor its JSON encoding can
    raise on a value nested however deep."""
    if isinstance(value, str):
        return redact(value, key)
    if isinstance(value, (list, dict)) and depth >= REDACT_DEPTH:
        return DEEPER
    if isinstance(value, list):
        return [redact_value(item, key, depth + 1) for item in value]
    if isinstance(value, dict):
        return {redact_value(k, key, depth + 1): redact_value(v, key, depth + 1) for k, v in value.items()}
    return value


def _mark_encoded(value: Any, key: str) -> Any:
    """``value`` (a ``redact_value`` copy) with each string whose own JSON encoding holds a form of the key replaced by
    the marker."""
    if isinstance(value, str):
        encoded = json.dumps(value).encode("utf-8")
        return MARKER if redact_bytes(encoded, key) != encoded else value
    if isinstance(value, list):
        return [_mark_encoded(item, key) for item in value]
    if isinstance(value, dict):
        return {_mark_encoded(k, key): _mark_encoded(v, key) for k, v in value.items()}
    return value


def json_bytes(value: Any, key: str, indent: Optional[int] = None) -> bytes:
    """``value`` as one JSON text (sorted keys) and a newline, encoded as UTF-8 and then passed through
    ``redact_bytes``. The value is copied by ``redact_value`` first. When a form of the key shows only once the text is
    encoded (the encoding's escapes next to key-form characters), each string whose encoding holds one is replaced by
    the marker and the text is encoded again, so it stays JSON; ``redact_bytes`` runs on the final bytes either way."""
    copy = redact_value(value, key)
    data = (json.dumps(copy, sort_keys=True, indent=indent) + "\n").encode("utf-8")
    if redact_bytes(data, key) != data:
        data = (json.dumps(_mark_encoded(copy, key), sort_keys=True, indent=indent) + "\n").encode("utf-8")
    return redact_bytes(data, key)


def append_bytes(path: Path, data: bytes) -> None:
    """Appends ``data`` (one line, already encoded and redacted) to ``path`` in one write, then syncs it, as the
    harness's ``append_line`` does."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)


def redact_tree(root: Path, key: str) -> Dict[str, List[str]]:
    """Replaces the key's forms in every regular file under ``root``. Symbolic links are listed, never followed. A
    directory that cannot be listed, a path that is not a regular file, and a file that cannot be read, redacted or
    written back are listed in ``unscanned`` with the reason, and the scan goes on past them. It never raises an
    ``Exception``."""
    redacted: List[str] = []
    links: List[str] = []
    unscanned: List[str] = []

    def rel(path: Any) -> str:
        try:
            return str(Path(path).relative_to(root))
        except (TypeError, ValueError):
            return str(path)

    def cannot_list(exc: OSError) -> None:
        unscanned.append("%s (cannot be listed: %s)" % (rel(exc.filename if exc.filename else root), type(exc).__name__))

    try:
        for base, dirs, files in os.walk(str(root), onerror=cannot_list, followlinks=False):
            for name in dirs + files:
                path = Path(base) / name
                try:
                    if path.is_symlink():
                        links.append(rel(path))
                    elif name not in files:
                        continue                    # a directory: the walk enters it
                    elif not path.is_file():
                        unscanned.append("%s (not a regular file)" % rel(path))
                    else:
                        data = path.read_bytes()
                        clean = redact_bytes(data, key)
                        if clean != data:
                            path.write_bytes(clean)
                            redacted.append(rel(path))
                except Exception as exc:            # one file's failure must not end the scan for the others
                    unscanned.append("%s (%s)" % (rel(path), type(exc).__name__))
    except Exception as exc:
        unscanned.append("%s (the scan stopped: %s)" % (rel(root), type(exc).__name__))
    return {"redacted": sorted(redacted), "links": sorted(links), "unscanned": sorted(unscanned)}


@contextlib.contextmanager
def held_signals(held: List[int]) -> Iterator[None]:
    """Holds ``HELD_SIGNALS`` for the block, adding each that arrives to ``held``, so none can cut the end line or the
    scan short; the caller delivers them again once it has reported."""
    def hold(signum: int, _frame: Any) -> None:
        held.append(signum)

    previous = {number: signal.signal(number, hold) for number in HELD_SIGNALS}
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


# -- main -------------------------------------------------------------------------------------------------------------

def parse(argv: Sequence[str]) -> argparse.Namespace:
    class Parser(argparse.ArgumentParser):
        def error(self, message: str) -> None:  # argparse exits 2 already; keep the message on stderr only
            emit("error: " + message, "", sys.stderr)
            raise SystemExit(2)

    p = Parser(description="Run one skill's claude plugin eval cases on an exported copy, under the ledger's budget "
                           "and a stage cap.")
    p.add_argument("--skill", required=True)
    p.add_argument("--case")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--model", required=True)
    p.add_argument("--judge-model", default=DEFAULT_JUDGE)
    p.add_argument("--budget-usd", required=True, type=float)
    p.add_argument("--ledger", required=True)
    p.add_argument("--stage", required=True)
    p.add_argument("--stage-cap-usd", required=True, type=float)
    p.add_argument("--out", required=True)
    p.add_argument("--commit", default="HEAD")
    p.add_argument("--with-plugin", action="append", default=[], metavar="DIR")
    p.add_argument("--held-out", metavar="FILE")
    args = p.parse_args(list(argv))
    if not SKILL_NAME.match(args.skill):
        raise usage_error("--skill must be a skill directory name")
    if args.case is not None and (not args.case or "/" in args.case or args.case.startswith("-")):
        raise usage_error("--case must be a case-name glob")
    if args.held_out is not None and not HELD_OUT_NAME.match(args.held_out):
        raise usage_error("--held-out must name a heldout-<name>.json table of the skill's evals folder")
    if not 1 <= args.runs <= 50:
        raise usage_error("--runs must be between 1 and 50")
    if not (math.isfinite(args.budget_usd) and args.budget_usd > 0):
        raise usage_error("--budget-usd must be a positive number")
    if not STAGE_NAME.match(args.stage):
        raise usage_error("--stage must name a stage: a letter or digit, then letters, digits, '.', '_' or '-', at "
                          "most 64 characters")
    if not (math.isfinite(args.stage_cap_usd) and args.stage_cap_usd > 0):
        raise usage_error("--stage-cap-usd must be a positive number")
    for name in ("model", "judge_model"):
        if not getattr(args, name) or getattr(args, name).startswith("-"):
            raise usage_error("--%s must name a model" % name.replace("_", "-"))
    out = Path(args.out).resolve()                  # symbolic links resolved, so a link cannot lead the output elsewhere
    allowed, skills = (REPO / ".superpowers").resolve(), (REPO / "skills").resolve()
    if not _inside(out, allowed) or _inside(out, skills, or_equal=True):
        raise usage_error("--out must resolve to a directory under %s, never under %s" % (allowed, skills))
    args.out = str(out)
    args.collections = [read_collection(given) for given in args.with_plugin]   # each read once, before any export
    taken = [c["name"].casefold() for c in args.collections]         # letter case alone does not tell two folders apart
    for name in sorted({n for n in taken if taken.count(n) > 1}):
        raise usage_error("--with-plugin: two folders share the staged plugin name %r, letter case aside" % name)
    return args


def _inside(path: Path, parent: Path, or_equal: bool = False) -> bool:
    """Whether ``path`` is below ``parent`` (or is it, with ``or_equal``), comparing NFC forms: macOS keeps either
    Unicode form in a path, and the two resolved paths may come from different sources."""
    child, base = unicodedata.normalize("NFC", str(path)), unicodedata.normalize("NFC", str(parent))
    return (or_equal and child == base) or child.startswith(base.rstrip(os.sep) + os.sep)


def _on_signal(_signum: int, _frame: Any) -> None:
    raise KeyboardInterrupt()


def main(argv: Sequence[str]) -> int:
    """The command line's entry point: ``_main`` with ``environ_exposed`` as the host check, always."""
    return _main(argv, environ_exposed)


def _main(argv: Sequence[str], exposed: Callable[[], bool]) -> int:
    """The run, with the host check given as a Python callable. Only Python code that imports this module can pass
    another one (the tests pass one that answers False, because their Linux hosts are exposed); no argument, environment
    variable or file a caller controls reaches this parameter, and ``main``, the only entry point of the command line,
    always passes ``environ_exposed``."""
    signal.signal(signal.SIGTERM, _on_signal)   # before anything is created, so a SIGTERM always reaches a ``finally``
    if signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:   # a hang-up set to be ignored (nohup) stays ignored
        signal.signal(signal.SIGHUP, _on_signal)
    args = parse(argv)
    if in_quiet_window():
        return refuse(QUIET_MESSAGE, "quiet_window")
    if exposed():
        return refuse("key_reachable_by_read_tools: this host can show a process's environment as a file (a "
                      "procfs-class filesystem), and claude plugin eval gives its runs the key through the "
                      "environment, where a run holding read tools could reach it; refusing before anything is "
                      "exported", "key_reachable_by_read_tools")
    key = os.environ.get(KEY_VAR, "")
    if not key:
        return refuse("%s is not set. Evaluation runs are paid with an API key from that variable; set it yourself, the "
                      "wrapper never asks for, stores or creates one" % KEY_VAR)
    exe = shutil.which("claude")
    if exe is None:
        raise usage_error("the claude CLI is not on PATH")
    out = Path(args.out)
    if (out / "result.json").exists() or (out / "results").exists():
        raise usage_error("--out already holds a result; give each run a fresh directory")
    try:
        out.mkdir(parents=True, exist_ok=True)          # before the ledger's start line, which nothing may strand
    except OSError as exc:
        raise usage_error("--out cannot be created: %s" % exc)
    tmp = Path(tempfile.mkdtemp(prefix="qa-plugin-eval-"))
    try:
        for name in ("home", "config", "probe-home", "probe-config", "work"):
            (tmp / name).mkdir()
        export_root = tmp / PLUGIN_NAME
        sha = export(args.commit, export_root, tmp / "home")
        staged = stage(export_root, args.skill, args.held_out)
        try:
            selected = check_cases(staged["cases"], args.case)
            if not selected:
                raise usage_error("no case of %s matches --case %s" % (args.skill, args.case))
            projection(selected, args.runs, {})       # a kind with no projection refuses before anything is spent
        except Refused as exc:
            return refuse(str(exc), getattr(exc, "kind", None), key)
        stage_with(export_root, args.collections)
        for case in check_cases(staged["cases"], None):
            set_runs(case, args.runs)
            if args.collections:
                set_plugins(case, export_root, [c["name"] for c in args.collections])
        missing = missing_flags(exe, tmp / "probe-home", tmp / "probe-config")
        if missing:
            return refuse("the installed claude CLI's plugin eval does not list %s; refusing to run without them"
                          % ", ".join(missing), None, key)
        return _run(args, key, exe, tmp, export_root, sha, staged, [c.name for c in selected], out, selected)
    finally:
        shutil.rmtree(str(tmp), ignore_errors=True)


def _run(args: argparse.Namespace, key: str, exe: str, tmp: Path, export_root: Path, sha: str, staged: Dict[str, Any],
         cases: List[str], out: Path, selected: Sequence[Path]) -> int:
    ledger = Ledger(Path(args.ledger))
    run_id = uuid.uuid4().hex[:12]
    case_id = "plugin-eval:" + args.skill
    try:
        with ledger.locked():
            if in_quiet_window():
                return refuse(QUIET_MESSAGE, "quiet_window")
            records = ledger.read()
            projected = projection(selected, args.runs, stage_units(records, args.stage))
            stage_left = check_stage(records, args.stage, projected, args.stage_cap_usd)
            cap = run_cap(min(check_budget(records, args.budget_usd), stage_left))
            command = build_command(exe, export_root, args.skill, args, cap)
            start = {"event": "start", "run_id": run_id, "timestamp": now_utc(), "case_id": case_id,
                     "config": "plugin-eval", "model": args.model, "stage": args.stage,
                     "held_out": getattr(args, "held_out", None)}
            append_bytes(ledger.path, json_bytes(start, key))
    except Refused as exc:
        return refuse(str(exc), getattr(exc, "kind", None), key)
    outcome = _harness.execute(command, "", tmp / "work", WALL_TIMEOUT, clean_env(tmp / "home", tmp / "config", key))
    pending = outcome.pop("pending", None)
    held: List[int] = []
    try:
        with held_signals(held):               # nothing cuts the end line or the scan short
            try:
                written = _record(args, key, tmp, sha, staged, cases, out, ledger, run_id, case_id, command, outcome,
                                  projected)
            finally:                           # every file under DIR, the CLI's included, on every path
                scan = redact_tree(out, key)
                for path in scan["unscanned"]:
                    emit("NOT SCANNED FOR THE KEY, check it before sharing anything under --out: %s" % path, key,
                         sys.stderr)
                if scan["links"]:
                    emit("symbolic links under --out, not followed: %s" % ", ".join(scan["links"]), key, sys.stderr)
    finally:
        for number in sorted(set(held)):       # a termination signal that arrived meanwhile, delivered now
            signal.raise_signal(number)
    if written is None:                        # the ledger line was not written; its record is on stderr
        return 1
    status, shown, cost, problems = written
    if scan["unscanned"]:
        problems.append("%d path(s) under --out not scanned for the key" % len(scan["unscanned"]))
    if scan["links"]:
        problems.append("%d symbolic link(s) under --out not followed" % len(scan["links"]))
    for problem in problems:
        emit(problem + " (the ledger line was written)", key, sys.stderr)
    summary = {"run_id": run_id, "status": status, "stage": args.stage, "held_out": getattr(args, "held_out", None),
               "cost_usd": cost, "cost_unknown": cost is None,
               "out": str(out), "redacted_files": scan["redacted"], "unscanned": scan["unscanned"],
               "cases": [{"name": c["name"], "runs": len(c["runs"]), "passes": c["passes"], "fails": c["fails"],
                          "skipped": c["skipped"], "observed": c["observed"]} for c in shown]}
    write_out(json_bytes(summary, key), key)
    if pending is not None and not isinstance(pending, KeyboardInterrupt):
        raise pending
    return 0 if status == "ok" and not problems else 1


def counts_of(shown: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    """How many runs of ``shown`` have each verdict."""
    return {verdict: sum(1 for c in shown for r in c["runs"] if r["verdict"] == verdict)
            for verdict in ("pass", "fail", "skipped")}


def _end_record(args: argparse.Namespace, tmp: Path, sha: str, staged: Dict[str, Any], cases: List[str], out: Path,
                run_id: str, case_id: str, command: List[str], outcome: Dict[str, Any],
                projected: float) -> Tuple[str, List[Dict[str, Any]], Optional[float], Dict[str, Any]]:
    """The run's status, cases, cost and ``end`` record, from the outcome and the CLI's result."""
    doc = None if outcome["interrupted"] else read_result(out / "result.json")
    cost = _amount(doc.get("costUsd")) if doc is not None else None
    duration = _amount(doc.get("durationSeconds")) if doc is not None else None
    shown, odd = verdicts(doc, staged.get("unpaid")) if doc is not None else ([], [])
    mismatched = runs_differ(shown, args.runs, cases)
    reported = [r["error"] for c in shown for r in c["runs"] if r["error"]]
    stops = [e for e in reported if isinstance(e, str) and TURN_LIMIT.search(e)]
    errors = [e for e in reported if not (isinstance(e, str) and TURN_LIMIT.search(e))]
    if outcome["interrupted"]:
        status = "interrupted"
    elif outcome["timed_out"]:
        status = "timeout"
    elif doc is None or cost is None or odd:
        status = "failed"
    elif mismatched:
        status = "runs_mismatch"
    elif doc.get("partial") is True:
        status = "partial"
    elif outcome["exit_code"] != 0 or errors:
        status = "failed"
    else:
        status = "ok"
    counts = counts_of(shown)
    record = {"event": "end", "run_id": run_id, "timestamp": now_utc(), "case_id": case_id, "config": "plugin-eval",
              "model": args.model, "judge_model": args.judge_model, "engine": "claude plugin eval", "skill": args.skill,
              "stage": args.stage, "stage_cap_usd": args.stage_cap_usd, "projected_usd": projected,
              "case_glob": args.case, "held_out": getattr(args, "held_out", None), "cases": cases, "runs": args.runs,
              "commit": sha, "exit_code": outcome["exit_code"],
              "partial": doc.get("partial") if doc is not None else None,
              "partial_reason": doc.get("partialReason") if doc is not None else None,
              "cost_usd": cost, "cost_unknown": cost is None, "duration_ms": _millis(duration),
              "wall_ms": outcome["wall_ms"], "timed_out": outcome["timed_out"], "status": status, "verdicts": counts,
              "shape_problems": odd, "runs_mismatch": mismatched, "run_errors": len(errors),
              "max_turns_stops": len(stops),
              "claude_version": doc.get("claudeVersion") if doc is not None else None,
              "swept_pids": len(outcome["swept"]), "sweeper_blind": outcome["sweeper_blind"],
              "staging": {"eval_dir": staged["eval_dir"], "evals_removed": staged["evals_removed"],
                          "manifest_written": staged["manifest_written"]},
              "with_plugins": with_record(getattr(args, "collections", [])),
              "command": [a.replace(str(tmp), "<tmp>") for a in command[1:]]}
    return status, shown, cost, record


def _record(args: argparse.Namespace, key: str, tmp: Path, sha: str, staged: Dict[str, Any], cases: List[str], out: Path,
            ledger: Any, run_id: str, case_id: str, command: List[str], outcome: Dict[str, Any],
            projected: float) -> Optional[Tuple[str, List[Dict[str, Any]], Optional[float], List[str]]]:
    """Writes the run's ``end`` line, then its evidence. Returns the status, the cases, the cost and the evidence
    problems, or None when the ``end`` line could not be written (its redacted record is then printed on stderr). An
    error while the record is built still writes an ``end`` line: a minimal one, with an unknown cost and the error's
    type as ``record_error``, which refuses later runs until a person looks."""
    try:
        status, shown, cost, record = _end_record(args, tmp, sha, staged, cases, out, run_id, case_id, command, outcome,
                                                  projected)
        line = json_bytes(record, key)         # it copies text from the CLI's result, and the ledger is outside DIR
    except Exception as exc:                   # the paid run's end line is written whatever the result held
        status, shown, cost = "failed", [], None
        line = json_bytes({"event": "end", "run_id": run_id, "timestamp": now_utc(), "case_id": case_id,
                           "config": "plugin-eval", "model": args.model, "engine": "claude plugin eval",
                           "skill": args.skill, "stage": args.stage, "held_out": getattr(args, "held_out", None),
                           "cases": cases, "runs": args.runs, "commit": sha,
                           "exit_code": outcome.get("exit_code"), "cost_usd": None, "cost_unknown": True,
                           "status": status, "with_plugins": with_record(getattr(args, "collections", [])),
                           "record_error": type(exc).__name__}, key)
    try:                                       # first the ledger line, before anything that can fail
        append_bytes(ledger.path, line)
    except OSError as exc:
        emit("LEDGER WRITE FAILED (%s); the record follows so the spend is not lost:\n%s"
             % (exc, line.decode("utf-8").rstrip("\n")), key, sys.stderr)
        return None
    problems: List[str] = []
    try:
        if (out / "costs.jsonl").resolve() != ledger.path.resolve():
            append_bytes(out / "costs.jsonl", line)
        (out / "cli-stdout.txt").write_bytes(redact_bytes(outcome["stdout"].encode("utf-8", "backslashreplace"), key))
        (out / "cli-stderr.txt").write_bytes(redact_bytes(outcome["stderr"].encode("utf-8", "backslashreplace"), key))
        (out / "summary.json").write_bytes(json_bytes({"run_id": run_id, "skill": args.skill,
                                                       "held_out": getattr(args, "held_out", None), "status": status,
                                                       "cost_usd": cost, "verdicts": counts_of(shown), "cases": shown},
                                                      key, indent=2))
    except Exception as exc:                   # the end line is written; evidence that cannot be saved is said
        problems.append("evidence not fully saved: %s" % type(exc).__name__)
    return status, shown, cost, problems


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
