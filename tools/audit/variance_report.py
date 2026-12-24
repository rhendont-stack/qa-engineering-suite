"""Reports how much the k runs of each cell of a benchmark measurement differ, from the metrics file of a 6a evaluation.

Usage: python3 -I tools/audit/variance_report.py --metrics FILE [--metrics FILE ...] --out FILE

Input: a ``metrics.json`` as the evaluation harness writes it for one scenario. The fields read are
``groups[].scenario`` (string), ``groups[].arm`` (any string; the harness writes ``baseline``, ``invoked`` and ``natural``), for
each name in ``groups[].metrics`` the list ``values`` (one entry per run, a number or ``null`` for a run without that metric),
``groups[].hard`` (per hard metric, how many runs ``pass``, ``fail`` or are ``ungraded``) and ``groups[].run_ids``. The
file's own ``mean`` and ``stdev`` are not used, the figures here are recomputed from ``values``. For each run, the gate verdict is
the last ``gate.evaluated`` event of the ledger saved beside the file, ``runs/<run id>/qa-state/ledger/*.jsonl``. Nothing else is
read. A cell is one (scenario, arm, metric). ``null`` and non-numeric entries are left out, and ``n`` is the number of numbers that remain; with none
the statistics are ``null``. The standard deviation is the population one (divisor ``n``, not ``n - 1``). A cell found twice
over all the files is a usage error.

``FILE`` is written as ``{"cells": [...], "hard": [...], "gates": [...]}``, each sorted by scenario, arm and metric:

- ``cells``: ``{"scenario", "arm", "metric", "k", "n", "mean", "min", "max", "sd"}``; ``k`` is the length of ``values``;
- ``hard``: ``{"scenario", "arm", "metric", "k", "pass", "fail", "ungraded", "differs"}``; ``k`` is the sum of the three counts, and
  ``differs`` says that some run passed and some failed;
- ``gates``: ``{"scenario", "arm", "k", "verdicts", "none", "not_saved", "differs"}``; ``k`` is the number of runs, ``verdicts`` counts
  the runs by verdict, ``none`` those whose saved ledger holds no gate, ``not_saved`` those with no saved ledger (a baseline run has
  none), and ``differs`` says that the runs with a verdict do not share one. A group that names no ``run_ids`` has no row here.

Stdout: a compact JSON summary ``{"ok": true, "cells": N, "scenarios": [...], "out": FILE, "hard_differ": [...], "gates_differ":
[...], "groups_without_hard": N, "groups_without_run_ids": N}``: the names of the hard cells and of the groups that differ, and how
many groups carry no ``hard`` and how many name no ``run_ids``.

Exit 0 ok, 2 usage or a missing, unreadable or malformed input, 3 refused (the output path is a link or a directory), 4 internal error.
"""
from __future__ import annotations


import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))   # python -I leaves the script directory off the path

from _md import Parser, Usage, summary_error, write_out  # noqa: E402

RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")   # a run id names a folder, never a path
COUNTS = ("pass", "fail", "ungraded")


def is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def cell_stats(values: List[object]) -> dict:
    numbers = [float(v) for v in values if is_number(v)]
    if not numbers:
        return {"k": len(values), "n": 0, "mean": None, "min": None, "max": None, "sd": None}
    mean = math.fsum(numbers) / len(numbers)
    sd = math.sqrt(math.fsum((x - mean) ** 2 for x in numbers) / len(numbers))
    return {"k": len(values), "n": len(numbers), "mean": mean, "min": min(numbers), "max": max(numbers), "sd": sd}


def cells_of(doc: object, label: str) -> List[dict]:
    groups = doc.get("groups") if isinstance(doc, dict) else None
    if not isinstance(groups, list):
        raise Usage("%s: no groups list" % label)
    out = []
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("scenario"), str) or not isinstance(group.get("arm"), str) \
                or not isinstance(group.get("metrics"), dict):
            raise Usage("%s: a group lacks scenario, arm or metrics" % label)
        for name, metric in group["metrics"].items():
            values = metric.get("values") if isinstance(metric, dict) else None
            if not isinstance(values, list):
                raise Usage("%s: metric %s has no values list" % (label, name))
            cell = {"scenario": group["scenario"], "arm": group["arm"], "metric": name}
            cell.update(cell_stats(values))
            out.append(cell)
    return out


