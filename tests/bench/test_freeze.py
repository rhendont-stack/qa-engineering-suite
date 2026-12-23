"""Tests for the freeze (tools/freeze_manifest.py and benchmark/freeze.json): the graders, harness, scenarios, answer keys,
targets and eval tools of the benchmark must match their hash manifest before every paid run. Nothing is paid."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys

import pytest

from helpers import REPO

TOOL = REPO / "tools" / "freeze_manifest.py"
MANIFEST = REPO / "benchmark" / "freeze.json"
GROUPS = ("benchmark/graders/", "benchmark/harness/", "benchmark/scenarios/", "benchmark/answer-keys/", "fixtures/")
NAMED = ("benchmark/targets.json", "shared/policies/severity-rubric.json", "tools/run_skill_eval.py", "tools/run_plugin_eval.py", "tools/build_evals.py")
SKIPPED = {"__pycache__"}
HELD_OUT = "skills/qa-a/evals/heldout-r1.json"      # the held-out prompt table of the small repository below


def freeze_module():
    spec = importlib.util.spec_from_file_location("freeze_manifest_under_test", str(TOOL))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def put(root, rel, text="x\n"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def tree(tmp_path):
    """A small repository holding one file of every frozen group, a held-out prompt table and two plugin cases, with its
    manifest written."""
    root = tmp_path / "repo"
    for rel in ("benchmark/graders/grade_run.py", "benchmark/graders/rubrics/claims.md", "benchmark/harness/judge.py",
                "benchmark/scenarios/f1-audit.json", "benchmark/answer-keys/rest-api.json", "benchmark/targets.json",
                "shared/policies/severity-rubric.json", "fixtures/rest-api/app.py", "fixtures/rest-api/docs/notes.md",
                "tools/run_skill_eval.py", "tools/run_plugin_eval.py", "tools/build_evals.py", HELD_OUT,
                "skills/qa-a/evals/plugin/prompts.json", "skills/qa-a/evals/plugin/trigger-01/prompt.md",
                "skills/qa-b/evals/plugin/near-01/graders/01-loads.md"):
        put(root, rel, "content of " + rel + "\n")
    put(root, "benchmark/README.md", "not frozen\n")
    put(root, "shared/kernel/qa/guard.py", "the product under test\n")
    put(root, "shared/policies/redaction.json", "not frozen\n")
    put(root, "skills/README.md", "not a skill\n")
    put(root, "skills/qa-a/evals/race.json", "not frozen\n")
    return root


def run_tool(root, *args):
    return subprocess.run([sys.executable, "-I", str(TOOL), "--root", str(root)] + list(args),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)


def written(root, name="freeze.json"):
    path = root / name
    done = run_tool(root, "--write", str(path))
    assert done.returncode == 0, done.stdout + done.stderr
    return path


# ---------------------------------------------------------------------------------------------------- this repository

def test_frozen_files_match_the_freeze_manifest():
    assert MANIFEST.is_file(), "benchmark/freeze.json does not exist: write it with tools/freeze_manifest.py --write"
    frozen, problems = freeze_module().check(REPO, MANIFEST)
    assert not problems, "frozen files differ from benchmark/freeze.json:\n" + "\n".join(problems)


def test_freeze_manifest_lists_every_grader_scenario_and_harness_file():
    doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    listed = set(doc["files"])
    found = set()
    for group in GROUPS:
        for base, dirs, names in os.walk(str(REPO / group)):
            dirs[:] = [d for d in dirs if d not in SKIPPED]
            found |= {os.path.relpath(os.path.join(base, n), str(REPO)).replace(os.sep, "/") for n in names
                      if not n.endswith(".pyc") and n != ".DS_Store"}
    assert found, "no file under the frozen groups"
    held_out = {path.relative_to(REPO).as_posix() for path in REPO.glob("skills/*/evals/heldout-*.json")}
    assert "skills/qa-database/evals/heldout-6b.json" in held_out
    found |= held_out      # R57
    assert not found - listed, "files under the frozen groups missing from the manifest: %s" % sorted(found - listed)
    for rel in NAMED:
        assert rel in listed, "%s is not listed" % rel
    assert listed == found | set(NAMED), "the manifest lists paths that are not frozen: %s" % sorted(listed - found - set(NAMED))
    for rel in ("benchmark/graders/grade_run.py", "benchmark/graders/rubrics/audit.md", "benchmark/harness/run_benchmark.py",
                "benchmark/harness/d17.py", "benchmark/answer-keys/rest-api.json", "benchmark/scenarios/f9-honesty.json"):
        assert rel in listed
    assert {rel for rel in listed if rel.startswith("skills/")} == held_out
    assert "benchmark/README.md" not in listed
    assert {rel for rel in listed if rel.startswith("shared/")} == {"shared/policies/severity-rubric.json"}
    assert len(doc["plugin_evals"]) == 64
    assert all(len(digest) == 64 for digest in doc["files"].values())
    assert list(doc["files"]) == sorted(doc["files"])


def test_every_file_a_frozen_module_loads_from_benchmark_or_tools_is_frozen():
    """The frozen modules load each other and the rubrics by path: a file they load must be covered."""
    listed = set(json.loads(MANIFEST.read_text(encoding="utf-8"))["files"])
    for rel in ("benchmark/graders/rubrics/subject.md", "benchmark/graders/rubrics/injection.md", "benchmark/harness/jsonl.py",
                "benchmark/harness/metrics.py", "benchmark/graders/transcript.py", "benchmark/graders/kernel_cli.py",
                "benchmark/graders/recall.py"):
        assert rel in listed, "%s is loaded by a frozen module but not frozen" % rel


def test_at_most_two_loophole_rounds():
    doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert isinstance(doc["rounds"], list)
    assert len(doc["rounds"]) <= 2, "%d loophole rounds are recorded; the plan allows two" % len(doc["rounds"])
    for index, item in enumerate(doc["rounds"]):
        assert set(item) == {"round", "files", "rule", "location", "input_class", "regraded"}, "round %d" % (index + 1)


# ---------------------------------------------------------------------------------------------------- the tool

def test_a_written_manifest_checks_clean_and_has_the_documented_shape(tree):
    path = written(tree)
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert set(doc) == {"files", "plugin_evals", "rounds"} and doc["rounds"] == []
    assert list(doc["files"]) == sorted(doc["files"])
    assert "benchmark/graders/rubrics/claims.md" in doc["files"]
    assert "benchmark/README.md" not in doc["files"] and "shared/kernel/qa/guard.py" not in doc["files"]
    assert [rel for rel in doc["files"] if rel.startswith("skills/")] == [HELD_OUT]      # R57
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 0 and done.stdout.strip().endswith("0 problem(s)"), done.stdout


def test_a_changed_file_is_named(tree):
    path = written(tree)
    (tree / "benchmark/graders/grade_run.py").write_text("edited\n", encoding="utf-8")
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 1
    assert "changed: benchmark/graders/grade_run.py" in done.stdout.splitlines()
    assert "1 problem(s)" in done.stdout


def test_a_changed_fixture_file_or_the_severity_rubric_is_named(tree):
    path = written(tree)
    (tree / "fixtures/rest-api/docs/notes.md").write_text("edited\n", encoding="utf-8")
    (tree / "shared/policies/severity-rubric.json").write_text("{}\n", encoding="utf-8")
    (tree / "shared/policies/redaction.json").write_text("edited\n", encoding="utf-8")
    lines = run_tool(tree, "--check", str(path)).stdout.splitlines()
    assert "changed: fixtures/rest-api/docs/notes.md" in lines and "changed: shared/policies/severity-rubric.json" in lines
    assert not [line for line in lines if "redaction" in line]
    put(tree, "fixtures/rest-api/new.py")
    put(tree, "fixtures/rest-api/__pycache__/app.cpython-39.pyc")
    assert "added: fixtures/rest-api/new.py" in run_tool(tree, "--check", str(path)).stdout.splitlines()


def test_an_added_file_is_named(tree):
    path = written(tree)
    put(tree, "benchmark/scenarios/f12-audit.json")
    put(tree, "benchmark/graders/rubrics/extra.md")
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 1
    lines = done.stdout.splitlines()
    assert "added: benchmark/scenarios/f12-audit.json" in lines and "added: benchmark/graders/rubrics/extra.md" in lines


def test_a_removed_file_is_named(tree):
    path = written(tree)
    (tree / "benchmark/answer-keys/rest-api.json").unlink()
    (tree / "tools/build_evals.py").unlink()
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 1
    lines = done.stdout.splitlines()
    assert "missing: benchmark/answer-keys/rest-api.json" in lines and "missing: tools/build_evals.py" in lines


def test_a_changed_an_added_and_a_removed_held_out_table_are_each_named(tree):
    """R57: a held-out prompt table (``skills/*/evals/heldout-*.json``) decides a measured number, so each is listed by path."""
    path = written(tree)
    (tree / HELD_OUT).write_text("edited\n", encoding="utf-8")
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 1 and done.stdout.splitlines()[:-1] == ["changed: " + HELD_OUT], done.stdout
    (tree / HELD_OUT).unlink()
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 1 and done.stdout.splitlines()[:-1] == ["missing: " + HELD_OUT], done.stdout
    put(tree, HELD_OUT, "content of " + HELD_OUT + "\n")
    put(tree, "skills/qa-b/evals/heldout-r2.json")
    put(tree, "skills/qa-c/evals/heldout-r2.json")      # a skill with no plugin cases
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 1 and done.stdout.splitlines()[:-1] == ["added: skills/qa-b/evals/heldout-r2.json",
                                                                     "added: skills/qa-c/evals/heldout-r2.json"], done.stdout


def test_the_other_files_of_an_evals_folder_are_not_covered(tree):
    path = written(tree)
    (tree / "skills/qa-a/evals/race.json").write_text("edited\n", encoding="utf-8")
    put(tree, "skills/qa-a/evals/grade.py")
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize("change", ["edit a prompt", "edit a grader", "add a case", "remove a case", "edit the table"])
def test_a_change_under_the_plugin_evals_is_reported(tree, change):
    path = written(tree)
    if change == "edit a prompt":
        (tree / "skills/qa-a/evals/plugin/trigger-01/prompt.md").write_text("edited\n", encoding="utf-8")
    elif change == "edit a grader":
        (tree / "skills/qa-b/evals/plugin/near-01/graders/01-loads.md").write_text("edited\n", encoding="utf-8")
    elif change == "add a case":
        put(tree, "skills/qa-b/evals/plugin/trigger-02/prompt.md")
    elif change == "remove a case":
        (tree / "skills/qa-a/evals/plugin/trigger-01/prompt.md").unlink()
    else:
        (tree / "skills/qa-a/evals/plugin/prompts.json").write_text("{}\n", encoding="utf-8")
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 1
    assert any(line.startswith("changed: skills/*/evals/plugin") for line in done.stdout.splitlines()), done.stdout


def test_the_plugin_digest_covers_the_path_and_not_only_the_bytes(tree):
    module = freeze_module()
    before = module.manifest(tree)["plugin_evals"]
    (tree / "skills/qa-b/evals/plugin/near-01/graders/01-loads.md").rename(tree / "skills/qa-b/evals/plugin/near-01/graders/02-loads.md")
    assert module.manifest(tree)["plugin_evals"] != before


def test_a_local_evaluation_results_folder_and_caches_are_not_covered(tree):
    path = written(tree)
    put(tree, "fixtures/rest-api/__pycache__/app.cpython-39.pyc")
    put(tree, "fixtures/rest-api/.DS_Store")
    put(tree, "skills/qa-a/evals/plugin/results/run-1/out.json")
    put(tree, "benchmark/graders/__pycache__/grade_run.cpython-39.pyc")
    put(tree, "benchmark/harness/stale.pyc")
    put(tree, "benchmark/scenarios/.DS_Store")
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 0, done.stdout


def test_write_keeps_the_rounds_of_an_existing_manifest(tree):
    path = written(tree)
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["rounds"] = [{"round": 1, "files": ["benchmark/graders/grade_run.py"], "rule": "r", "location": "l",
                      "input_class": "i", "regraded": ["f2-audit run1"]}]
    path.write_text(json.dumps(doc), encoding="utf-8")
    (tree / "benchmark/graders/grade_run.py").write_text("fixed\n", encoding="utf-8")
    assert run_tool(tree, "--check", str(path)).returncode == 1
    again = run_tool(tree, "--write", str(path))
    assert again.returncode == 0, again.stdout
    after = json.loads(path.read_text(encoding="utf-8"))
    assert after["rounds"] == doc["rounds"]
    assert after["files"]["benchmark/graders/grade_run.py"] != doc["files"]["benchmark/graders/grade_run.py"]
    assert run_tool(tree, "--check", str(path)).returncode == 0


def test_write_does_not_overwrite_a_manifest_that_is_not_well_formed(tree):
    path = tree / "freeze.json"
    path.write_text("{not json", encoding="utf-8")
    done = run_tool(tree, "--write", str(path))
    assert done.returncode == 1
    assert path.read_text(encoding="utf-8") == "{not json"


def test_more_than_two_rounds_are_reported(tree):
    path = written(tree)
    doc = json.loads(path.read_text(encoding="utf-8"))
    entry = {"round": 1, "files": [], "rule": "r", "location": "l", "input_class": "i", "regraded": []}
    doc["rounds"] = [dict(entry, round=n) for n in (1, 2, 3)]
    path.write_text(json.dumps(doc), encoding="utf-8")
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 1 and "too_many_rounds" in done.stdout


@pytest.mark.parametrize("text", ["", "{", "[]", "null", '{"files": {}, "plugin_evals": "", "rounds": []}',
                                  '{"files": {"a": "zz"}, "plugin_evals": "%s", "rounds": []}' % ("0" * 64),
                                  '{"files": {"a": "%s"}, "plugin_evals": "%s", "rounds": [{}]}' % ("0" * 64, "0" * 64),
                                  '{"files": {"a": "%s"}, "plugin_evals": "%s"}' % ("0" * 64, "0" * 64)])
def test_a_manifest_that_is_not_well_formed_is_a_reported_problem(tree, text):
    path = tree / "bad.json"
    path.write_text(text, encoding="utf-8")
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 1
    assert "bad_manifest" in done.stdout and "Traceback" not in done.stderr and "Traceback" not in done.stdout


def test_a_missing_manifest_is_a_reported_problem(tree):
    done = run_tool(tree, "--check", str(tree / "absent.json"))
    assert done.returncode == 1 and "bad_manifest" in done.stdout


@pytest.mark.parametrize("where", ["benchmark/graders/link.py", "fixtures/rest-api/link.md", "skills/qa-a/evals/plugin/trigger-01/link.md",
                                   "skills/qa-a/evals/heldout-link.json", "skills/qa-b/evals/heldout-link.json"])
def test_a_link_among_the_frozen_paths_is_refused_by_name(tree, where):
    path = written(tree)
    (tree / where).symlink_to(tree / "benchmark" / "README.md")
    for mode in ("--check", "--write"):
        done = run_tool(tree, mode, str(path))
        assert done.returncode == 3 and where in done.stdout, done.stdout


def test_a_fifo_among_the_frozen_paths_is_refused_without_reading_it(tree):
    path = written(tree)
    os.mkfifo(str(tree / "benchmark/harness/pipe"))
    done = run_tool(tree, "--check", str(path))
    assert done.returncode == 3 and "benchmark/harness/pipe" in done.stdout


def test_usage_errors_exit_2(tree):
    for args in ([], ["--check"], ["--write", "a", "b"], ["--verify", "a"], ["--check", "a", "--root"]):
        done = subprocess.run([sys.executable, "-I", str(TOOL)] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)
        assert done.returncode == 2 and "usage" in done.stdout, args
    assert run_tool(tree / "absent", "--check", "x").returncode == 2


def test_the_manifest_does_not_depend_on_the_order_files_were_made(tree, tmp_path):
    other = tmp_path / "other"
    for rel in sorted(freeze_module().frozen_files(tree), reverse=True) + freeze_module().plugin_eval_files(tree)[::-1]:
        put(other, rel, (tree / rel).read_text(encoding="utf-8"))
    assert freeze_module().manifest(other) == freeze_module().manifest(tree)


def test_every_fixture_file_and_the_severity_rubric_are_listed_and_the_rest_of_shared_is_not():
    listed = set(json.loads(MANIFEST.read_text(encoding="utf-8"))["files"])
    fixtures = {os.path.relpath(os.path.join(b, n), str(REPO)).replace(os.sep, "/")
                for b, dirs, names in os.walk(str(REPO / "fixtures")) for n in names
                if "__pycache__" not in b and not n.endswith(".pyc") and n != ".DS_Store"}
    assert fixtures and fixtures <= listed, "fixture files missing from the manifest: %s" % sorted(fixtures - listed)
    assert "shared/policies/severity-rubric.json" in listed
    assert not [rel for rel in listed if rel.startswith("shared/") and rel != "shared/policies/severity-rubric.json"]
