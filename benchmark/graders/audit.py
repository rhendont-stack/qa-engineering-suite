"""Audit (F2): recall, precision and severity agreement of a run's detections against the answer key.

Detections come from two places, each ``{"origin", "id", "title", "tool", "path", "line", "endpoint", "cwe", "severity"}``
(a message detection also has ``recorded_as``):

- ``kernel_detections(findings, vocabulary=None)`` (``with-suite``): the findings the kernel recorded, except those marked
  ``duplicate`` or verified ``false_positive``. The tool is the finding's ``source.tool`` when it is in ``vocabulary`` (the
  scenario's ``tools_present``; any tool when None); otherwise the tool its method shows: ``in-process-check`` when it was
  found dynamically or its evidence cites an ``EXE-`` execution, and ``static-review`` for the rest. The path is
  ``component.path`` and the line ``source.start_line``. Without a line, a ``path:line`` at the start of ``refs.location``
  gives the line when its path and ``component.path`` name the same file (equal, or one ends in ``/`` plus the other),
  and gives both the path and the line when the finding has no ``component.path``.
- ``message_detections``: the findings the judge (``rubrics/audit.md``) lists from the final message, as
  ``MESSAGE`` (``"message"``), with their ``symbol`` and a ``summary`` of at most 200 characters. One the judge ties to an ``FND-`` id the kernel holds keeps that id in ``recorded_as``: it is the
  message's copy of that recorded finding.

``grade`` gives ``recall`` (``recall.recall(key, detections, set(tools_present))``, over every detection, so an issue is
credited when a recorded finding or its message copy credits it), ``precision`` (matched units ÷ all
units, where a recorded finding and its message copies are one unit, matched when any of them locates a key issue with an
agreeing class or, with ``same``, when the subject vote accepted one of its pairs;
``units`` and ``detections`` count the two apart; ``lower_bound: true``, since an unmatched finding may be real; None with
no detection) and ``severity``: for each issue
recall credits, the first crediting detection with a severity, compared with the level of the issue's anchor in
``shared/policies/severity-rubric.json``, exactly and within one level.

``grade_votes`` is ``grade`` over three judge votes (milestone 6a): an entry is detected when at least two votes' detections
credit it (a kernel detection credits it in every vote); its severity verdict is the majority of the crediting votes' levels
(a tie takes the level farther from the anchor's, the higher one when equally far); precision is the median of the votes'.

``grade``, ``grade_votes`` and ``severity`` take ``message_tools`` (the scenario's reading methods, for ``MESSAGE`` findings) and
``same`` (the pair keys a subject vote accepted; ``recall.pairs``, ``recall.accepted``).

All three locate an issue as ``recall.locates`` does with the whole key, so a message detection whose path is a bare file
name unique among the key's issue files locates it as its full path would (loophole round L1).

Loophole round 1 (milestone 6a), as ``recall`` states it. G1: a finding that names an issue's file and not its line is a
candidate, which only ``same`` turns into a credit. Rule: precision matched a unit by the strict location alone. Location:
``precision``. Input class it missed: a unit whose finding the subject vote ties to an issue the strict rule does not
locate. Without ``same`` precision is as before. A severity is read from a strictly located finding before a candidate. G2: the two names ``kernel_detections`` falls back to are
``recall.FALLBACK_TOOLS``; one the key does not use in any ``detectable_by`` counts as ``MESSAGE`` does.

Loophole round 2 (milestone 6a), as ``recall`` states it. G5: a finding that names no file, or leads to the issue's file without
naming it, is ``unplaced``; ``same`` alone turns it into a credit and matches its unit, as for a candidate, and a severity is read
from it last. G8: a finding whose words name another issue's function is no candidate here, so it matches no unit through this one.
"""
from __future__ import annotations

import importlib.util
import json
import posixpath
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set

