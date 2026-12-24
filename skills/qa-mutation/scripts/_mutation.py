"""Shared helpers of the qa-mutation converters: write a mutation-testing-report-schema document that the kernel's own parser
accepts, or refuse with one JSON error. Standard library only, plus the vendored kernel.

The report is written only under ``.qa/work/`` or ``.qa/evidence/`` of the workspace the command runs in (the one that holds the
current directory, so the project's own from inside a suite worktree; the current directory where there is none), through no
link, by the kernel's atomic write. Every file the tool's output leads to is read inside its own root and up to a limit.

A converter never invents a status: it maps the one the tool recorded through a table fixed from the tool's pinned version.
It never runs a mutant and never judges one; the score it prints is the schema's formula over the statuses it wrote, and the
kernel computes the same number again when the report is ingested.
"""
from __future__ import annotations

import json
import os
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

from qa.ingest import ReportInvalid  # noqa: E402
from qa.ingest import mutation as kernel_mutation  # noqa: E402
from qa.ingest import xmlsafe  # noqa: E402
from qa import workspace  # noqa: E402
from qa.errors import QaError  # noqa: E402

SCHEMA_VERSION = "1.0"           # as StrykerJS writes it; the kernel reads schema versions 1 and 2
THRESHOLDS = {"high": 80, "low": 60}  # the schema's required thresholds, at StrykerJS's defaults; they judge nothing here
MAX_SOURCE = 2 << 20             # one original source file: the limit of qa-api-testing's route scan
MAX_TOOL_FILE = 50 << 20         # what a tool generated (PIT's XML, mutmut's copy with every mutant in it): far larger than a
                                 # source, so the size the kernel itself reads of one report by default
PARSE_ERRORS = (SyntaxError, ValueError, RecursionError, MemoryError)  # all that ast and json raise on text they cannot read


class Refusal(Exception):
    def __init__(self, code: str, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.code, self.message, self.detail = code, message, detail


def position(line: int, column: int) -> Dict[str, int]:
    return {"line": line, "column": max(1, column)}


def mib(limit: int) -> str:
    return "%d MiB" % (limit >> 20)


def read_file(path: Path, limit: int) -> bytes:
    """``path``'s bytes: a regular file of at most ``limit`` bytes, else an ``OSError`` whose text says which it was."""
    try:
        return workspace.read_limited(path, limit, follow=True)
    except workspace.FileTooLarge:
        raise OSError("over %s" % mib(limit)) from None
    except workspace.FileRefused:
        raise OSError("not a regular file") from None


def leaves(root: Path, path: Path) -> bool:
    """Whether ``path``, with every link followed, lies outside ``root``."""
    real = os.path.realpath(str(root))
    return os.path.commonpath([real, os.path.realpath(str(path))]) != real


def out_path(text: str) -> Path:
    """Where the report goes, or a refusal: a file under ``.qa/work/`` or ``.qa/evidence/`` of the workspace, through no link."""
    try:
        root = workspace.find_workspace(Path.cwd()).root
    except QaError as exc:
        if exc.code != "no_workspace":
            raise Refusal("invalid_out", "the workspace here cannot be used: %s" % exc, out=text)
        root = Path.cwd().resolve()
    given = Path(os.path.abspath(text))
    target = Path(os.path.realpath(str(given.parent))) / given.name  # the workspace's own path may be reached through a link
    allowed = [root / ".qa" / "work", root / ".qa" / "evidence"]
    if not any(place in target.parents for place in allowed):
        raise Refusal("invalid_out", "the report is written only under .qa/work/ or .qa/evidence/ of the workspace", out=text)
    if os.path.lexists(str(target)) and (target.is_symlink() or not target.is_file()):
        raise Refusal("invalid_out", "--out is a link or not a regular file", out=text)
    return target


def write_report(text: str, data: bytes) -> None:
    try:
        out_path(text).parent.mkdir(parents=True, exist_ok=True)
        workspace.write_atomic(out_path(text), data)  # the directories now exist: the target is looked at again
    except OSError as exc:
        raise Refusal("not_written", "the report could not be written: %s" % type(exc).__name__, out=text)


def finish(files: Dict[str, Dict[str, Any]], out: str, tool: str, not_read: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    """Write the report to ``out`` once the kernel's parser accepts it; the summary to print. ``not_read``: the sources left out
    of the report, each with why; the summary names them when there are any."""
    out_path(out)  # a path the report may not go to is refused before the report is built
    if not any(entry["mutants"] for entry in files.values()):
        raise Refusal("no_mutation_data", "the tool's output names no mutant")
    doc = {"schemaVersion": SCHEMA_VERSION, "thresholds": dict(THRESHOLDS),
           "files": {path: files[path] for path in sorted(files) if files[path]["mutants"]}}
    data = (json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    try:
        summary = kernel_mutation.parse(data)
    except ReportInvalid as exc:
        raise Refusal("report_invalid", "the converted report is not one the kernel accepts: %s" % (exc.message or exc.code),
                      reason=exc.details.get("detail"))
    write_report(out, data)
    counts: Dict[str, int] = {}
    per_file: Dict[str, Dict[str, int]] = {}
    for m in summary.mutants:
        counts[m.status] = counts.get(m.status, 0) + 1
        per_file.setdefault(m.file, {})[m.status] = per_file.setdefault(m.file, {}).get(m.status, 0) + 1
    survivors: List[Dict[str, Any]] = [{"file": path, "id": m["id"], "line": m["location"]["start"]["line"],
                                        "description": m.get("description", m["mutatorName"])}
                                       for path, entry in doc["files"].items() for m in entry["mutants"]
                                       if m["status"] in ("Survived", "NoCoverage")]
    summary_of_run = {"ok": True, "tool": tool, "out": out, "files": len(doc["files"]), "mutants": len(summary.mutants),
            "statuses": {k: counts[k] for k in sorted(counts)}, "score": kernel_mutation.score(summary.mutants),
            "score_formula": "100 x (Killed + Timeout) / (Killed + Timeout + Survived + NoCoverage)",
            "by_file": {path: {"statuses": {k: c[k] for k in sorted(c)}, "score": kernel_mutation.score_of_counts(c)}
                        for path, c in sorted(per_file.items())},
            "undetected": survivors,
            "next": "ingest this file with the kernel (`ingest mutation <file> --from <EXE>`) before quoting any number"}
    if not_read:
        summary_of_run["sources_not_read"] = sorted(not_read, key=lambda item: item["file"])
    return summary_of_run


def parse_xml(data: bytes):
    """The document's root element, read by the kernel's hardened reader: no DOCTYPE, no entity, nothing fetched."""
    try:
        return xmlsafe.parse_xml(data)
    except ReportInvalid as exc:
        raise Refusal("report_invalid", "the XML cannot be read safely: %s" % exc.details.get("detail"))


def emit(body: Dict[str, Any]) -> None:
    print(json.dumps(body, indent=2, sort_keys=True, ensure_ascii=False))


def main_wrapper(run, argv: Optional[List[str]] = None) -> int:
    try:
        emit(run(argv))
        return 0
    except Refusal as exc:
        emit({"ok": False, "error": {"code": exc.code, "message": exc.message, **exc.detail}})
        return 2
