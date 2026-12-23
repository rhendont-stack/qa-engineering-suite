"""Tests for tools/freeze_manifest.py's refusals (6b, Task 7): what the manifest of FREEZE-6b must not take in. The tool's other
behaviour is tested in tests/bench/test_freeze.py. Nothing is paid."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

import pytest

from helpers import REPO

TOOL = REPO / "tools" / "freeze_manifest.py"
FILES = ("benchmark/graders/grade_run.py", "benchmark/harness/judge.py", "benchmark/scenarios/f1-audit.json",
         "benchmark/answer-keys/rest-api.json", "benchmark/targets.json", "shared/policies/severity-rubric.json",
         "fixtures/rest-api/app.py", "tools/run_skill_eval.py", "tools/run_plugin_eval.py", "tools/build_evals.py",
         "skills/qa-a/evals/heldout-r1.json", "skills/qa-a/evals/plugin/prompts.json")


def run_tool(root, *args):
    return subprocess.run([sys.executable, "-I", str(TOOL), "--root", str(root)] + list(args),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)


@pytest.fixture
def tree(tmp_path):
    """A small repository with one file of each frozen group and its manifest written as ``freeze.json``."""
    root = tmp_path / "repo"
    for rel in FILES:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("content of %s\n" % rel, encoding="utf-8")
    done = run_tool(root, "--write", str(root / "freeze.json"))
    assert done.returncode == 0, done.stdout + done.stderr
    return root


@pytest.mark.parametrize("parent", ["benchmark", "fixtures", "shared/policies", "skills/qa-a", "skills/qa-a/evals"])
def test_freeze_manifest_refuses_a_link_among_parent_directories(tree, tmp_path, parent):
    """6a-P7 (6a-L174). Rule: a link was refused only as a covered path's last component. Location: ``freeze_manifest._walk``.
    Input class: a link among the parent directories of a frozen path, which leads the manifest to files outside the
    repository. It is refused by name (exit 3), for ``--check`` and ``--write`` alike."""
    elsewhere = tmp_path / "elsewhere"
    shutil.move(str(tree / parent), str(elsewhere))
    (tree / parent).symlink_to(elsewhere, target_is_directory=True)
    for mode in ("--check", "--write"):
        done = run_tool(tree, mode, str(tree / "freeze.json"))
        assert done.returncode == 3 and parent in done.stdout, (mode, done.stdout + done.stderr)
        assert "Traceback" not in done.stderr


def test_freeze_manifest_refuses_a_name_that_is_not_utf8(tree):
    """6a-L175. Rule: every file name was taken as text. Location: ``freeze_manifest._walk``. Input class: a file name among
    the covered paths that is not valid UTF-8. It is a refusal (exit 3) that names its folder, never a traceback."""
    for folder, name in (("benchmark/graders", b"name-\xff.md"), ("skills/qa-a/evals/plugin", b"name-\xff.md"),
                         ("skills/qa-a/evals", b"heldout-\xff.json")):
        bad = os.path.join(os.fsencode(str(tree / folder)), name)
        try:
            with open(bad, "wb") as handle:
                handle.write(b"x\n")
        except OSError:
            pytest.skip("this file system does not take a file name that is not UTF-8")
        for mode in ("--check", "--write"):
            done = run_tool(tree, mode, str(tree / "freeze.json"))
            assert done.returncode == 3 and folder in done.stdout, (mode, done.stdout + done.stderr)
            assert "Traceback" not in done.stderr
        os.remove(bad)


ROUND = {"round": 1, "files": ["benchmark/graders/grade_run.py"], "rule": "r", "location": "l", "input_class": "i",
         "regraded": ["f2-audit run1"]}


@pytest.mark.parametrize("field, value", [("round", "1"), ("round", True), ("round", 0), ("files", "grade_run.py"),
                                          ("files", [1]), ("rule", None), ("location", ["l"]), ("input_class", 3),
                                          ("regraded", "f2-audit run1"), ("regraded", [None]), ("regraded", 3)])
def test_freeze_manifest_refuses_round_entries_of_the_wrong_type(tree, field, value):
    """6a-L176. Rule: a round entry was checked for its keys only. Location: ``freeze_manifest.malformed``. Input class: a round
    entry whose values are of the wrong type. ``round`` is a number from 1, ``files`` and ``regraded`` lists of strings (the
    paths changed, the runs re-graded), and ``rule``, ``location`` and ``input_class`` strings. Anything else is a malformed
    manifest, and a well-typed entry is not."""
    path = tree / "freeze.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(dict(doc, rounds=[ROUND])), encoding="utf-8")
    assert run_tool(tree, "--check", str(path)).returncode == 0
    path.write_text(json.dumps(dict(doc, rounds=[dict(ROUND, **{field: value})])), encoding="utf-8")
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 1 and "bad_manifest" in done.stdout and "rounds[0]" in done.stdout, done.stdout
