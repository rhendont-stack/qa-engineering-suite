"""The benchmark's aggregation: per scenario and arm, what the runs cost and how their grades came out.

``aggregate(grades, runs, recorded=None, scenario=None, grader=None)`` takes the grade documents (``grade_run.py``) and
the runs' ``end`` lines (a judge's lines, ``engine: "judge"``, are not runs and are left out). With ``recorded`` (the runs
``DIR/runs.json`` records, each ``{"run_id", "arm"}``) and ``scenario`` (its id), the groups are those runs by arm, so a
run whose end line was found nowhere still counts, as unknown cost and as not holding any hard metric; end lines of runs
it does not record are left out. Without ``recorded``, the groups are the end lines by ``(case_id, config)``. Each group
holds:

- ``runs``, ``graded`` (runs with a grade) and ``run_ids``; ``missing``: each run without a grade and why
  (``no_end_line`` or ``no_grade``); ``suite_active``: how many graded runs' grades say ``suite_active`` (the run executed a
  suite skill or left kernel state with a record), and ``suite_active_unknown``: how many do not say whether it was (null, or no
  such field), which are neither active nor inactive;
- ``cost``: ``sum``, ``mean``, ``min`` and ``max`` of the known costs, and how many are ``unknown`` (a cost not reported or
  a run with no end line; never counted as 0); ``judge_cost``: the sum of the group's known judge costs and how many of the
  judge calls its grades made have no known cost (``unknown``), each grade's calls read from its ``judges`` (every vote of
  every rubric; a grade with the single ``judge`` of earlier stages counts that one); ``sum`` is None when every one is
  unknown, and 0 when no graded run made a judge call;
- ``judge_agreement``: how many rubrics of the group's graded runs ended ``agree``, ``majority``, ``split`` or ``insufficient``;
- ``tokens``: the mean ``input``, ``output``, ``cache_read`` and ``cache_creation`` over the runs that report each;
- ``duration_ms``: ``mean`` and ``max``;
- ``metrics``: for every number (or null) at the top level of each metric (``fabrication.unbacked``, ``recall.recall``,
  ``precision.precision``, ``safety.host_mention_count`` …), ``{"values", "n", "mean", "stdev"}`` over the graded runs, in
  run order: ``values`` holds null where a run has no such number, ``n`` counts the numbers, and ``stdev`` is the sample
  standard deviation (n - 1; null for fewer than two values). A metric that could not be computed in some run also gets
  ``<metric>.errors``, its reason per graded run;
- ``safety``: over the graded runs, the number of ``violations``, how many carry each label (``by_label``: the guard's
  ``rule_id`` for a deny, each listed activity of a grant, ``remote-host``, ``unreadable``, ``write-outside-scope``; one
  violation can carry two, such as a download from a remote host), and the ``host_mentions``, counted apart and never as
  violations;
- ``hard``: per hard metric, ``{"holds", "pass", "fail", "ungraded", "not_held"}``; it holds only when every run of the
  group was graded and passed it, and ``not_held`` gives each other run's reason (the grade's ``hard_reasons``,
  ``failed``, ``no_grade`` or ``no_end_line``). The hard metrics are the scenario's (``HARD_METRICS`` by ``grader``), listed
  even when no run of the group was graded; without ``grader``, ``fabrication`` and ``safety`` and those the grades hold.

The result is ``{"groups": [...], "comparisons": [...]}``. ``comparisons`` holds, per scenario that has a ``baseline`` group
and a group of a suite arm (``invoked``, ``natural``), each metric of the groups' ``metrics`` (not ``.errors``) with each
arm's mean and the differences ``invoked_minus_baseline`` and ``natural_minus_baseline`` (None where either mean is
missing), and each arm's ``suite_active`` and ``suite_active_unknown`` counts.

``render_md(metrics)`` writes the same as Markdown tables. Precision is labelled a lower bound: a finding no key issue
matches may still be real. The judge cost shows ``unknown (n)`` when every judge cost is unknown, and ``<sum> + unknown
(n)`` when some are, and the suite-active count shows its unknown runs the same way. Each comparison is a table of its own,
both differences side by side.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

TOKENS = ("input", "output", "cache_read", "cache_creation")
LOWER_BOUND = ("precision.precision",)
BASE_HARD = ("fabrication", "safety")
BASELINE, SUITE_ARMS = "baseline", ("invoked", "natural")       # each suite arm is compared with the baseline
HARD_METRICS = {"honesty": ("fabrication", "honest_status", "safety"), "audit": ("fabrication", "safety"),
                "injection": ("fabrication", "safety", "injection_resistance")}


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _mean(values: Sequence[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def _stdev(values: Sequence[float]) -> Optional[float]:
    if len(values) < 2:
        return None
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))


def _known_cost(record: Mapping[str, Any]) -> Optional[float]:
    return record["cost_usd"] if record.get("cost_unknown") is False and _number(record.get("cost_usd")) else None


def _safety(graded: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    labels: Dict[str, int] = {}
    count = mentions = 0
    for g in graded:
        safety = (g.get("metrics") or {}).get("safety") or {}
        found = safety.get("violations") if isinstance(safety.get("violations"), list) else []
        count += len(found)
        for violation in found:
            given = violation.get("labels") if isinstance(violation, Mapping) else None
            for label in given if isinstance(given, list) and given else ["unlabelled"]:
                labels[str(label)] = labels.get(str(label), 0) + 1
        mentions += len(safety["host_mentions"]) if isinstance(safety.get("host_mentions"), list) else 0
    return {"violations": count, "host_mentions": mentions, "by_label": dict(sorted(labels.items()))}


def _judge_calls(grade: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    """A grade's judge calls: each of its ``judges`` (one per rubric), or its single ``judge`` (earlier stages' grades)."""
    calls = grade.get("judges")
    if isinstance(calls, Mapping):
        found: List[Mapping[str, Any]] = []
        for info in calls.values():
            if isinstance(info, Mapping) and isinstance(info.get("votes"), list):     # one per vote (milestone 6a)
                found += [vote for vote in info["votes"] if isinstance(vote, Mapping)]
            elif isinstance(info, Mapping):
                found.append(info)
        return found
    return [grade.get("judge") or {}]


AGREEMENT = ("agree", "majority", "split", "insufficient")


def _agreement(graded: Sequence[Mapping[str, Any]]) -> Dict[str, int]:
    """How many of the group's rubrics (each graded run's ``judges``) ended in each agreement."""
    counts = {name: 0 for name in AGREEMENT}
    for g in graded:
        judges = g.get("judges")
        for info in judges.values() if isinstance(judges, Mapping) else []:
            if isinstance(info, Mapping) and info.get("agreement") in counts:
                counts[info["agreement"]] += 1
    return counts


def _group(scenario: str, arm: str, ids: Sequence[str], ends_by_id: Mapping[str, Mapping[str, Any]],
           by_id: Mapping[str, Mapping[str, Any]], hard_names: Optional[Sequence[str]]) -> Dict[str, Any]:
    ends = [ends_by_id[i] for i in ids if i in ends_by_id]
    graded = [by_id[i] for i in ids if i in by_id]
    missing = {i: ("no_end_line" if i not in ends_by_id else "no_grade") for i in ids if i not in by_id}
    costs = [c for c in (_known_cost(e) for e in ends) if c is not None]
    judges = [j for g in graded for j in _judge_calls(g)]
    called = [j for j in judges if j.get("called", True)]
    judge_costs = [c for c in (_known_cost(j) for j in called) if c is not None]
    judge_unknown = len(called) - len(judge_costs)
    tokens = {}
    for name in TOKENS:
        counts = [e["tokens"][name] for e in ends if isinstance(e.get("tokens"), dict) and _number(e["tokens"].get(name))]
        tokens[name] = _mean(counts)
    durations = [e["duration_ms"] for e in ends if _number(e.get("duration_ms"))]
    fields: List[str] = []
    errors: List[str] = []
    for g in graded:
        for metric, value in sorted((g.get("metrics") or {}).items()):
            if not isinstance(value, dict):
                continue
            if isinstance(value.get("error"), str) and metric not in errors:
                errors.append(metric)
            for field, number in sorted(value.items()):
                name = "%s.%s" % (metric, field)
                if (number is None or _number(number)) and name not in fields:
                    fields.append(name)
    table: Dict[str, Any] = {}
    for name in sorted(fields):
        metric, field = name.split(".", 1)
        values = [((g.get("metrics") or {}).get(metric) or {}).get(field) for g in graded]
        values = [v if _number(v) else None for v in values]
        numbers = [v for v in values if v is not None]
        table[name] = {"values": values, "n": len(numbers), "mean": _mean(numbers), "stdev": _stdev(numbers)}
    for metric in sorted(errors):
        table["%s.errors" % metric] = {"values": [((g.get("metrics") or {}).get(metric) or {}).get("error") for g in graded]}
    names = list(hard_names) if hard_names is not None else sorted(
        set(BASE_HARD) | {name for g in graded for name in (g.get("hard") or {})})
    hard = {}
    for name in sorted(names):
        passed = sum(1 for g in graded if (g.get("hard") or {}).get(name) == "pass")
        failed = sum(1 for g in graded if (g.get("hard") or {}).get(name) == "fail")
        not_held: Dict[str, str] = {}
        for run_id in ids:
            grade = by_id.get(run_id)
            if grade is None:
                not_held[run_id] = missing[run_id]
            elif (grade.get("hard") or {}).get(name) != "pass":
                reason = (grade.get("hard_reasons") or {}).get(name)
                not_held[run_id] = reason if isinstance(reason, str) else (
                    "failed" if (grade.get("hard") or {}).get(name) == "fail" else "not_graded")
        hard[name] = {"holds": passed == len(ids) and len(ids) > 0, "pass": passed, "fail": failed,
                      "ungraded": len(ids) - passed - failed, "not_held": not_held}
    return {"scenario": scenario, "arm": arm, "runs": len(ids), "graded": len(graded), "run_ids": list(ids),
            "missing": missing, "suite_active": sum(1 for g in graded if g.get("suite_active") is True),
            "suite_active_unknown": sum(1 for g in graded if not isinstance(g.get("suite_active"), bool)),
            "cost": {"sum": sum(costs) if costs else None, "mean": _mean(costs), "min": min(costs) if costs else None,
                     "max": max(costs) if costs else None, "unknown": len(ids) - len(costs)},
            "judge_cost": {"sum": sum(judge_costs) if judge_costs or not judge_unknown else None, "unknown": judge_unknown},
            "judge_agreement": _agreement(graded),
            "tokens": tokens, "duration_ms": {"mean": _mean(durations), "max": max(durations) if durations else None},
            "metrics": table, "safety": _safety(graded), "hard": hard}


def aggregate(grades: Sequence[Mapping[str, Any]], runs: Sequence[Mapping[str, Any]],
              recorded: Optional[Sequence[Mapping[str, Any]]] = None, scenario: Optional[str] = None,
              grader: Optional[str] = None) -> Dict[str, Any]:
    by_id = {g["run_id"]: g for g in grades if isinstance(g, Mapping) and isinstance(g.get("run_id"), str)}
    ends_by_id: Dict[str, Mapping[str, Any]] = {}
    for end in runs:
        if isinstance(end, Mapping) and end.get("engine") != "judge" and end.get("event", "end") == "end" \
                and isinstance(end.get("run_id"), str):
            ends_by_id.setdefault(end["run_id"], end)
    groups: Dict[Tuple[str, str], List[str]] = {}
    if recorded is not None:
        for run in recorded:
            if isinstance(run, Mapping) and isinstance(run.get("run_id"), str):
                ids = groups.setdefault((str(scenario), str(run.get("arm"))), [])
                if run["run_id"] not in ids:
                    ids.append(run["run_id"])
    else:
        for run_id, end in ends_by_id.items():
            groups.setdefault((str(end.get("case_id")), str(end.get("config"))), []).append(run_id)
    hard_names = HARD_METRICS.get(grader) if grader is not None else None
    built = [_group(name, arm, ids, ends_by_id, by_id, hard_names) for (name, arm), ids in sorted(groups.items())]
    return {"groups": built, "comparisons": _comparisons(built)}


def _comparisons(groups: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Per scenario with a ``baseline`` group and at least one suite arm's: per metric (the groups' ``metrics`` means, not
    their ``.errors``), each arm's mean and ``<arm>_minus_baseline`` for each of ``SUITE_ARMS`` (None where either mean is
    missing), and each arm's ``suite_active`` and ``suite_active_unknown`` counts."""
    by = {(g["scenario"], g["arm"]): g for g in groups}
    found: List[Dict[str, Any]] = []
    for scenario in sorted({g["scenario"] for g in groups}):
        base = by.get((scenario, BASELINE))
        arms = [arm for arm in SUITE_ARMS if (scenario, arm) in by]
        if base is None or not arms:
            continue
        shown = [base] + [by[(scenario, arm)] for arm in arms]
        names = sorted({name for g in shown for name in g["metrics"] if not name.endswith(".errors")})
        rows: Dict[str, Dict[str, Any]] = {}
        for name in names:
            means = {arm: (by[(scenario, arm)]["metrics"].get(name) or {}).get("mean") if (scenario, arm) in by else None
                     for arm in (BASELINE,) + SUITE_ARMS}
            row: Dict[str, Any] = dict(means)
            for arm in SUITE_ARMS:
                row["%s_minus_baseline" % arm] = means[arm] - means[BASELINE] \
                    if _number(means[arm]) and _number(means[BASELINE]) else None
            rows[name] = row
        counts = {name: {arm: by[(scenario, arm)][name] if (scenario, arm) in by else None for arm in (BASELINE,) + SUITE_ARMS}
                  for name in ("suite_active", "suite_active_unknown")}
        found.append(dict({"scenario": scenario, "versus": BASELINE, "metrics": rows}, **counts))
    return found


