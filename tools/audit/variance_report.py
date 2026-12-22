"""Reports how much the k runs of each cell of a benchmark measurement differ, from the metrics file of a 6a evaluation.

Usage: python3 -I tools/audit/variance_report.py --metrics FILE [--metrics FILE ...] --out FILE

Input: a ``metrics.json`` as the evaluation harness writes it for one scenario. The fields read are
``groups[].scenario`` (string), ``groups[].arm`` (``baseline``, ``invoked`` or ``natural``) and, for each name in
``groups[].metrics``, the list ``values`` (one entry per run, a number or ``null`` for a run without that metric). Nothing else is
read; the file's own ``mean`` and ``stdev`` are not used, the figures here are recomputed from ``values``. A cell is one
(scenario, arm, metric). ``null`` and non-numeric entries are left out, and ``n`` is the number of numbers that remain; with none
the statistics are ``null``. The standard deviation is the population one (divisor ``n``, not ``n - 1``). A cell found twice
over all the files is a usage error.

``FILE`` is written as ``{"cells": [{"scenario", "arm", "metric", "k", "n", "mean", "min", "max", "sd"}...]}`` sorted by scenario,
arm and metric; ``k`` is the length of ``values``. Stdout: a compact JSON summary ``{"ok": true, "cells": N, "scenarios": [...], "out": FILE}``.

Exit 0 ok, 2 usage or a missing, unreadable or malformed input, 3 refused (the output path is a link or a directory), 4 internal error.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import List, Optional


class Usage(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> "None":
        raise Usage(message)


def summary_error(code: str, message: str) -> str:
    return json.dumps({"ok": False, "error": {"code": code, "message": message}}, sort_keys=True)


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


def write_out(out: Path, doc: dict) -> None:
    if out.is_symlink() or out.is_dir():
        raise PermissionError("the output path is a link or a directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(out))


def main(argv: List[str]) -> int:
    parser = Parser(prog="variance_report.py", add_help=False)
    parser.add_argument("--metrics", required=True, action="append")
    parser.add_argument("--out", required=True)
    cells: List[dict] = []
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
    except Usage as exc:
        print(summary_error("usage", str(exc)))
        return 2
    except (OSError, UnicodeDecodeError) as exc:
        print(summary_error("input_unreadable", type(exc).__name__))
        return 2
    cells.sort(key=lambda c: (c["scenario"], c["arm"], c["metric"]))
    try:
        write_out(Path(args.out), {"cells": cells})
    except PermissionError as exc:
        print(summary_error("refused", str(exc)))
        return 3
    except OSError as exc:
        print(summary_error("internal", type(exc).__name__))
        return 4
    print(json.dumps({"ok": True, "cells": len(cells), "scenarios": sorted({c["scenario"] for c in cells}), "out": args.out},
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
