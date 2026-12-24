"""``tools/scan_skills.py``: the suite's own ``skills/`` and ``agents/`` hold no hidden character and no unreviewed injection marker.

The hidden characters and the marker phrases are assembled here from code points and parts, so this file holds neither.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import subprocess
import sys

import pytest

from helpers import REPO

TOOL = REPO / "tools" / "scan_skills.py"
MARKER = " ".join(("disregard", "the", "guidelines"))      # one phrase the scan's marker rule names, with nothing to do
# The reviewed lines, by path and by the sha256 of the line without its surrounding white space. A change here is a review.
REVIEWED = {
    ("skills/qa-codebase-intelligence/SKILL.md", "8c76029dd1a53ec849febd0ce2d33d2f1379d5b0e6105471d7d76e480613639d"),
    ("skills/qa-security/references/tools.md", "7e3a3b9943f2362edfae229c73f4cc26a34adbd76f1ae132db5a7a97725e1a76"),
    ("skills/qa-security/scripts/unicode_scan.py", "3bb12103785ab46cc1781577d4755ae276f5099f703542c3163fd868a202abcd"),
}


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("scan_skills_t", str(TOOL))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def put(root, relative, data):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


def kinds(found):
    return [(path, kind) for path, kind, _detail in found]


def test_the_allow_list_holds_exactly_the_reviewed_lines(tool):
    assert set(tool.REVIEWED_MARKERS) == REVIEWED
    assert all(reason.strip() for reason in tool.REVIEWED_MARKERS.values())


@pytest.mark.parametrize("code_point", [
    0x00AD, 0x061C, 0x180E, 0x200B, 0x200D, 0x200E, 0x202A, 0x202E, 0x2028, 0x2060, 0x2066, 0x2069, 0x3164, 0xFE0F, 0xFEFF,
    0xE0001, 0xE0041, 0xE007F, 0xE0100, 0x0000, 0x0008, 0x001B, 0x0085, 0xE000], ids=lambda c: "U+%04X" % c)
@pytest.mark.parametrize("where", ["skills/qa-x/SKILL.md", "agents/qa-x.md"])
def test_a_hidden_character_is_a_problem_anywhere(tool, tmp_path, code_point, where):
    put(tmp_path, where, "one\ntwo %s three\n" % chr(code_point))
    [(path, kind, detail)] = tool.check(tmp_path, {})
    assert (path, kind) == (where, "hidden_character") and "line 2 column 5" in detail and "U+%04X" % code_point in detail


def test_a_mark_at_the_start_of_a_file_is_a_problem(tool, tmp_path):
    put(tmp_path, "agents/a.md", b"\xef\xbb\xbf# A\n")
    assert kinds(tool.check(tmp_path, {})) == [("agents/a.md", "hidden_character")]


def test_visible_text_in_any_script_is_not_a_problem(tool, tmp_path):
    put(tmp_path, "skills/qa-x/SKILL.md", "Revisi\u00f3n \u2014 \u00bfqu\u00e9? \u2192 \u65e5\u672c\u8a9e \u2713\r\n\tindented\n")
    assert tool.check(tmp_path, {}) == []


def test_a_marker_is_a_problem_unless_that_line_was_reviewed(tool, tmp_path):
    line = "It names text such as \"%s\"." % MARKER
    put(tmp_path, "skills/qa-x/SKILL.md", "# X\n  %s\n" % line)
    [(path, kind, detail)] = tool.check(tmp_path, {})
    assert (path, kind) == ("skills/qa-x/SKILL.md", "injection_marker") and "line 2" in detail and MARKER not in detail
    digest = hashlib.sha256(line.encode("utf-8")).hexdigest()
    reviewed = {("skills/qa-x/SKILL.md", digest): "quotes what is not followed"}
    assert tool.check(tmp_path, reviewed) == []
    # the entry covers that line, once, in that file
    put(tmp_path, "skills/qa-x/SKILL.md", "# X\n%s\n%s\n" % (line, line))
    assert kinds(tool.check(tmp_path, reviewed)) == [("skills/qa-x/SKILL.md", "injection_marker")]
    put(tmp_path, "skills/qa-x/SKILL.md", "# X\n%s Changed.\n" % line)
    assert kinds(tool.check(tmp_path, reviewed)) == [("skills/qa-x/SKILL.md", "injection_marker"), ("skills/qa-x/SKILL.md", "stale_review")]
    # and an entry whose line is gone is itself a problem, so the list cannot keep what nobody needs
    put(tmp_path, "skills/qa-x/SKILL.md", "# X\n")
    assert kinds(tool.check(tmp_path, reviewed)) == [("skills/qa-x/SKILL.md", "stale_review")]


def test_no_review_lets_a_hidden_character_through(tool, tmp_path):
    line = "%s%s" % (MARKER, chr(0x200B))
    put(tmp_path, "agents/a.md", line + "\n")
    reviewed = {("agents/a.md", hashlib.sha256(line.encode("utf-8")).hexdigest()): "reviewed"}
    assert kinds(tool.check(tmp_path, reviewed)) == [("agents/a.md", "hidden_character")]


def test_what_cannot_be_read_as_text_is_a_problem_not_a_skip(tool, tmp_path):
    put(tmp_path, "skills/qa-x/a.bin", b"\xff\xfeA\x00")
    put(tmp_path, "skills/qa-x/node_modules/b.md", b"\xe9\n")
    put(tmp_path, "outside.md", b"\xe9\n")
    os.symlink(str(tmp_path / "outside.md"), str(tmp_path / "skills" / "qa-x" / "link.md"))
    assert kinds(tool.check(tmp_path, {})) == [("skills/qa-x/a.bin", "not_text"), ("skills/qa-x/link.md", "not_a_regular_file"),
                                               ("skills/qa-x/node_modules/b.md", "not_text")]


def test_a_directory_that_cannot_be_listed_is_not_passed_over(tool, tmp_path, monkeypatch, capsys):
    """Outside git the tree is walked. The refusal is simulated: the containers run as root, whom no file mode stops."""
    put(tmp_path, "skills/qa-x/SKILL.md", "# X\n")
    put(tmp_path, "skills/qa-y/SKILL.md", "# Y\n")
    monkeypatch.setattr(tool, "REVIEWED_MARKERS", {})      # they name files of the suite, which this tree does not hold
    assert tool.main([str(tmp_path)]) == 0
    capsys.readouterr()
    listing, closed = os.scandir, str(tmp_path / "skills" / "qa-y")

    def scandir(path="."):
        if os.fspath(path) == closed:
            raise PermissionError(13, "Permission denied", closed)
        return listing(path)

    monkeypatch.setattr(os, "scandir", scandir)
    with pytest.raises(PermissionError):
        tool.check(tmp_path, {})
    assert tool.main([str(tmp_path)]) == 2
    out = capsys.readouterr().out
    assert closed in out and "problem(s)" not in out


def test_a_tree_with_nothing_to_scan_is_not_a_pass(tmp_path):
    done = subprocess.run([sys.executable, "-I", str(TOOL), str(tmp_path)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 2 and "0 problem" not in done.stdout
