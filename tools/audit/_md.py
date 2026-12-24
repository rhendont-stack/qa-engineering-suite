"""Shared by the audit tools: one Markdown walk (front matter, fences, headings, sections), the skill-file listing, and the
command-line scaffolding (usage errors, JSON error line, safe output write).

The tools run under ``python3 -I``, which leaves the script directory off ``sys.path``; each tool inserts this directory first.
Not a command of its own. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")

# Roles of a line: a heading, text, the opening or closing line of a fence, a line inside a fence.
HEADING_LINE, TEXT, FENCE_LINE, CODE = "heading", "text", "fence", "code"


class Usage(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> "None":
        raise Usage(message)


def summary_error(code: str, message: str) -> str:
    return json.dumps({"ok": False, "error": {"code": code, "message": message}}, sort_keys=True)


def walk(text: str) -> Iterator[Tuple[int, str, str, str]]:
    """(line number, line, section, role) for every line after the front matter.

    ``section`` is the text of the nearest heading at or before the line ("" before the first one; a heading line belongs to its own
    section). The one fence rule: a line of three or more backticks or tildes opens a fence; it closes at a line of the same
    character, at least as long, with nothing after it. Fence lines and the lines between them are never headings."""
    lines = text.splitlines()
    start = 0
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                start = index + 1
                break
    section = ""
    fence: Optional[str] = None
    for number in range(start, len(lines)):
        line = lines[number]
        match = FENCE.match(line)
        if fence is not None:
            closes = (match is not None and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence)
                      and not line.strip().strip(fence[0]))
            yield number + 1, line, section, FENCE_LINE if closes else CODE
            if closes:
                fence = None
            continue
        if match is not None:
            fence = match.group(1)
            yield number + 1, line, section, FENCE_LINE
            continue
        heading = HEADING.match(line)
        if heading is not None:
            section = heading.group(1).strip()
            yield number + 1, line, section, HEADING_LINE
        else:
            yield number + 1, line, section, TEXT


def sections(text: str) -> List[Tuple[str, int, List[str]]]:
    """[(heading, line of the heading, body lines)]; text before the first heading is a section named "". Body lines are the text
    and code lines under the heading, fence lines left out."""
    found: List[Tuple[str, int, List[str]]] = [("", 1, [])]
    first = True
    for number, line, section, role in walk(text):
        if first:
            found[0] = ("", number, [])   # the text before the first heading starts at the first line after the front matter
            first = False
        if role == HEADING_LINE:
            found.append((section, number, []))
        elif role in (TEXT, CODE):
            found[-1][2].append(line)
    return found


def skill_dirs(root: Path) -> List[Path]:
    return sorted(p for p in root.iterdir() if p.is_dir())


def skill_files(skill: Path) -> List[Path]:
    """SKILL.md, then references/*.md in name order, whichever exist."""
    found = [skill / "SKILL.md"] if (skill / "SKILL.md").is_file() else []
    references = skill / "references"
    if references.is_dir():
        found.extend(sorted(p for p in references.glob("*.md") if p.is_file()))
    return found


def write_out(out: Path, doc: dict, ensure_ascii: bool = True) -> None:
    """Writes ``doc`` as JSON through a temporary file of this run's own, removed if anything fails; refuses a link or a directory."""
    if out.is_symlink() or out.is_dir():
        raise PermissionError("the output path is a link or a directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=out.name + ".", suffix=".tmp", dir=str(out.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(doc, indent=2, ensure_ascii=ensure_ascii) + "\n")
        os.chmod(name, 0o644)
        os.replace(name, str(out))
    except BaseException:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass
        raise
