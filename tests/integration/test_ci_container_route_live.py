"""D22's container route through a generated CI job, on a real docker engine (milestone 5b). Skipped unless
QA_TEST_CONTAINER_ENGINE is ``docker``, the engine a fresh CI workspace uses, and git is on the PATH.

A scratch repository records one container run with its own service. ``qa ci generate`` writes the job; its ``run:`` steps
then run, in order and as written, in a fresh clone at the target commit inside this test's container: the pins, the
``docker pull`` by digest of each image, the re-run and the bundle. The kernel's own launcher stands in for the tracked
one, as in ``test_generated_workflow_runs_on_a_fresh_checkout``. The bundle is ingested in the first workspace, where
every comparison must be matching and pinned. The hosted-runner run is deviation 109.

Every object has an exact name from a recorded execution ID, and nothing here lists or removes anything else.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import LAUNCHER as KERNEL_LAUNCHER
from qa import bundle, ci, config, container, execution, ledger, state, workspace

pytestmark = pytest.mark.docker

ACTOR = ledger.Actor(role="verifier", skill="qa-release", session="S-" + "0" * 26, independence="I1")
LAUNCHER = ".claude/skills/qa-release/scripts/qa.py"
CI_ENV = "ci-github"
NAME = "qa-reexecution-route"
# Two images of shared/policies/container-images.json: python-3.9 for the tests, python-newest for the service.
IMAGE = "python@sha256:2d97f6910b16bd338d3060f261f53f144965f755599aab1acda1e13cf1731b1b"
SERVICE_IMAGE = "python@sha256:65a65fc7b30b06cb6df4930fd4650697cb23f4c2698ab81fc87e4b031bc36928"
SERVE = "exec python -m http.server --bind 127.0.0.1 8080"
SERVICE_USER = "65534:65534"
ARGV = ("python3", "tests/route_check.py", "--out", "{evidence}/junit.xml")
REPORTS = (("junit", "{evidence}/junit.xml"),)
SERVED = b"served by the run's own service\n"
ROUTE_CHECK = ("import sys, time, urllib.request\n"
               "body = None\n"
               "for _ in range(150):\n"
               "    try:\n"
               "        body = urllib.request.urlopen('http://127.0.0.1:8080/tests/served.txt', timeout=2).read()\n"
               "        break\n"
               "    except OSError:\n"
               "        time.sleep(0.2)\n"
               "outcome = '' if body == %r else '<failure message=\"not served\"/>'\n"
               "out = sys.argv[sys.argv.index('--out') + 1]\n"
               "open(out, 'w').write('<testsuite tests=\"1\"><testcase classname=\"route\" name=\"served\">%%s</testcase>"
               "</testsuite>' %% outcome)\n" % SERVED)
LAUNCHER_TEXT = "# Stands for the launcher a project-scoped install tracks; the test runs the kernel's own instead.\n"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+00:00",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+00:00"}
SUFFIXES = ("", "-in", "-prep", "-ctl-in", "-install", "-svc", "-out")
VOLUMES = ("-work", "-evidence", "-ctl")
UNSET = ("CI", "NODE_ENV")  # what a run records as its environment values; neither side here sets them


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false",
                           "-c", "core.hooksPath=" + os.devnull, *args],
                          env=dict(os.environ, **GIT_ENV), check=True, capture_output=True)


def route_config():
    """An untrusted project, so every run goes through a container, with a ci environment authorized for its tests."""
    cfg = workspace.default_config("ci-container-route")
    cfg["project"]["trust"] = "untrusted"
    cfg["environments"].append({"id": CI_ENV, "class": "ci"})
    cfg["standing_authorizations"].append({"environment": CI_ENV, "activities": ["test-execution-local"]})
    return cfg


def scratch_repository(root: Path) -> Path:
    files = {"tests/route_check.py": ROUTE_CHECK.encode("utf-8"), "tests/served.txt": SERVED,
             LAUNCHER: LAUNCHER_TEXT.encode("utf-8"), ".qa/.gitignore": workspace.GITIGNORE.encode("utf-8"),
             ".qa/config.json": workspace.config_bytes(route_config())}
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.chmod(str(path), 0o644)
    git(root, "init", "-q")
    git(root, "add", "-f", "--", *files)
    git(root, "commit", "-q", "-m", "fixture")
    return root


def run_blocks(text):
    """The text of every ``run: |`` block, its lines joined with newlines."""
    lines, blocks = text.splitlines(), []
    for i, line in enumerate(lines):
        if line.strip() == "run: |":
            indent = len(line) - len(line.lstrip()) + 2
            body = []
            for following in lines[i + 1:]:
                if following.strip() and len(following) - len(following.lstrip()) < indent:
                    break
                body.append(following[indent:])
            blocks.append("\n".join(body).rstrip("\n"))
    return blocks


def workflow_of(ws, generated):
    lines = (ws.root / generated["patch"]).read_text(encoding="utf-8").splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines) if line.startswith("@@ ")) + 1
    return "".join(line[1:] for line in lines[start:])


def object_names(executions):
    names = ["qa-" + exe.lower() for exe in executions]
    return ([name + suffix for name in names for suffix in SUFFIXES],
            [name + suffix for name in names for suffix in VOLUMES])


def remove_exactly(engine, executions):
    """Remove, one exact name at a time, whatever a recorded run may have left."""
    containers, volumes = object_names(executions)
    for name in containers:
        engine.run(["rm", "-f", name], stdin_path=None, timeout_s=60, max_bytes=1 << 20)
    for name in volumes:
        engine.run(["volume", "rm", "-f", name], stdin_path=None, timeout_s=60, max_bytes=1 << 20)


def assert_nothing_left(engine, executions):
    containers, volumes = object_names(executions)
    for args in [["inspect", "--type=container", name] for name in containers] + [["volume", "inspect", name] for name in volumes]:
        done = engine.run(args, stdin_path=None, timeout_s=60, max_bytes=1 << 20)
        assert done.exit_code == 1 and b"no such" in done.stderr.lower(), (args, done.exit_code, done.stderr)


def recorded(ws):
    """The execution IDs ``ws`` recorded; none when there is no workspace yet, or its state cannot be read."""
    if ws is None:
        return []
    try:
        return list(state.load(ws)["executions"])
    except Exception:  # cleanup must not hide the failure that brought it here
        return []


def test_generated_job_steps_rerun_in_a_runner_container_and_the_bundle_matches(tmp_path):
    if os.environ.get("QA_TEST_CONTAINER_ENGINE") != container.DEFAULT_ENGINE:
        pytest.skip("tool missing: QA_TEST_CONTAINER_ENGINE is not docker, the engine a CI workspace uses")
    if shutil.which("git") is None:
        pytest.skip("tool missing: git")
    engine = container.Engine(container.DEFAULT_ENGINE)
    environ = {key: value for key, value in os.environ.items() if key not in UNSET}
    local = remote = None
    try:
        local = workspace.init_workspace(scratch_repository(tmp_path / "project"))[0]
        config.record_initialized(local, ACTOR)
        request = execution.RunRequest(command=list(ARGV), reports=REPORTS, container=IMAGE, service=SERVICE_IMAGE,
                                       service_run=SERVE, service_user=SERVICE_USER, timeout_s=300)
        result = execution.execute(local, ACTOR, request, environ=environ)
        assert (result["status"], result["reason"]) == ("passed", None), result
        local_exe = result["execution"]
        record = state.load(local)["executions"][local_exe]
        assert (record["isolation"], record["container"]["engine_kind"], record["git"]["dirty"]) == ("container", "local", False)
        assert record["container"]["service"]["removed"] is True

        out = ci.generate(local, ACTOR, platform="github-actions", environment=CI_ENV, executions=[local_exe],
                          launcher=LAUNCHER, name=NAME)
        assert (out["executions"], out["skipped"]) == ([local_exe], [])
        blocks = run_blocks(workflow_of(local, out))
        assert blocks[1:3] == ["docker pull " + IMAGE, "docker pull " + SERVICE_IMAGE], blocks

        runner = tmp_path / "runner"
        git(tmp_path, "clone", "-q", str(local.root), str(runner))
        git(runner, "checkout", "-q", out["target_commit"])
        temp = tmp_path / "runner-temp"
        temp.mkdir()
        job = dict(environ, RUNNER_TEMP=str(temp), GITHUB_RUN_ID="5", QA_SESSION="S-" + "2" * 26,
                   QA_PYTHON=sys.executable, QA_LAUNCHER=str(KERNEL_LAUNCHER))
        prefix = "python3 %s " % LAUNCHER
        for block in blocks:  # in order, as written: only the launcher is replaced
            script = '"$QA_PYTHON" "$QA_LAUNCHER" ' + block[len(prefix):] if block.startswith(prefix) else block
            assert block.startswith(prefix) or block.startswith("docker pull "), block
            done = subprocess.run(["sh", "-c", script], cwd=str(runner), capture_output=True, timeout=1800, env=job)
            if (runner / ".qa" / "ledger").exists():
                remote = workspace.init_workspace(runner)[0]
            assert done.returncode == 0, (block, done.stdout[-4000:], done.stderr[-4000:])

        st = state.load(remote)
        assert config.ci_pinned(st)
        [(remote_exe, run)] = st["executions"].items()
        assert (run["status"], run["environment_id"], run["isolation"]) == ("passed", CI_ENV, "container"), run["limitations"]
        assert run["container"]["service"]["removed"] is True and run["container"]["network_mode"] == "none"

        imported = bundle.ingest(local, ACTOR, temp / "qa-evidence-bundle.tar.gz")
        assert imported["comparisons"], imported
        assert all(c["matching"] is True and c["remote_pinned"] is True for c in imported["comparisons"]), imported
        assert [(c["local"], c["remote"]) for c in imported["comparisons"]] == [(local_exe, remote_exe)]
        assert_nothing_left(engine, [local_exe, remote_exe])
    finally:
        remove_exactly(engine, recorded(local) + recorded(remote))