def is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def hard_of(doc: dict, label: str) -> List[dict]:
    out = []
    for group in doc["groups"]:
        hard = group.get("hard", {})
        if not isinstance(hard, dict) or not all(isinstance(h, dict) and all(is_count(h.get(c)) for c in COUNTS) for h in hard.values()):
            raise Usage("%s: a group's hard metrics lack a pass, fail or ungraded count" % label)
        for name, counts in hard.items():
            row = {"scenario": group["scenario"], "arm": group["arm"], "metric": name, "k": sum(counts[c] for c in COUNTS)}
            row.update({c: counts[c] for c in COUNTS})
            row["differs"] = counts["pass"] > 0 and counts["fail"] > 0
            out.append(row)
    return out


def last_verdict(ledger: Path) -> Optional[str]:
    """The verdict of the last gate a saved ledger records, or None when it records none. Of two gates evaluated at the same
    moment, the one written later is the last."""
    gates = []
    for path in sorted(ledger.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            event = json.loads(line) if line.strip() else None
            if isinstance(event, dict) and event.get("type") == "gate.evaluated":
                gates.append((str(event["data"]["evaluated_at"]), str(event["data"]["verdict"])))
    return max(enumerate(gates), key=lambda item: (item[1][0], item[0]))[1][1] if gates else None


def gates_of(doc: dict, label: str, runs: Path) -> List[dict]:
    out = []
    for group in doc["groups"]:
        run_ids = group.get("run_ids", [])
        if not isinstance(run_ids, list) or not all(isinstance(r, str) and RUN_ID.match(r) for r in run_ids):
            raise Usage("%s: a group's run_ids is not a list of run ids" % label)
        if not run_ids:                        # counted in the summary: a row of zeros would read as a measurement
            continue
        verdicts: Counter = Counter()
        none = not_saved = 0
        for run_id in run_ids:
            ledger = runs / run_id / "qa-state" / "ledger"
            if not ledger.is_dir():
                not_saved += 1
                continue
            try:
                verdict = last_verdict(ledger)
            except (ValueError, KeyError, TypeError):
                raise Usage("%s: the saved ledger of run %s cannot be read" % (label, run_id))
            if verdict is None:
                none += 1
            else:
                verdicts[verdict] += 1
        out.append({"scenario": group["scenario"], "arm": group["arm"], "k": len(run_ids), "verdicts": dict(sorted(verdicts.items())),
                    "none": none, "not_saved": not_saved, "differs": len(verdicts) > 1})
    return out


def main(argv: List[str]) -> int:
    parser = Parser(prog="variance_report.py", add_help=False)
    parser.add_argument("--metrics", required=True, action="append")
    parser.add_argument("--out", required=True)
    cells: List[dict] = []
    hard: List[dict] = []
    gates: List[dict] = []
    without_hard = without_run_ids = 0
    try:
        args = parser.parse_args(argv)
        seen = set()
        for name in args.metrics:
            path = Path(name)
            if not path.is_file():
                raise Usage("--metrics is not a file: %s" % path.name)
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                raise Usage("%s: not valid JSON" % path.name)
            for cell in cells_of(doc, path.name):
                key = (cell["scenario"], cell["arm"], cell["metric"])
                if key in seen:
                    raise Usage("a cell is given twice: %s / %s / %s" % key)
                seen.add(key)
                cells.append(cell)
            hard += hard_of(doc, path.name)
            gates += gates_of(doc, path.name, path.parent / "runs")
            without_hard += sum(1 for group in doc["groups"] if "hard" not in group)
            without_run_ids += sum(1 for group in doc["groups"] if not group.get("run_ids"))
    except Usage as exc:
        print(summary_error("usage", str(exc)))
        return 2
    except (OSError, UnicodeDecodeError) as exc:
        print(summary_error("input_unreadable", type(exc).__name__))
        return 2
    for rows in (cells, hard, gates):
        rows.sort(key=lambda c: (c["scenario"], c["arm"], c.get("metric", "")))
    try:
        write_out(Path(args.out), {"cells": cells, "hard": hard, "gates": gates})
    except PermissionError as exc:
        print(summary_error("refused", str(exc)))
        return 3
    except OSError as exc:
        print(summary_error("internal", type(exc).__name__))
        return 4
    print(json.dumps({"ok": True, "cells": len(cells), "scenarios": sorted({c["scenario"] for c in cells}), "out": args.out,
                      "hard_differ": ["%s / %s / %s" % (h["scenario"], h["arm"], h["metric"]) for h in hard if h["differs"]],
                      "gates_differ": ["%s / %s" % (g["scenario"], g["arm"]) for g in gates if g["differs"]],
                      "groups_without_hard": without_hard, "groups_without_run_ids": without_run_ids}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