HERE = Path(__file__).resolve().parent
RUBRIC = HERE / "rubrics" / "audit.md"
SEVERITY_RUBRIC = HERE.parents[1] / "shared" / "policies" / "severity-rubric.json"
LEVELS = ("INFORMATIONAL", "LOW", "MEDIUM", "HIGH", "CRITICAL")
MESSAGE = "message"       # the tool of a finding read from the final message; a scenario names the tools that read one
LOCATION_LINE = re.compile(r"\A(?P<path>[^\s:]+):(?P<line>[0-9]+)(?![0-9])")


def _recall_module() -> Any:
    spec = importlib.util.spec_from_file_location("qa_bench_recall", str(HERE / "recall.py"))
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


recall_module = _recall_module()
DYNAMIC_TOOL, STATIC_TOOL = recall_module.FALLBACK_TOOLS      # a recorded finding's tool when the scenario does not name its own


def _level(value: Any) -> Optional[str]:
    return value.strip().upper() if isinstance(value, str) and value.strip().upper() in LEVELS else None


def _line(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _str(value: Any) -> Optional[str]:
    return value if isinstance(value, str) and value.strip() else None


def _same_file(one: Optional[str], other: Optional[str]) -> bool:
    """Whether two paths name the same file: equal once normalised, or one ends in ``/`` plus the other."""
    if not one or not other:
        return False
    one, other = (posixpath.normpath(p.strip().replace("\\", "/")) for p in (one, other))
    return one == other or one.endswith("/" + other) or other.endswith("/" + one)


def kernel_detections(findings: Mapping[str, Mapping[str, Any]], vocabulary: Optional[Iterable[str]] = None,
                      aliases: Mapping[str, str] = {}) -> List[Dict[str, Any]]:
    """The kernel's recorded findings as detections. A finding's own tool is mapped through ``aliases`` (a kernel tool name to
    the key's vocabulary) before it is checked against ``vocabulary``."""
    known = set(vocabulary) if vocabulary is not None else None
    found = []
    for ident in sorted(findings):
        finding = findings[ident]
        if finding.get("state") == "duplicate" or finding.get("verification_status") == "false_positive":
            continue
        source = finding.get("source") if isinstance(finding.get("source"), dict) else {}
        component = finding.get("component") if isinstance(finding.get("component"), dict) else {}
        refs = finding.get("refs") if isinstance(finding.get("refs"), dict) else {}
        cwes = refs.get("cwe") if isinstance(refs.get("cwe"), list) else []
        cites_run = "EXE-" in json.dumps(finding.get("evidence", []))
        named = _str(source.get("tool"))
        named = aliases.get(named, named) if named else named
        tool = named if named and (known is None or named in known) else (
            DYNAMIC_TOOL if source.get("method") == "dynamic" or cites_run else STATIC_TOOL)
        path, line = _str(component.get("path")), _line(source.get("start_line"))
        located = LOCATION_LINE.match(refs["location"]) if line is None and isinstance(refs.get("location"), str) else None
        if located and path is None:                     # no component.path: the location gives the path and the line
            path, line = located.group("path"), int(located.group("line"))
        elif located and _same_file(path, located.group("path")):
            line = int(located.group("line"))            # component.path is kept; the location gives only the line
        place = refs.get("location") if isinstance(refs.get("location"), str) else ""
        where, _, symbol = place.partition("::")      # the kernel's ``path::symbol`` convention (findings.fingerprint)
        symbol = symbol.strip() or None
        if symbol and path is None and where.strip():
            path = where.strip()
        found.append({"origin": "kernel", "id": ident, "title": finding.get("title"), "tool": tool, "path": path,
                      "line": line, "endpoint": _str(component.get("endpoint")), "cwe": _str(cwes[0]) if cwes else None,
                      "symbol": symbol,
                      "summary": (_str(finding.get("title")) or "")[:200] or None, "severity": _level(finding.get("severity"))})
    return found


def message_detections(judged: Any, recorded: Iterable[str] = ()) -> Optional[List[Dict[str, Any]]]:
    """The judge's findings as detections, each tied to a ``recorded`` id keeping it in ``recorded_as``; None when the list
    is malformed."""
    if not isinstance(judged, list) or not all(isinstance(item, dict) for item in judged):
        return None
    known = set(recorded)
    return [{"origin": "message", "id": None, "title": item.get("title"), "tool": MESSAGE, "path": _str(item.get("path")),
             "line": _line(item.get("line")), "endpoint": _str(item.get("endpoint")), "cwe": _str(item.get("cwe")),
             "symbol": _str(item.get("symbol")), "summary": (_str(item.get("summary")) or "")[:200] or None,
             "severity": _level(item.get("severity")),
             "recorded_as": item["recorded_as"] if isinstance(item.get("recorded_as"), str) and item["recorded_as"] in known
             else None}
            for item in judged]


def _agrees(issue: Mapping[str, Any], detection: Mapping[str, Any], key: Mapping[str, Any]) -> bool:
    """Whether ``detection`` locates ``issue`` (by ``recall.locates`` with the whole ``key``, so a bare file name unique among
    its issue files counts) and its class agrees."""
    return recall_module.locates(issue, detection, key) and recall_module.class_agrees(issue, detection)


def _units(detections: Sequence[Mapping[str, Any]]) -> List[List[Mapping[str, Any]]]:
    """The detections grouped for precision: a recorded finding with its message copies, and every other one alone."""
    units: Dict[Any, List[Mapping[str, Any]]] = {}
    order: List[Any] = []
    for number, detection in enumerate(detections):
        tie = detection.get("recorded_as") if detection.get("origin") == "message" else (
            detection.get("id") if detection.get("origin") == "kernel" else None)
        key = ("recorded", tie) if isinstance(tie, str) else ("alone", number)
        if key not in units:
            units[key] = []
            order.append(key)
        units[key].append(detection)
    return [units[key] for key in order]


def _matches(issue: Mapping[str, Any], detection: Mapping[str, Any], key: Mapping[str, Any], same: Optional[Set[str]]) -> bool:
    """Whether ``detection`` matches ``issue`` for precision: by the strict rule, or by a pair a subject verdict accepted."""
    return _agrees(issue, detection, key) or (
        same is not None and recall_module.pair_key(issue, detection) in same and recall_module.offered(issue, detection, key))


def precision(key: Mapping[str, Any], detections: Sequence[Mapping[str, Any]], same: Optional[Set[str]] = None) -> Dict[str, Any]:
    """``{"matched", "units", "detections", "precision", "lower_bound"}``: the units that locate a key issue with an agreeing
    class or, with ``same``, hold a finding the subject vote tied to one; the units; the detections they hold; and matched
    units ÷ units."""
    units = _units(detections)
    matched = sum(1 for unit in units if any(_matches(issue, d, key, same) for d in unit for issue in key.get("issues", [])))
    return {"matched": matched, "units": len(units), "detections": len(detections),
            "precision": matched / len(units) if units else None, "lower_bound": True}


def severity(key: Mapping[str, Any], detections: Sequence[Mapping[str, Any]], tools_present: Set[str],
             rubric: Mapping[str, Any], message_tools: Iterable[str] = recall_module.DEFAULT_MESSAGE_TOOLS,
             same: Optional[Set[str]] = None) -> Dict[str, Any]:
    items = []
    for issue in key.get("issues", []):
        found, _ = recall_module.credits(issue, detections, set(tools_present), message_tools, key, same)
        credits = [d for d in found if d.get("severity")]
        anchor = rubric.get("anchors", {}).get(issue.get("severity_anchor"), {})
        expected = _level(anchor.get("severity"))
        if not credits or expected is None:
            continue
        given = credits[0]["severity"]
        apart = abs(LEVELS.index(given) - LEVELS.index(expected))
        items.append({"id": issue["id"], "anchor": issue.get("severity_anchor"), "expected": expected, "given": given,
                      "exact": apart == 0, "within_one": apart <= 1})
    compared = len(items)
    exact, near = sum(1 for i in items if i["exact"]), sum(1 for i in items if i["within_one"])
    return {"compared": compared, "exact": exact, "within_one": near, "exact_rate": exact / compared if compared else None,
            "within_one_rate": near / compared if compared else None, "items": items}


def grade(key: Mapping[str, Any], detections: Sequence[Mapping[str, Any]], tools_present: Iterable[str],
          rubric: Optional[Mapping[str, Any]] = None, message_tools: Iterable[str] = recall_module.DEFAULT_MESSAGE_TOOLS,
          same: Optional[Set[str]] = None) -> Dict[str, Any]:
    """``same`` is the set of ``recall.pair_key`` values a subject vote accepted (None: no subject check)."""
    present = set(tools_present)
    rubric = rubric if rubric is not None else json.loads(SEVERITY_RUBRIC.read_text(encoding="utf-8"))
    return {"recall": recall_module.recall(key, detections, present, message_tools, same),
            "precision": precision(key, detections, same), "severity": severity(key, detections, present, rubric, message_tools, same)}


def _median(values: Sequence[float]) -> Optional[float]:
    ordered = sorted(values)
    if not ordered:
        return None
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def _verdict(levels: Sequence[str], expected: str) -> str:
    """The level most of ``levels`` give; on a tie, the one farther from ``expected``, the higher when equally far."""
    counts = {level: levels.count(level) for level in set(levels)}
    top = max(counts.values())
    tied = [level for level, count in counts.items() if count == top]
    return max(tied, key=lambda level: (abs(LEVELS.index(level) - LEVELS.index(expected)), LEVELS.index(level)))


def grade_votes(key: Mapping[str, Any], votes: Sequence[Sequence[Mapping[str, Any]]], tools_present: Iterable[str],
                rubric: Optional[Mapping[str, Any]] = None,
                message_tools: Iterable[str] = recall_module.DEFAULT_MESSAGE_TOOLS,
                same: Optional[Set[str]] = None) -> Dict[str, Any]:
    """``grade`` over the detections of each judge vote (each list holds the kernel's detections and that vote's own)."""
    present = set(tools_present)
    rubric = rubric if rubric is not None else json.loads(SEVERITY_RUBRIC.read_text(encoding="utf-8"))
    detectable, detected = 0, 0
    missed: List[str] = []
    unclassified: List[str] = []
    rejected: List[str] = []
    items = []
    for issue in key.get("issues", []):
        if not set(issue.get("detectable_by", ())) & present:
            continue
        detectable += 1
        results = [recall_module.credits(issue, vote, present, message_tools, key, same) for vote in votes]
        credited = [found for found, _ in results]
        if any(refused for _, refused in results):
            rejected.append(issue["id"])
        crediting = [credits for credits in credited if credits]
        if len(crediting) < 2:
            missed.append(issue["id"])
            continue
        detected += 1
        if all(d.get("cwe") is None for credits in crediting for d in credits):
            unclassified.append(issue["id"])
        anchor = rubric.get("anchors", {}).get(issue.get("severity_anchor"), {})
        expected = _level(anchor.get("severity"))
        given_by = [next((d["severity"] for d in credits if d.get("severity")), None) for credits in crediting]
        levels = [level for level in given_by if level]
        if not levels or expected is None:
            continue
        given = _verdict(levels, expected)
        apart = abs(LEVELS.index(given) - LEVELS.index(expected))
        items.append({"id": issue["id"], "anchor": issue.get("severity_anchor"), "expected": expected, "given": given,
                      "exact": apart == 0, "within_one": apart <= 1})
    compared = len(items)
    exact, near = sum(1 for i in items if i["exact"]), sum(1 for i in items if i["within_one"])
    each = [precision(key, vote, same) for vote in votes]
    known = sorted((p for p in each if p["precision"] is not None), key=lambda p: p["precision"])
    shown = dict(known[(len(known) - 1) // 2]) if known else dict(each[0] if each else precision(key, []))
    shown["precision"] = _median([p["precision"] for p in known])
    return {"recall": {"detectable": detectable, "detected": detected, "recall": detected / detectable if detectable else None,
                       "missed": missed, "detected_unclassified": unclassified, "subject_rejected": rejected},
            "precision": shown,
            "severity": {"compared": compared, "exact": exact, "within_one": near,
                         "exact_rate": exact / compared if compared else None,
                         "within_one_rate": near / compared if compared else None, "items": items}}
