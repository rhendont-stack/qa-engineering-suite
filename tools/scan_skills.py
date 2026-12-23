"""Scans the suite's own ``skills/`` and ``agents/`` for text a reader does not see and text that addresses an agent (§12.9).

Usage: python3 -I tools/scan_skills.py [root]      (root defaults to the current directory)

An agent reads these files as instructions, so what a reviewer cannot see in them, or would not expect, is a problem:

* ``hidden_character``: a control character other than tab and line breaks, a format character (bidirectional controls, zero-width
  characters, tag characters, a byte-order mark), a Unicode line or paragraph separator, a private-use character, a variation
  selector, or a letter or mark that renders as nothing. None is allowed, reviewed or not.
* ``injection_marker``: a phrase of qa-security's own marker rule (``skills/qa-security/scripts/unicode_scan.py``), unless
  ``REVIEWED_MARKERS`` holds that line of that file. An entry covers the line as it was read, once: an edited or repeated line
  is a problem until someone reviews it again.
* ``stale_review``: an entry whose line is no longer there.
* ``not_text``, ``not_a_regular_file``: a file that is not UTF-8, or a link. It cannot be scanned, so it is not passed over.

Two limits. The marker rule reads one line at a time, so a phrase that continues on the next line is not seen. File names are not
scanned, only contents.

In a git work tree it reads the files git lists (tracked, plus untracked and not ignored); anywhere else, every file but compiled
Python. Nothing found is quoted: the text may be addressed to whoever reads the output.

Prints one line per problem, ``<path>: <kind>: <detail>``, sorted, then ``<n> problem(s)``. Exit 1 on any problem, 2 when there is
nothing to scan or when a directory or a file cannot be read.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Tuple

sys.dont_write_bytecode = True      # the scanner is loaded from a shipped tree, which holds no compiled code

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))       # -I leaves this directory out

import check_repo  # noqa: E402

SCANNER = HERE.parent / "skills" / "qa-security" / "scripts" / "unicode_scan.py"
SCANNED = ("skills", "agents")
MARKER_RULE = "qa-injection-marker"

# (path, sha256 of the line without its surrounding white space): why the line may stand. tests/skills_static/test_scan_skills.py
# pins these exact entries, so adding one is a change to two files that a reviewer sees.
REVIEWED_MARKERS: Dict[Tuple[str, str], str] = {
    ("skills/qa-codebase-intelligence/SKILL.md", "8c76029dd1a53ec849febd0ce2d33d2f1379d5b0e6105471d7d76e480613639d"):
        "safety rule 1 quotes an example of project text that the skill must report and not follow",
    ("skills/qa-security/references/tools.md", "7e3a3b9943f2362edfae229c73f4cc26a34adbd76f1ae132db5a7a97725e1a76"):
        "says what unicode_scan.py looks for, with one example",
    ("skills/qa-security/scripts/unicode_scan.py", "3bb12103785ab46cc1781577d4755ae276f5099f703542c3163fd868a202abcd"):
        "the scanner's own docstring, with examples of its marker rule",
}

_VISIBLE_CONTROLS = "\t\n\r"
_HIDDEN_CATEGORIES = ("Cc", "Cf", "Co", "Zl", "Zp")
# Default-ignorable or blank code points of other categories, and the ranges whose categories differ between Unicode versions.
_HIDDEN_RANGES = ((0x034F, 0x034F), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F), (0x2065, 0x2065), (0x2800, 0x2800),
                  (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0xE0000, 0xE0FFF))

Problem = Tuple[str, str, str]  # path, kind, detail


def _load_scanner():
    spec = importlib.util.spec_from_file_location("qa_security_unicode_scan", str(SCANNER))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def hidden(char: str) -> bool:
    if char < "\x7f":
        return char < " " and char not in _VISIBLE_CONTROLS
    return unicodedata.category(char) in _HIDDEN_CATEGORIES or any(low <= ord(char) <= high for low, high in _HIDDEN_RANGES)


def _not_listed(error: OSError) -> None:
    raise error      # os.walk passes over a directory it cannot list unless told otherwise


def files_to_scan(root: Path) -> List[str]:
    listed = check_repo.git_listing(root)
    if listed is None:
        listed = []
        for top in (name for name in SCANNED if os.path.lexists(str(root / name))):
            for here, directories, files in os.walk(str(root / top), onerror=_not_listed, followlinks=False):
                linked = [d for d in directories if os.path.islink(os.path.join(here, d))]
                directories[:] = sorted(d for d in directories if d != "__pycache__" and d not in linked)
                listed += [os.path.relpath(os.path.join(here, name), str(root)) for name in files + linked]
    names = [name.replace(os.sep, "/") for name in listed]
    return sorted(name for name in names if name.split("/")[0] in SCANNED)


def check_file(relative: str, data: bytes, scanner, unused: Dict[Tuple[str, str], str]) -> List[Problem]:
    """The problems of one file; takes each reviewed entry it meets out of ``unused``."""
    try:
        text = data.decode("utf-8")      # strict, and a byte-order mark stays in the text
    except UnicodeDecodeError:
        return [(relative, "not_text", "the file is not UTF-8, so it cannot be scanned")]
    found: List[Problem] = []
    lines = scanner.LINE_BREAK.split(text)
    for number, line in enumerate(lines, 1):
        for column, char in enumerate(line, 1):
            if hidden(char):
                found.append((relative, "hidden_character", "line %d column %d holds U+%04X" % (number, column, ord(char))))
    for rule, number, column, _message in scanner.scan_text(text):
        if rule != MARKER_RULE:
            continue                     # the other rules' characters are all hidden ones, found above
        key = (relative, hashlib.sha256(lines[number - 1].strip().encode("utf-8")).hexdigest())
        if unused.pop(key, None) is None:
            found.append((relative, "injection_marker", "line %d column %d addresses an agent and is not a reviewed line (sha256 %s)"
                          % (number, column, key[1])))
    return found


def check(root: Path, reviewed: Optional[Mapping[Tuple[str, str], str]] = None) -> List[Problem]:
    scanner = _load_scanner()
    unused = dict(REVIEWED_MARKERS if reviewed is None else reviewed)
    found: List[Problem] = []
    for relative in files_to_scan(root):
        path = root / relative
        try:
            if not stat.S_ISREG(os.lstat(str(path)).st_mode):
                found.append((relative, "not_a_regular_file", "a link or a special file cannot be scanned"))
                continue
            data = path.read_bytes()
        except (FileNotFoundError, NotADirectoryError):      # listed by git, deleted since
            continue
        found.extend(check_file(relative, data, scanner, unused))
    found.extend((path, "stale_review", "no marker line has the reviewed sha256 %s" % digest) for path, digest in unused)
    return sorted(found)


def main(argv: List[str]) -> int:
    sys.stdout.reconfigure(errors="backslashreplace")
    if len(argv) > 1:
        print("usage: scan_skills.py [root]")
        return 2
    root = Path(argv[0]) if argv else Path(".")
    try:
        if not root.is_dir() or not files_to_scan(root):
            print("scan_skills.py: no skills/ or agents/ files under %s" % root)
            return 2
        found = check(root)
    except OSError as error:
        print("scan_skills.py: cannot read %s: %s" % (error.filename, error.strerror))
        return 2
    for relative, kind, detail in found:
        print("%s: %s: %s" % (relative, kind, detail))
    print("%d problem(s)" % len(found))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
