"""The one JSON-lines reader and the one transcript decoding of the benchmark's harness and graders.

- ``read_jsonl(path)``: every line of ``path`` as a JSON object, in order. A line ends at a newline only (``\\n``; a ``\\r``
  before it is whitespace), and a line that is empty or holds only whitespace is skipped. Strict: a line that is not UTF-8,
  or is not one JSON object, raises ``ValueError`` naming the file and the line's number (from 1), so a damaged record is
  never skipped in silence. ``OSError`` when the file cannot be read.
- ``read_transcript(path)``: a run's saved transcript (``runs/<run_id>/stdout.txt``) as text, decoded as UTF-8 with each
  undecodable byte replaced by U+FFFD (ruling: a stray byte must not void a grade). ``OSError`` when it cannot be read.

Standard library only.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for number, raw in enumerate(Path(path).read_bytes().split(b"\n"), 1):
        try:
            line = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("%s line %d is not UTF-8" % (path, number)) from None
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        if not isinstance(record, dict):
            raise ValueError("%s line %d is not one JSON object" % (path, number))
        records.append(record)
    return records


def read_transcript(path: Path) -> str:
    return Path(path).read_bytes().decode("utf-8", errors="replace")
