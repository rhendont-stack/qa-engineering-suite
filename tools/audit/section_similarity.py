"""Finds sections of the skills that say nearly the same thing, for an audit of duplicated instructions.

Usage: python3 -I tools/audit/section_similarity.py --skills DIR [--threshold F] --out FILE

``DIR`` holds one folder per skill; every ``SKILL.md`` and ``references/*.md`` is read. A section is the text under one
Markdown heading, up to the next heading of any level (the nearest-heading rule ``rule_matrix.py`` uses); the front matter is
skipped, and text inside a code fence counts as text here (a repeated command block is a duplicate too) while the fence lines
and the heading line do not. Words are lower-cased runs of letters and digits. The score of two sections is the Jaccard
similarity of their sets of word 5-gram shingles (size of the intersection over size of the union). A section of fewer than
five words has no shingle and is not compared. A section is never compared with itself and a pair is reported once, whatever the
order. The threshold defaults to 0.5 and must lie in [0, 1]; a pair is reported when its score is at least the threshold.

``FILE`` is written as ``{"threshold": F, "sections": N, "pairs": [{"a": {"skill", "section", "path", "line"}, "b": {...}, "score"}...]}``
ordered by score (highest first), then by place. Stdout: a compact JSON summary ``{"ok": true, "pairs": N, "sections": N, "out": FILE}``.

Exit 0 ok, 2 usage or a missing input, 3 refused (the output path is a link or a directory), 4 internal error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, FrozenSet, List, Tuple

SHINGLE = 5
DEFAULT_THRESHOLD = 0.5
HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
WORD = re.compile(r"\w+", re.UNICODE)


class Usage(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> "None":
        raise Usage(message)


def summary_error(code: str, message: str) -> str:
    return json.dumps({"ok": False, "error": {"code": code, "message": message}}, sort_keys=True)


def sections_of(text: str) -> List[Tuple[str, int, List[str]]]:
    """[(heading, line of the heading, body lines)] for text with its front matter removed; text before a heading is "" ."""
    lines = text.splitlines()
    start = 0
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                start = index + 1
                break
    out: List[Tuple[str, int, List[str]]] = [("", start + 1, [])]
    fence = None
    for number in range(start, len(lines)):
        line = lines[number]
        match = FENCE.match(line)
        if fence is not None:
            if match is not None and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) \
                    and not line.strip().strip(fence[0]):
                fence = None
            else:
                out[-1][2].append(line)
            continue
        if match is not None:
            fence = match.group(1)
            continue
        heading = HEADING.match(line)
        if heading is not None:
            out.append((heading.group(1).strip(), number + 1, []))
        else:
            out[-1][2].append(line)
    return out


def shingles(words: List[str]) -> FrozenSet[Tuple[str, ...]]:
    return frozenset(tuple(words[i:i + SHINGLE]) for i in range(len(words) - SHINGLE + 1))


def collect(root: Path) -> Tuple[List[dict], int]:
    found: List[dict] = []
    total = 0
    for skill in sorted(p for p in root.iterdir() if p.is_dir()):
        files = [skill / "SKILL.md"] if (skill / "SKILL.md").is_file() else []
        if (skill / "references").is_dir():
            files.extend(sorted(p for p in (skill / "references").glob("*.md") if p.is_file()))
        for path in files:
            for heading, line, body in sections_of(path.read_text(encoding="utf-8")):
                total += 1
                grams = shingles([w.lower() for w in WORD.findall("\n".join(body))])
                if grams:
                    found.append({"skill": skill.name, "section": heading, "path": path.relative_to(root).as_posix(),
                                  "line": line, "grams": grams})
    return found, total


def place(entry: dict) -> Dict[str, object]:
    return {"skill": entry["skill"], "section": entry["section"], "path": entry["path"], "line": entry["line"]}


def pairs_over(entries: List[dict], threshold: float) -> List[dict]:
    pairs = []
    for i in range(len(entries)):
        a = entries[i]
        for j in range(i + 1, len(entries)):   # j > i: never itself, each pair once
            b = entries[j]
            shared = len(a["grams"] & b["grams"])
            if shared == 0 and threshold > 0:
                continue
            score = shared / float(len(a["grams"]) + len(b["grams"]) - shared)
            if score >= threshold:
                pairs.append({"a": place(a), "b": place(b), "score": round(score, 6)})
    pairs.sort(key=lambda p: (-p["score"], p["a"]["path"], p["a"]["line"], p["b"]["path"], p["b"]["line"]))
    return pairs


def write_out(out: Path, doc: dict) -> None:
    if out.is_symlink() or out.is_dir():
        raise PermissionError("the output path is a link or a directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(out))


def main(argv: List[str]) -> int:
    parser = Parser(prog="section_similarity.py", add_help=False)
    parser.add_argument("--skills", required=True)
    parser.add_argument("--threshold", default=str(DEFAULT_THRESHOLD))
    parser.add_argument("--out", required=True)
    try:
        args = parser.parse_args(argv)
        try:
            threshold = float(args.threshold)
        except ValueError:
            raise Usage("--threshold takes a number")
        if not (0.0 <= threshold <= 1.0):   # also false for nan
            raise Usage("--threshold takes a number from 0 to 1")
        root = Path(args.skills)
        if not root.is_dir():
            raise Usage("--skills is not a directory")
        entries, total = collect(root)
    except Usage as exc:
        print(summary_error("usage", str(exc)))
        return 2
    except (OSError, UnicodeDecodeError) as exc:
        print(summary_error("input_unreadable", type(exc).__name__))
        return 2
    try:
        pairs = pairs_over(entries, threshold)
        write_out(Path(args.out), {"threshold": threshold, "sections": total, "pairs": pairs})
    except PermissionError as exc:
        print(summary_error("refused", str(exc)))
        return 3
    except OSError as exc:
        print(summary_error("internal", type(exc).__name__))
        return 4
    print(json.dumps({"ok": True, "pairs": len(pairs), "sections": total, "out": args.out}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
