"""``.github/workflows/hosted-ci-route.yml``: the job `qa ci generate` writes for the fixture ``blocked-env``, on a GitHub-hosted
runner (deviation 109). A generated job checks out the project it was made for; here the project is not a repository of its
own, so the workflow builds it first with ``tools/hosted_route_project.py``. Everything after that step is the generator's text,
and these tests hold it to that, and the workflow to its trigger, pins and permissions. They do not show a hosted run.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys

import pytest

import test_ci
import test_run_container as daemon
from helpers import FIXTURES, REPO
from qa import ci, config, workspace

NAME = "hosted-ci-route"
WORKFLOW = REPO / ".github" / "workflows" / (NAME + ".yml")
TOOL = REPO / "tools" / "hosted_route_project.py"
READER = REPO / "skills" / "qa-release" / "scripts" / "_workflow_yaml.py"
PIN_STEP = "      - name: Pin the workspace to the accepted configuration\n"
CHECKOUT_STEP = "      - name: Check out the recorded commit\n"
# The generator writes one group per workflow, for a job started by hand. Here every pull request starts one, so each has its own.
GENERATED_GROUP = "      group: %s\n" % NAME
GROUP = "      group: %s-${{ github.event.pull_request.number }}\n" % NAME
WORKING_DIRECTORY = "    defaults:\n      run:\n        working-directory: project\n"
# The recorded run: the fixture's runner that finds no tests, told that an empty report is expected. A green job therefore says
# that the container started, wrote its report and was bundled. It says nothing about a test result, and nothing about the
# comparison with the recorded run, which happens later, where the bundle is ingested.
ARGV = ("python3", "runners/zero_tests.py", "{evidence}/junit.xml")
REPORTS = (("junit", "{evidence}/junit.xml"),)


def plain(node):
    """A ``_workflow_yaml`` tree as dicts, lists and strings; fails on anything the reader could not read."""
    kind = type(node).__name__
    if kind == "Scalar":
        return node.value
    if kind == "Mapping":
        return {key: plain(value) for key, _line, value in node.items}
    assert kind == "Sequence_", "line %d of the workflow could not be read" % node.line
    return [plain(item) for item in node.items]


def parsed():
    spec = importlib.util.spec_from_file_location("workflow_yaml_for_hosted", str(READER))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    reader = module.Reader(WORKFLOW.read_text(encoding="utf-8"))
    root = reader.document()
    assert reader.unreadable == []
    return plain(root)


def make_project(target):
    done = subprocess.run([sys.executable, "-I", str(TOOL), str(target)], capture_output=True, text=True, timeout=120, cwd=str(REPO))
    return done.returncode, json.loads(done.stdout)


def test_hosted_runner_workflow_is_pinned_and_read_only():
    doc, text = parsed(), WORKFLOW.read_text(encoding="utf-8")
    assert set(doc) == {"name", "on", "permissions", "jobs"}      # and so no workflow-wide env, defaults or concurrency
    assert doc["name"] == NAME
    assert doc["on"] == {"pull_request": {"branches": ["main"]}}      # and so never pull_request_target
    assert doc["permissions"] == {"contents": "read"}
    assert list(doc["jobs"]) == ["reexecute"]
    job = doc["jobs"]["reexecute"]
    assert job.get("permissions", {"contents": "read"}) == {"contents": "read"}
    uses = [step["uses"] for step in job["steps"] if "uses" in step]
    assert uses and "uses" not in job
    assert all(re.fullmatch(r"[a-z-]+/[a-z-]+@[0-9a-f]{40}", ref) for ref in uses), uses
    assert len(re.findall(r"\buses:", text)) == len(uses)
    # the same commits the generator's own policy pins, each with its tag beside it
    policy = {"%s@%s # %s" % (a["uses"], a["sha"], a["tag"]) for a in ci.load_actions().values()}
    assert set(re.findall(r"uses: (\S+ # \S+)$", text, re.M)) == policy
    assert re.findall(r"docker pull (\S+)", text) and all(re.search(r"@sha256:[0-9a-f]{64}$", image)
                                                          for image in re.findall(r"docker pull (\S+)", text))
    assert not re.search(r"\bsecrets\b", text) and "github.token" not in text
    checkouts = [step for step in job["steps"] if step.get("uses", "").startswith("actions/checkout@")]
    assert len(checkouts) == 1 and checkouts[0]["with"]["persist-credentials"] == "false"
    assert "ref" not in checkouts[0]["with"] and "repository" not in checkouts[0]["with"]


def test_the_fixture_project_is_the_same_commit_wherever_it_is_built(tmp_path):
    """The hosted run is compared with a run recorded elsewhere, which needs the same commit and the same configuration."""
    if shutil.which("git") is None:
        pytest.skip("tool missing: git")
    first, second = make_project(tmp_path / "a"), make_project(tmp_path / "b" / "project")
    assert first[0] == second[0] == 0 and first[1]["ok"] is True
    assert {k: v for k, v in first[1].items() if k != "root"} == {k: v for k, v in second[1].items() if k != "root"}
    root = tmp_path / "a"
    assert test_ci.head(root) == first[1]["commit"] and test_ci.config_hash_of(root) == first[1]["config_hash"]
    assert test_ci.git(root, "status", "--porcelain").stdout == b""
    listed = set(test_ci.git(root, "ls-files").stdout.decode("utf-8").splitlines())
    fixture = {p.relative_to(FIXTURES / "blocked-env").as_posix() for p in (FIXTURES / "blocked-env").rglob("*") if p.is_file()
               and "__pycache__" not in p.parts}
    launcher = {name for name in listed if name.startswith(".claude/skills/qa-release/scripts/")}
    assert test_ci.LAUNCHER in launcher and listed == fixture | launcher | {".qa/.gitignore", ".qa/config.json"}
    cfg = json.loads((root / ".qa" / "config.json").read_text(encoding="utf-8"))
    assert cfg["project"]["trust"] == "untrusted"      # so every run goes through a container
    assert cfg["standing_authorizations"] == [{"environment": test_ci.CI_ENV, "activities": ["test-execution-local"]}]
    # what is already there is never written over
    code, refused = make_project(root)
    assert (code, refused["ok"], refused["error"]) == (2, False, "exists")


def test_the_header_says_what_a_green_check_does_not_mean():
    header = " ".join(line.lstrip("# ") for line in WORKFLOW.read_text(encoding="utf-8").split("\nname:")[0].splitlines())
    assert "holds no tests" in header and "says nothing about test results" in header


def test_hosted_workflow_holds_the_job_qa_ci_generate_writes(tmp_path, fake_engine):
    """The committed text against the generator's, for the same run of the same project: the job's head, and every step after
    the project is there. Only the trigger, the concurrency group and the first two steps are this repository's own."""
    if shutil.which("git") is None:
        pytest.skip("tool missing: git")
    committed = WORKFLOW.read_text(encoding="utf-8")
    [exe] = re.findall(r"^      - name: Re-run (EXE-[0-9A-Z]{26})$", committed, re.M)
    assert make_project(tmp_path / "project")[0] == 0
    ws = workspace.init_workspace(tmp_path / "project")[0]
    config.record_initialized(ws, test_ci.ACTOR)
    empty = b'<testsuite name="smoke" tests="0"></testsuite>\n'
    daemon.answer_as_a_daemon(fake_engine, junit=empty)
    image = {entry["id"]: entry["image"] for entry in
             json.loads((REPO / "shared" / "policies" / "container-images.json").read_text(encoding="utf-8"))["images"]}["python-3.9"]
    result = test_ci.run_in(ws, argv=ARGV, reports=REPORTS, exe_id=exe, container=image, allow_empty=True)
    assert (result["execution"], result["status"]) == (exe, "passed"), result
    out = test_ci.generate(ws, [exe], name=NAME)
    assert (out["executions"], out["skipped"]) == ([exe], [])
    generated = test_ci.workflow_of(ws, out)
    assert generated.count(PIN_STEP) == committed.count(PIN_STEP) == 1
    assert committed.split(PIN_STEP)[1] == generated.split(PIN_STEP)[1]
    head = generated[generated.index("\njobs:\n"):generated.index(CHECKOUT_STEP)]
    assert committed.count(WORKING_DIRECTORY) == committed.count(GROUP) == head.count(GENERATED_GROUP) == 1
    as_generated = committed.replace(WORKING_DIRECTORY, "").replace(GROUP, GENERATED_GROUP)
    assert as_generated[as_generated.index("\njobs:\n"):].startswith(head)
    steps = parsed()["jobs"]["reexecute"]["steps"]
    assert [step["name"] for step in steps].index(PIN_STEP.split("name: ")[1].strip()) == 2      # nothing between the two and the pin
    own = steps[:2]
    assert own[0]["uses"].startswith("actions/checkout@")
    assert own[1]["working-directory"] == "." and own[1]["run"].strip() == "python3 -I tools/hosted_route_project.py project"