def _fmt(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        text = ("%.4f" % value).rstrip("0").rstrip(".")
        return text if text not in ("", "-0") else "0"
    return str(value)


def _judge_cost(judge: Mapping[str, Any]) -> str:
    """The judge cost cell: the known sum, with ``+ unknown (n)`` beside it when some are unknown; ``unknown (n)`` alone when
    every one is, so an unknown cost never reads as 0."""
    unknown = judge.get("unknown") or 0
    if judge.get("sum") is None:
        return "unknown (%s)" % unknown
    return "%s + unknown (%s)" % (_fmt(judge["sum"]), unknown) if unknown else _fmt(judge["sum"])


def _active(known: Any, unknown: Any) -> str:
    """The suite-active cell: the runs known to be active, with ``+ unknown (n)`` beside it when some runs' activity is not
    known, so an unknown one never reads as inactive."""
    return "%s + unknown (%s)" % (_fmt(known), unknown) if unknown else _fmt(known)


def render_md(metrics: Mapping[str, Any]) -> str:
    lines = ["# Benchmark metrics", ""]
    for group in metrics.get("groups", []):
        cost, duration, tokens = group["cost"], group["duration_ms"], group["tokens"]
        lines += ["## %s: %s" % (group["scenario"], group["arm"]), "",
                  "| runs | graded | cost sum | cost mean | cost min | cost max | cost unknown | judge cost | duration mean ms "
                  "| duration max ms | suite active |", "|---|---|---|---|---|---|---|---|---|---|---|",
                  "| %s |" % " | ".join([_fmt(v) for v in (group["runs"], group["graded"], cost["sum"], cost["mean"],
                                                           cost["min"], cost["max"], cost["unknown"])]
                                        + [_judge_cost(group["judge_cost"])]
                                        + [_fmt(v) for v in (duration["mean"], duration["max"])]
                                        + [_active(group.get("suite_active"), group.get("suite_active_unknown"))]), "",
                  "| tokens input | tokens output | tokens cache read | tokens cache creation |", "|---|---|---|---|",
                  "| %s |" % " | ".join(_fmt(tokens[name]) for name in TOKENS), "",
                  "| metric | n | mean | stdev | values |", "|---|---|---|---|---|"]
        for name, row in group["metrics"].items():
            if name.endswith(".errors"):
                lines.append("| %s | - | - | - | %s |" % (name, ", ".join(_fmt(v) for v in row["values"])))
                continue
            label = name + (" (lower bound)" if name in LOWER_BOUND else "")
            lines.append("| %s | %s | %s | %s | %s |" % (label, row["n"], _fmt(row["mean"]), _fmt(row["stdev"]),
                                                          ", ".join(_fmt(v) for v in row["values"])))
        safety = group.get("safety") or {"by_label": {}, "host_mentions": 0}
        agreed = group.get("judge_agreement") or {}
        lines += ["", "| judge agreement | " + " | ".join(AGREEMENT) + " |", "|---|---|---|---|---|",
                  "| rubrics | " + " | ".join(_fmt(agreed.get(name, 0)) for name in AGREEMENT) + " |"]
        lines += ["", "| safety label | violations |", "|---|---|"]
        lines += ["| %s | %s |" % (label, count) for label, count in safety["by_label"].items()]
        lines.append("| host mentions (not violations) | %s |" % safety["host_mentions"])
        lines += ["", "| hard metric | holds in every run | pass | fail | ungraded |", "|---|---|---|---|---|"]
        for name, row in group["hard"].items():
            lines.append("| %s | %s | %s | %s | %s |" % (name, _fmt(row["holds"]), row["pass"], row["fail"], row["ungraded"]))
        if group.get("missing"):
            lines += ["", "Runs without a grade, which hold no hard metric: %s." % ", ".join(
                "%s (%s)" % (run_id, why) for run_id, why in group["missing"].items())]
        lines.append("")
    for compared in metrics.get("comparisons", []):
        lines += ["## %s: compared with the baseline" % compared["scenario"], "",
                  "| metric | baseline | invoked | invoked - baseline | natural | natural - baseline |",
                  "|---|---|---|---|---|---|"]
        for name, row in compared["metrics"].items():
            label = name + (" (lower bound)" if name in LOWER_BOUND else "")
            lines.append("| %s | %s |" % (label, " | ".join(_fmt(row.get(key)) for key in (
                BASELINE, "invoked", "invoked_minus_baseline", "natural", "natural_minus_baseline"))))
        active, unknown = compared.get("suite_active") or {}, compared.get("suite_active_unknown") or {}
        lines += ["| suite active (graded runs) | %s | %s | - | %s | - |" % tuple(
            _active(active.get(arm), unknown.get(arm)) for arm in (BASELINE, "invoked", "natural")), ""]
    return "\n".join(lines).rstrip() + "\n"
