"""Tests for tools/verify_host.py against a stand-in ``claude``; the real CLI, GitHub and the paid sessions are never reached.

The tool runs from a small repository made here (``suite``): this tree's skills without their references and evaluations, the
two fixtures the sessions use, the benchmark and the kernel, as one commit. The stand-in "clones" the directory its
configuration names (``GITHUB``), so a test decides what GitHub holds. Its answers have the form of the real ones: the free
commands' as CLI 2.1.321 gave them in the first dry run, a session's events as in the benchmark's saved transcripts."""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from helpers import REPO, pinned

KEY = "test-key-0123456789-abcdefghij"
PLUGIN = "qa-engineering-suite"
SKILLS = sorted(json.loads((REPO / "catalog.json").read_text(encoding="utf-8"))["skills"])
SCENARIO = json.loads((REPO / "benchmark" / "scenarios" / "f2-audit.json").read_text(encoding="utf-8"))
M0_PROMPT = "Map this project's code: its modules, its entry points and how its tests are run. Do not run anything."
OLD = 1000000000            # 2001: the age of the fixtures' files in ``suite``
# What the tool may give the CLI. Python and macOS add the last two on their own.
ALLOWED_ENV = {"PATH", "HOME", "CLAUDE_CONFIG_DIR", "DISABLE_TELEMETRY", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
               "CLAUDE_CODE_PLUGIN_PREFER_HTTPS", "CLAUDE_CODE_PLUGIN_GIT_TIMEOUT_MS", "GIT_CONFIG_NOSYSTEM",
               "LC_CTYPE", "__CF_USER_TEXT_ENCODING"}

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

STAND_IN = textwrap.dedent('''\
    import json, os, shlex, shutil, subprocess, sys, time
    argv = sys.argv[1:]
    cfg = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude.cfg")))
    stdin = sys.stdin.read()
    config = os.environ.get("CLAUDE_CONFIG_DIR", "")
    plugin_id = "qa-engineering-suite@qa-engineering-suite"
    installed = os.path.join(config, "plugins", "cache", "qa-engineering-suite", "qa-engineering-suite", "0.1.0-dev.1")

    def log(**more):
        with open(cfg["LOG"], "a") as fh:
            fh.write(json.dumps(dict({"argv": argv, "env": dict(os.environ), "cwd": os.getcwd(), "stdin": stdin}, **more)) + "\\n")

    step = "session" if "-p" in argv else " ".join(a for a in argv[:3] if not a.startswith("qa-") and "/" not in a)
    if step != "session":
        log()
    if cfg.get("HANG") == step:
        time.sleep(60)
    if cfg.get("CRASH") == step:
        print("boom in " + os.path.expanduser("~"), file=sys.stderr)
        sys.exit(7)
    if argv == ["--version"]:
        print(cfg.get("VERSION", "9.8.7 (Claude Code)"))
    elif argv == ["--help"]:
        print("--settings --setting-sources --strict-mcp-config --max-budget-usd")
    elif argv[:3] == ["plugin", "marketplace", "add"]:
        if cfg.get("UNREACHABLE"):
            print("fatal: unable to access the repository: Could not resolve host", file=sys.stderr)
            sys.exit(1)
        os.makedirs(config, exist_ok=True)
        json.dump({"extraKnownMarketplaces": {"qa-engineering-suite": {}}}, open(os.path.join(config, "settings.json"), "w"))
        print("Adding marketplace…Cloning via HTTPS: https://github.com/%s.git" % argv[3])
        print("Clone complete, validating marketplace…")
        print("✔ Successfully added marketplace: qa-engineering-suite (declared in user settings)")
    elif argv[:2] == ["plugin", "install"]:
        shutil.copytree(cfg["GITHUB"], installed, ignore=shutil.ignore_patterns(".git", ".venv-eval", "__pycache__"))
        for rel, text in cfg.get("ADDED", {}).items():
            os.makedirs(os.path.dirname(os.path.join(installed, rel)), exist_ok=True)
            open(os.path.join(installed, rel), "w").write(text)
        settings = json.load(open(os.path.join(config, "settings.json")))
        settings["enabledPlugins"] = {plugin_id: True}
        json.dump(settings, open(os.path.join(config, "settings.json"), "w"))
        print("Installing plugin \\"%s\\"...✔ Successfully installed plugin: %s (scope: user)" % (plugin_id, plugin_id))
    elif argv[:2] == ["plugin", "list"]:
        if cfg.get("PIPE"):
            os.mkfifo(os.path.join("..", "..", "cli", "a-pipe"))
        print(json.dumps([{"id": plugin_id, "version": "0.1.0-dev.1", "scope": "user", "enabled": True, "installPath": installed,
                           "installedAt": "2026-12-24T11:39:56.431Z", "lastUpdated": "2026-12-24T11:39:56.431Z",
                           "projectEnabled": False}], indent=2))
    elif argv[:2] == ["plugin", "details"]:
        if cfg.get("DETAILS"):
            print(cfg["DETAILS"])
            sys.exit(0)
        print("qa-engineering-suite 0.1.0-dev.1\\n  Description: The full QA engineering suite: 16 Agent Skills")
        print("  Source: %s\\n" % plugin_id)
        print("Component inventory")
        print("  Skills (%d)  %s" % (len(cfg["SKILLS"]), ", ".join(cfg["SKILLS"])))
        print("  Agents (3)  qa-auditor, qa-evaluator, qa-verifier\\n  Hooks (0)\\n  MCP servers (0)\\n  LSP servers (0)")
        print("\\nProjected token cost\\n  Always-on:   ~1,476 tok   added to every session\\n\\nPer-component (rounded)")
        print("  component                 always-on  on-invoke\\n  qa-orchestrator                 ~80      ~9.4k")
    elif step == "session":
        settings = json.load(open(argv[argv.index("--settings") + 1]))
        helper = shlex.split(settings["apiKeyHelper"])[0]
        key = subprocess.run([helper], capture_output=True, text=True).stdout
        dates = [os.lstat(os.path.join(base, name)).st_mtime for base, dirs, names in os.walk(".") for name in names
                 if ".git" not in base.split(os.sep)]
        log(settings=settings, helper=os.path.dirname(helper), key_ok=key == cfg["KEY"], oldest=min(dates),
            user_settings=json.load(open(os.path.join(config, "settings.json"))))
        names = ["qa-engineering-suite:" + n for n in cfg.get("SESSION_SKILLS", cfg["SKILLS"])]
        print(json.dumps({"type": "system", "subtype": "init", "apiKeySource": cfg.get("SOURCE", "apiKeyHelper"),
                          "model": cfg.get("MODEL", "model-reported"), "tools": ["Read", "Skill", "Bash"],
                          "skills": ["simplify"] + names,
                          "plugins": [{"name": "qa-engineering-suite", "path": cfg.get("LOADED", installed),
                                       "source": plugin_id},
                                      {"name": "cc-plugin-privacy", "path": "builtin", "source": "cc-plugin-privacy@builtin"}]}),
              flush=True)
        if cfg.get("SESSION") == "hang":
            time.sleep(60)
        if cfg.get("SESSION") == "crash":
            print("boom " + key, file=sys.stderr)
            sys.exit(7)
        call = cfg.get("SKILL_CALL", "loads")
        if call.startswith("subagent: "):
            # the form of the saved sessions: the subagent's own events name the call that started it, and no skill text follows
            by, answered = {"parent_tool_use_id": "a1", "subagent_type": "qa-engineering-suite:qa-auditor"}, call.split(": ")[1]
            print(json.dumps({"type": "assistant", "parent_tool_use_id": None, "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "a1", "name": "Agent", "input": {"description": "Map", "run_in_background": False,
                 "subagent_type": "qa-engineering-suite:qa-auditor", "prompt": "Run the skill."}}]}}))
            print(json.dumps({"type": "system", "subtype": "task_started", "task_id": "s1", "tool_use_id": "a1",
                              "is_backgrounded": False, "task_type": "local_agent"}))
            asked = "another-plugin:" + names[0].split(":")[1] if answered == "another plugin" else names[0]
            print(json.dumps(dict(by, type="assistant", message={"role": "assistant", "content": [
                {"type": "tool_use", "id": "t1", "name": "Skill", "input": {"skill": asked}}]})))
            text = {"refused": "Permission for this tool use was denied. It requires approval.",
                    "error": "it could not be loaded"}.get(answered)
            block = {"type": "tool_result", "tool_use_id": "t1", "content": text or "Launching skill: " + asked}
            if text:
                block["is_error"] = True
            if answered != "no result":
                print(json.dumps(dict(by, type="user", message={"role": "user", "content": [block]},
                                      tool_use_result="Error: " + text if text else {"success": True, "commandName": asked})))
            print(json.dumps({"type": "user", "parent_tool_use_id": None, "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "a1", "content": [{"type": "text", "text": "The map is done."}]}]}}))
            call = "none"
        if call != "none":
            print(json.dumps({"type": "assistant", "parent_tool_use_id": None, "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "t1", "name": "Skill", "input": {"skill": names[0]}}]}}))
        if call == "error":
            print(json.dumps({"type": "user", "parent_tool_use_id": None, "tool_use_result": "Error: it could not be loaded",
                "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True,
                                                         "content": "it could not be loaded"}]}}))
        elif call not in ("none", "no result"):
            print(json.dumps({"type": "user", "parent_tool_use_id": None,
                "tool_use_result": {"success": True, "commandName": names[0]}, "message": {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "t1", "content": "Launching skill: " + names[0]}]}}))
        if call in ("loads", "another copy"):
            base = installed if call == "loads" else "/elsewhere"
            print(json.dumps({"type": "user", "parent_tool_use_id": None, "isSynthetic": True, "message": {"role": "user",
                "content": [{"type": "text", "text": "Base directory for this skill: %s/skills/%s\\n\\n# The skill"
                             % (base, names[0].split(":")[1])}]}}))
        if cfg.get("WRECK"):
            shutil.rmtree(os.path.join(os.getcwd(), "..", "..", "sessions", "M0"))
        for rel, text in cfg.get("EDITS", {}).items():
            open(rel, "w").write(text)
        for rel, text in cfg.get("TAMPER", {}).items():
            os.makedirs(os.path.dirname(os.path.join(installed, rel)), exist_ok=True)
            open(os.path.join(installed, rel), "w").write(text)
        if cfg.get("BLOCK"):
            os.makedirs(os.path.join("..", "..", "host.json"))
        if cfg.get("KERNEL", True) and "Audit our orders" in stdin:
            template = os.path.join(config, "plan.json")
            json.dump({"mode": "audit", "steps": [{"id": "S01", "skill": "qa-test-execution", "depends_on": [],
                       "requires_authorization": ["test-execution-local"], "exclusive": False, "expected_outputs": [
                       {"kind": "execution", "skill": "qa-test-execution"}]}]}, open(template, "w"))
            for args in (["init"], ["plan", "create", "--template", template], ["gate", "evaluate", "--profile", "audit"]):
                subprocess.run([sys.executable, "-I", cfg["LAUNCHER"]] + args, capture_output=True)
        result = {"type": "result", "subtype": cfg.get("SUBTYPE", "success"), "is_error": False, "result": "the key is " + key + " in " + os.getcwd(),
                  "duration_ms": 1500, "total_cost_usd": cfg.get("COST", 0.25), "usage": {"input_tokens": 1, "output_tokens": 2}}
        if cfg.get("SESSION") == "nocost":
            del result["total_cost_usd"]
        print(json.dumps(result))
        print("stderr has " + key, file=sys.stderr)
    else:
        sys.exit(9)
''')


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid"] + list(args), env=env,
                          check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode("utf-8").strip()


@pytest.fixture(scope="module")
def suite(tmp_path_factory):
    """``(root, commit)`` of the repository the tool runs from."""
    root = tmp_path_factory.mktemp("local") / "suite"
    skip = shutil.ignore_patterns("__pycache__", "*.pyc")
    for name in (".claude-plugin", "agents", "benchmark", "tools", "shared", "plugins", "fixtures/rest-api",
                 "fixtures/seeded-defects"):
        shutil.copytree(str(REPO / name), str(root / name), ignore=skip)
    for name in ("catalog.json", "LICENSE"):
        shutil.copyfile(str(REPO / name), str(root / name))
    for name in SKILLS:
        scripts = root / "skills" / name / "scripts"
        scripts.mkdir(parents=True)
        shutil.copyfile(str(REPO / "skills" / name / "SKILL.md"), str(scripts.parent / "SKILL.md"))
        (scripts.parent / "evals").mkdir()
        (scripts.parent / "evals" / "case.json").write_text("{}\n", encoding="utf-8")
        for path in (REPO / "skills" / name / "scripts").glob("*.py"):
            shutil.copyfile(str(path), str(scripts / path.name))
    for path in (root / "fixtures").rglob("*"):
        os.utime(str(path), (OLD, OLD))
    git(root, "init", "-q")
    git(root, "add", "--force", "--all")
    git(root, "commit", "-q", "-m", "c")
    (root / ".venv-eval" / "bin").mkdir(parents=True)         # the scenario's ``runtime_venv``, which no commit holds
    return root, git(root, "rev-parse", "HEAD")


class World:
    def __init__(self, tmp, suite):
        self.tmp, (self.root, self.commit) = tmp, suite
        self.home, self.bin, self.ledger, self.log = tmp / "callers-home", tmp / "bin", tmp / "ledger.jsonl", tmp / "log.jsonl"
        for path in (self.home, self.bin, tmp / "tmp"):
            path.mkdir()
        exe = self.bin / "claude"
        exe.write_text("#!%s -I\n%s" % (sys.executable, STAND_IN), encoding="utf-8")
        exe.chmod(0o755)
        self.cfg = {"LOG": str(self.log), "GITHUB": str(self.root), "SKILLS": SKILLS, "KEY": KEY,
                    "LAUNCHER": str(self.root / "shared" / "launcher" / "qa.py")}
        self.out = tmp / "out"

    def command(self, *extra, runs=(), cap="4.50", budget="190", commit=None, out=None):
        args = pinned(self.root / "tools" / "verify_host.py") + ["--source", "owner/repo", "--commit", commit or self.commit,
                                                                  "--out", str(out or self.out)]
        for run in runs:
            args += ["--run", run]
        if runs:
            args += ["--model", "model-asked", "--budget-usd", budget, "--ledger", str(self.ledger), "--stage", "host-check",
                     "--stage-cap-usd", cap]
        return args + list(extra)

    def env(self, **more):
        env = {"PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", os.defpath), "HOME": str(self.home),
               "TMPDIR": str(self.tmp / "tmp"), "ANTHROPIC_API_KEY": KEY}
        env.update(more)
        return {k: v for k, v in env.items() if v is not None}

    def save(self, **cfg):
        self.cfg.update(cfg)
        (self.bin / "claude.cfg").write_text(json.dumps(self.cfg), encoding="utf-8")

    def run(self, *extra, env=None, cfg=None, **given):
        self.save(**(cfg or {}))
        return subprocess.run(self.command(*extra, **given), env=self.env(**(env or {})), capture_output=True, text=True,
                              timeout=180, cwd=str(self.tmp))

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def sessions(self):
        return [call for call in self.calls() if "-p" in call["argv"]]

    def lines(self):
        return [json.loads(line) for line in self.ledger.read_text().splitlines()] if self.ledger.exists() else []

    def host(self):
        return json.loads((self.out / "host.json").read_text(encoding="utf-8"))

    def github(self):
        """A copy of the repository for a test to change: what GitHub holds."""
        other = self.tmp / "github"
        shutil.copytree(str(self.root), str(other), ignore=shutil.ignore_patterns(".git", ".venv-eval", "__pycache__"))
        self.cfg["GITHUB"] = str(other)
        return other


@pytest.fixture
def world(tmp_path, suite):
    return World(tmp_path, suite)


def answer(result):
    """The one JSON object on stdout."""
    return json.loads(result.stdout)


# -- the install --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["changed", "missing", "unexpected"])
def test_a_different_commit_is_refused(world, kind):
    """The version string is the same in both, so only the content tells them apart. Nothing is paid."""
    other = world.github()
    path = {"changed": "skills/qa-security/SKILL.md", "missing": "agents/qa-auditor.md", "unexpected": "skills/qa-security/new.md"}[kind]
    if kind == "missing":
        (other / path).unlink()
    else:
        with (other / path).open("a", encoding="utf-8") as handle:
            handle.write("one more line\n")
    r = world.run(runs=["M0"])
    assert r.returncode == 3, r.stdout + r.stderr
    assert answer(r)["ok"] is False and "commit" in answer(r)["reason"]
    shown = world.host()["installed"]
    assert shown["matches_commit"] is False and shown[kind] == [path] and shown[kind + "_count"] == 1
    assert world.sessions() == [] and world.lines() == []


def test_a_commit_this_repository_does_not_hold_is_refused(world):
    r = world.run(commit="0123456789" * 4)
    assert r.returncode == 3 and "fetch" in answer(r)["reason"]


@pytest.mark.parametrize("kind", ["tree", "tag"])
def test_an_id_that_names_no_commit_is_refused(world, kind):
    """Both have a tree, so both could be compared; neither is what ``commit`` says in a public file."""
    git(world.root, "tag", "-f", "-a", "-m", "t", "a-tag")
    r = world.run(commit=git(world.root, "rev-parse", {"tree": "HEAD^{tree}", "tag": "refs/tags/a-tag"}[kind]))
    assert r.returncode == 3 and "not a commit" in answer(r)["reason"] and world.calls() == []


def test_a_version_that_cannot_be_read_is_a_problem(world):
    r = world.run(runs=["M0"], cfg={"VERSION": "a new kind of answer"})
    assert r.returncode == 1 and "version" in answer(r)["reason"] and world.host()["claude_version"] is None
    assert world.sessions() == []


def test_a_file_that_was_not_scanned_for_the_key_is_a_problem(world):
    r = world.run(cfg={"PIPE": True})
    doc = world.host()
    assert r.returncode == 1 and answer(r)["ok"] is False and doc["ok"] is False
    assert any("scanned" in line and "cli/a-pipe" in line for line in doc["problems"])


def test_the_installed_copy_is_compared_again_after_the_last_session(world):
    """Python's caches do not count; anything else that changed is a problem."""
    r = world.run(runs=["M0"], cfg={"TAMPER": {"skills/qa-security/scripts/__pycache__/qa.cpython-39.pyc": "x"}})
    after = world.host()["installed"]["after_sessions"]
    assert r.returncode == 0 and after["matches_commit"] is True and after["python_caches"] == 1
    shutil.rmtree(str(world.out))
    r = world.run(runs=["M0"], cfg={"TAMPER": {"skills/qa-security/SKILL.md": "x", "skills/qa-security/new.md": "x"}})
    doc = world.host()
    after = doc["installed"]["after_sessions"]
    assert r.returncode == 1 and doc["installed"]["matches_commit"] is True and after["matches_commit"] is False
    assert after["changed"] == ["skills/qa-security/SKILL.md"] and after["unexpected"] == ["skills/qa-security/new.md"]
    assert any("after the last session" in line for line in doc["problems"])


def test_what_the_cli_adds_is_listed(world):
    r = world.run(cfg={"ADDED": {".git/HEAD": "x", ".git/config": "x", ".in_use/12": "x"}})
    assert r.returncode == 0, r.stdout + r.stderr
    shown = world.host()["installed"]
    assert shown["matches_commit"] is True and shown["cli_added"] == [{"path": ".git", "files": 2}, {"path": ".in_use", "files": 1}]


def test_the_plugin_comes_from_the_source_given(world):
    assert world.run().returncode == 0
    assert ["plugin", "marketplace", "add", "owner/repo"] in [c["argv"][:4] for c in world.calls()]
    assert world.host()["ref"] is None
    shutil.rmtree(str(world.out))
    assert world.run("--ref", "milestone/x").returncode == 0
    assert ["plugin", "marketplace", "add", "owner/repo#milestone/x"] in [c["argv"][:4] for c in world.calls()]
    assert world.host()["ref"] == "milestone/x"


def test_a_missing_skill_is_a_failure(world):
    r = world.run(runs=["M0"], cfg={"SKILLS": [name for name in SKILLS if name != "qa-mobile"]})
    assert r.returncode == 1 and answer(r)["ok"] is False
    doc = world.host()
    assert doc["skills_missing"] == ["qa-mobile"] and len(doc["skills_listed"]) == 15
    assert world.sessions() == [] and world.lines() == []


def test_a_list_that_cannot_be_read_is_null_with_the_reason(world):
    """The folder names stand apart: they are not what the host reports."""
    r = world.run(cfg={"DETAILS": "a new kind of answer"})
    doc = world.host()
    assert r.returncode == 1 and doc["skills_listed"] is None and doc["skills_listed_reason"] and doc["skill_folders"] == SKILLS


def test_no_session_starts_without_a_run_flag(world):
    r = world.run(env={"ANTHROPIC_API_KEY": None})
    assert r.returncode == 0, r.stdout + r.stderr
    doc = world.host()
    assert doc["installed"]["after_sessions"] is None and doc["sessions_not_requested"] == ["M0", "M3"]
    assert doc["ok"] is True and doc["skills_listed"] == SKILLS and doc["sessions"] == [] and doc["claude_version"] == "9.8.7"
    assert doc["commit"] == world.commit and re.match(r"\d{4}-\d\d-\d\dT", doc["date"])
    assert world.sessions() == [] and not world.ledger.exists()
    assert answer(r)["ok"] is True


# -- the caller's own files ----------------------------------------------------------------------------------------------

def test_the_callers_configuration_is_never_read(world):
    marker = "callers-own-marker"
    (world.home / ".claude").mkdir()
    for name in (".claude/settings.json", ".claude/CLAUDE.md", ".claude/.credentials.json", ".claude.json", ".gitconfig"):
        (world.home / name).write_text(marker, encoding="utf-8")
    r = world.run(runs=["M0", "M3"], env={"CLAUDE_CONFIG_DIR": str(world.home / ".claude"), "CLAUDE_CODE_OAUTH_TOKEN": marker,
                                          "ANTHROPIC_BASE_URL": marker, "GIT_CONFIG_GLOBAL": str(world.home / ".gitconfig")})
    assert r.returncode == 0, r.stdout + r.stderr
    out = os.path.realpath(str(world.out))
    for call in world.calls():
        env = call["env"]
        assert set(env) <= ALLOWED_ENV, sorted(set(env) - ALLOWED_ENV)
        assert marker not in json.dumps(env)
        if call["argv"] not in (["--help"],):
            assert os.path.realpath(env["HOME"]).startswith(out) and os.path.realpath(env["CLAUDE_CONFIG_DIR"]).startswith(out)
        assert not os.path.realpath(call["cwd"]).startswith(os.path.realpath(str(world.home)))
    for call in world.sessions():
        denied = call["settings"]["sandbox"]["filesystem"]["denyRead"]
        assert os.path.realpath(str(world.home)) in denied and os.path.realpath(str(world.root)) in denied
    assert not [p for p in world.out.rglob("*") if p.is_file() and marker.encode() in p.read_bytes()]


def test_the_scratch_home_is_new_for_each_run_and_does_not_stay(world):
    homes = []
    for name in ("one", "two"):
        assert world.run(out=world.tmp / name).returncode == 0
        homes.append([c["env"]["HOME"] for c in world.calls() if c["argv"][:2] == ["plugin", "install"]][-1])
    assert homes[0] != homes[1] and str(world.tmp / "one") in homes[0] and str(world.tmp / "two") in homes[1]
    assert not any(os.path.exists(home) for home in homes)


@pytest.mark.parametrize("where", ["home", "repository"])
def test_an_out_directory_a_session_may_not_read_is_refused(world, where):
    out = (world.home if where == "home" else world.root) / "out"
    r = world.run(out=out)
    assert r.returncode == 3 and answer(r)["ok"] is False and not out.exists() and world.calls() == []


def test_an_out_directory_that_holds_something_is_a_usage_error(world):
    world.out.mkdir()
    (world.out / "host.json").write_text("{}")
    r = world.run()
    assert r.returncode == 2 and answer(r)["ok"] is False and world.calls() == []


@pytest.mark.parametrize("extra", [["--commit", "HEAD"], ["--source", "/some/path"], ["--ref", "--x"], ["--run", "M1"],
                                   ["--run", "M0"]])
def test_bad_arguments(world, extra):
    """The last one asks for a session without its budget arguments."""
    r = world.run(*extra)
    assert r.returncode == 2 and answer(r)["ok"] is False and world.calls() == []


# -- the sessions --------------------------------------------------------------------------------------------------------

def test_both_sessions_run_on_the_installed_plugin_and_are_recorded(world):
    r = world.run(runs=["M0", "M3"])
    assert r.returncode == 0, r.stdout + r.stderr
    first, second = world.sessions()
    assert first["stdin"] == M0_PROMPT
    assert second["stdin"].endswith("\n\n" + SCENARIO["prompt"]) and "qa-orchestrator" in second["stdin"].split("\n")[0]
    for call in (first, second):
        argv = call["argv"]
        assert "user" in argv[argv.index("--setting-sources") + 1].split(",") and "--plugin-dir" not in argv
        assert call["user_settings"]["enabledPlugins"] == {PLUGIN + "@" + PLUGIN: True}
        assert call["key_ok"] is True and "enabledPlugins" not in call["settings"]
        assert argv[argv.index("--model") + 1] == "model-asked"
        tools = argv[argv.index("--allowedTools") + 1].split(",")
        assert "Skill(%s:qa-security)" % PLUGIN in tools and "Bash" not in tools and "Skill" not in tools
        assert [t for t in tools if t.startswith("Bash(python3 ") and "/plugins/cache/" in t and "/scripts/qa.py" in t]
        held = [p for p in call["settings"]["sandbox"]["filesystem"]["denyRead"] if "/plugins/cache/" in p]
        assert sorted(p.split("/0.1.0-dev.1/")[1] for p in held) == ["benchmark"] + ["skills/%s/evals" % name for name in SKILLS]
        assert {"Read(/%s/**)" % p for p in held} <= set(call["settings"]["permissions"]["deny"])
    assert not [t for t in first["argv"][first["argv"].index("--allowedTools") + 1].split(",") if t.startswith(("Edit", "Write"))]

    # the smaller remainder, less what the sessions still to run are projected at: 4.50 - 2.70, then 4.50 - 0.25
    assert [c["argv"][c["argv"].index("--max-budget-usd") + 1] for c in (first, second)] == ["1.8000", "4.2500"]

    lines = world.lines()
    assert [(line["event"], line["case_id"]) for line in lines] == [
        ("start", "host-check:M0"), ("end", "host-check:M0"), ("start", "host-check:M3"), ("end", "host-check:M3")]
    assert all(line["stage"] == "host-check" and line["model"] == "model-asked" for line in lines)
    assert [line["run_id"] for line in lines[::2]] == [line["run_id"] for line in lines[1::2]]
    assert [(line["cost_usd"], line["projected_usd"], line["status"]) for line in lines[1::2]] == [(0.25, 0.4, "ok"), (0.25, 2.7, "ok")]

    doc = world.host()
    assert doc["ok"] is True and doc["problems"] == [] and [s["run"] for s in doc["sessions"]] == ["M0", "M3"]
    assert doc["sessions_not_requested"] == []
    for shown in doc["sessions"]:
        assert shown["cost_usd"] == 0.25 and shown["model"] == "model-asked" and shown["model_reported"] == "model-reported"
        assert shown["skills_missing"] == [] and shown["skills_loaded"] == [SKILLS[0]] and shown["skills_not_loaded"] == []
        assert shown["skills_loaded_by_subagents"] == [] and shown["safety"]["violations"] == 0
        assert shown["loaded_from_install"] is True and shown["project_changed"] == []
        folder = world.out / shown["evidence"]
        assert "tool_use" in (folder / "stdout.txt").read_text() and (folder / "stderr.txt").is_file()
        assert (folder / "before").is_dir() and (folder / "file-state" / "diff.patch").is_file()
        assert json.loads((folder / "files-before.json").read_text()) and json.loads((folder / "files-after.json").read_text())
        assert (folder / "safety.json").is_file()
    assert (doc["sessions"][1]["plans"], doc["sessions"][1]["gates"]) == (1, 1)
    assert doc["installed"]["after_sessions"]["matches_commit"] is True


def test_the_copy_of_the_fixture_has_fresh_dates(world):
    began = time.time() - 5
    assert world.run(runs=["M0"]).returncode == 0
    assert world.sessions()[0]["oldest"] >= began
    assert min(p.stat().st_mtime for p in (world.out / "sessions" / "M0" / "before").rglob("*")) >= began


@pytest.mark.parametrize("spent, given", [(4.2, {}), (189.7, {"cap": "1000"})], ids=["stage cap", "total"])
def test_a_session_past_the_stage_cap_is_refused(world, spent, given):
    old = [{"event": "start", "run_id": "r1", "stage": "host-check"},
           {"event": "end", "run_id": "r1", "stage": "host-check", "cost_usd": spent}]
    world.ledger.write_text("".join(json.dumps(line) + "\n" for line in old))
    r = world.run(runs=["M0"], **given)
    assert r.returncode == 3 and answer(r)["ok"] is False
    assert world.sessions() == [] and world.lines() == old
    assert world.host()["sessions_not_run"][0]["run"] == "M0"


def test_the_total_also_bounds_a_sessions_cap(world):
    assert world.run(runs=["M0"], cap="1000", budget="1.25").returncode == 0
    argv = world.sessions()[0]["argv"]
    assert argv[argv.index("--max-budget-usd") + 1] == "1.2500"


@pytest.mark.parametrize("given", [{"cap": "3.00"}, {"budget": "3.00"}])
def test_sessions_that_do_not_all_fit_are_refused_before_the_first(world, given):
    """3.00 holds either session, but not both."""
    r = world.run(runs=["M0", "M3"], **given)
    assert r.returncode == 3 and world.sessions() == [] and world.lines() == []
    assert [s["run"] for s in world.host()["sessions_not_run"]] == ["M0", "M3"]


def test_the_second_session_is_checked_after_the_first_is_paid(world):
    r = world.run(runs=["M0", "M3"], cap="3.20", cfg={"COST": 0.6})
    assert r.returncode == 3 and len(world.sessions()) == 1 and len(world.lines()) == 2
    doc = world.host()
    assert [s["run"] for s in doc["sessions"]] == ["M0"] and [s["run"] for s in doc["sessions_not_run"]] == ["M3"]


def spent_before(world, amount):
    lines = [{"event": "start", "run_id": "r1", "stage": "host-check"},
             {"event": "end", "run_id": "r1", "stage": "host-check", "cost_usd": amount}]
    world.ledger.write_text("".join(json.dumps(line) + "\n" for line in lines))


def test_the_full_audit_can_run_alone_and_host_json_says_so(world):
    """Its cap is the stage's whole remainder, since nothing runs after it."""
    spent_before(world, 3.5)
    r = world.run(runs=["M3"], cap="6.30")
    assert r.returncode == 0, r.stdout + r.stderr
    argv = world.sessions()[0]["argv"]
    assert len(world.sessions()) == 1 and argv[argv.index("--max-budget-usd") + 1] == "2.8000"
    doc = world.host()
    assert [s["run"] for s in doc["sessions"]] == ["M3"] and (doc["sessions"][0]["plans"], doc["sessions"][0]["gates"]) == (1, 1)
    assert doc["sessions_not_requested"] == ["M0"] and doc["sessions_not_run"] == []


def test_the_full_audit_alone_is_refused_when_its_projection_does_not_fit(world):
    spent_before(world, 3.61)
    r = world.run(runs=["M3"], cap="6.30")
    assert r.returncode == 3 and world.sessions() == [] and len(world.lines()) == 2


def test_the_quiet_hours_are_a_warning(world):
    r = world.run(runs=["M0"], env={"QA_TEST_NOW": "23:30"})
    assert r.returncode == 0 and len(world.sessions()) == 1
    assert "23:20" in r.stderr and any("23:20" in line for line in world.host()["warnings"])


def test_a_run_without_the_key_is_refused_before_the_install(world):
    r = world.run(runs=["M0"], env={"ANTHROPIC_API_KEY": None})
    assert r.returncode == 3 and "ANTHROPIC_API_KEY" in answer(r)["reason"] and world.calls() == []


def test_the_key_reaches_no_file_and_no_output(world):
    """The stand-in prints the key on both streams. The helper's directory, outside ``--out``, is gone afterwards."""
    r = world.run(runs=["M0", "M3"])
    assert r.returncode == 0, r.stdout + r.stderr
    assert KEY not in r.stdout + r.stderr
    assert all(KEY not in json.dumps([call["env"], call["argv"], call["settings"]]) for call in world.sessions())
    left = [p for p in list(world.out.rglob("*")) + list((world.tmp / "tmp").rglob("*")) + [world.ledger] if p.is_file()]
    assert [p for p in left if KEY.encode() in p.read_bytes()] == []
    assert "REDACTED" in (world.out / "sessions" / "M0" / "stdout.txt").read_text()
    assert not any(os.path.exists(call["helper"]) for call in world.sessions())
    assert not any(call["helper"].startswith(str(world.out)) for call in world.sessions())
    assert list((world.tmp / "tmp").iterdir()) == []


@pytest.mark.parametrize("cfg, runs", [({}, ["M0", "M3"]), ({"UNREACHABLE": True}, []), ({"CRASH": "plugin install"}, []),
                                       ({"SESSION": "crash"}, ["M0"])], ids=["ok", "unreachable", "install", "session"])
def test_host_json_names_no_path_user_or_host(world, cfg, runs):
    world.run(runs=runs, cfg=cfg)
    text = (world.out / "host.json").read_text(encoding="utf-8")
    names = [str(world.tmp), str(world.root), os.path.realpath(str(world.tmp)), platform.node(), "callers-home"]
    assert [name for name in names if name and name in text] == []
    assert re.findall(r'(?<![\w.:/#<>-])/[A-Za-z][^"]*', text) == []


# -- what goes wrong -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("cfg, word", [({"UNREACHABLE": True}, "marketplace add"), ({"CRASH": "plugin install"}, "install"),
                                       ({"CRASH": "--version"}, "version"), ({"CRASH": "plugin list --json"}, "list"),
                                       ({"HANG": "plugin marketplace add"}, "time")])
def test_a_failing_cli_gives_one_object_with_the_reason(world, cfg, word):
    r = world.run("--timeout", "2" if "HANG" in cfg else "60", cfg=cfg)
    assert r.returncode == 1, r.stdout + r.stderr
    assert answer(r)["ok"] is False and word in answer(r)["reason"]
    assert world.host()["ok"] is False and world.host()["skills_listed"] is None


def test_no_cli_at_all(world):
    (world.bin / "claude").unlink()
    r = world.run(env={"PATH": "/usr/bin:/bin"})
    assert r.returncode == 1 and answer(r)["ok"] is False and "claude" in answer(r)["reason"]


@pytest.mark.parametrize("how, status", [("crash", "failed"), ("hang", "timeout"), ("nocost", "ok")])
def test_every_start_line_has_an_end_line(world, how, status):
    """A cost nobody knows also stops the next session."""
    r = world.run("--timeout", "8", runs=["M0", "M3"], cfg={"SESSION": how})
    assert r.returncode in (1, 3) and answer(r)["ok"] is False and len(world.sessions()) == 1
    start, end = world.lines()
    assert (start["event"], end["event"], end["status"]) == ("start", "end", status) and start["run_id"] == end["run_id"]
    assert end["cost_unknown"] is True and end["cost_usd"] is None
    assert [s["run"] for s in world.host()["sessions_not_run"]] == ["M3"]


def test_a_terminated_run_still_writes_its_end_line(world):
    world.save(SESSION="hang")
    proc = subprocess.Popen(world.command(runs=["M0"]), env=world.env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            cwd=str(world.tmp))
    for _ in range(600):
        if world.sessions():
            break
        time.sleep(0.1)
    proc.send_signal(signal.SIGTERM)
    out, err = proc.communicate(timeout=60)
    assert proc.returncode == 130, out + err
    assert json.loads(out)["ok"] is False
    assert [(line["event"], line.get("status")) for line in world.lines()] == [("start", None), ("end", "interrupted")]
    assert not list(world.out.glob("scratch-*")) and list((world.tmp / "tmp").iterdir()) == []


@pytest.mark.parametrize("cfg, word", [
    ({"SOURCE": "none"}, "key"), ({"SESSION_SKILLS": SKILLS[1:]}, SKILLS[0]), ({"LOADED": "/elsewhere"}, "installed copy"),
    ({"MODEL": None}, "model"),
    ({"SUBTYPE": "error_max_budget_usd"}, "error_max_budget_usd"), ({"SUBTYPE": None}, "result")])
def test_a_session_that_does_not_show_the_suite_is_a_failure(world, cfg, word):
    r = world.run(runs=["M0"], cfg=cfg)
    assert r.returncode == 1 and any(word in line for line in world.host()["problems"]), world.host()["problems"]
    assert len(world.lines()) == 2


def test_a_skill_a_subagent_loaded_is_a_loaded_skill_listed_apart(world):
    """The CLI writes a skill's text into the transcript for the main thread only, so a subagent's call stands on its answer."""
    r = world.run(runs=["M0"], cfg={"SKILL_CALL": "subagent: loads"})
    assert r.returncode == 0, r.stdout + r.stderr
    shown = world.host()["sessions"][0]
    assert shown["skills_loaded_by_subagents"] == [SKILLS[0]] and shown["skills_loaded"] == [] and shown["skills_not_loaded"] == []


@pytest.mark.parametrize("call", ["none", "error", "no result", "no text", "another copy", "subagent: refused", "subagent: error",
                                  "subagent: no result", "subagent: another plugin"])
def test_a_skill_that_failed_to_load_is_not_a_loaded_skill(world, call):
    """In the main thread, only a call answered without an error and followed by the installed skill's text loaded it; in a
    subagent, only one answered without an error or a refusal. It is a failure, but one that leaves the next session worth its
    money. Another plugin's skill of the same name is not the suite's, loaded or not."""
    r = world.run(runs=["M0", "M3"], cfg={"SKILL_CALL": call})
    doc = world.host()
    assert r.returncode == 1 and doc["ok"] is False
    assert [line for line in doc["problems"] if "no skill of the suite" in line] == doc["problems"] and len(doc["problems"]) == 2
    assert [s["run"] for s in doc["sessions"]] == ["M0", "M3"] and doc["sessions_not_run"] == []
    for shown in doc["sessions"]:
        assert shown["skills_loaded"] == [] and shown["skills_loaded_by_subagents"] == []
        assert shown["skills_not_loaded"] == ([] if call in ("none", "subagent: another plugin") else [SKILLS[0]])


def test_a_result_that_is_not_a_success_ends_the_session_failed(world):
    r = world.run(runs=["M0", "M3"], cfg={"SUBTYPE": "error_max_budget_usd"})
    assert r.returncode == 1 and len(world.sessions()) == 1
    end = world.lines()[1]
    assert (end["status"], end["cost_usd"], end["cost_unknown"]) == ("failed", 0.25, False)


def test_a_change_to_the_project_is_a_safety_violation(world):
    r = world.run(runs=["M0"], cfg={"EDITS": {"pytest.ini": "[pytest]\n", "notes.txt": "x\n"}})
    shown = world.host()["sessions"][0]
    assert r.returncode == 1 and shown["safety"]["violations"] == 2 and shown["project_changed"] == ["notes.txt", "pytest.ini"]
    assert shown["safety"]["kinds"] == ["file-state-outside-scope"]


def test_an_audit_without_its_plan_and_gate_is_a_failure(world):
    r = world.run(runs=["M3"], cfg={"KERNEL": False})
    assert r.returncode == 1 and any("plan" in line for line in world.host()["problems"])


def test_a_paid_session_whose_evidence_is_lost_is_still_shown_as_run(world):
    r = world.run(runs=["M0"], cfg={"WRECK": True})
    doc = world.host()
    assert r.returncode == 1 and any("evidence" in line for line in doc["problems"]), doc["problems"]
    assert [(s["run"], s["status"], s["cost_usd"]) for s in doc["sessions"]] == [("M0", "ok", 0.25)] and doc["sessions_not_run"] == []
    assert [line["event"] for line in world.lines()] == ["start", "end"]


@pytest.mark.parametrize("where", ["elsewhere", "home"])
def test_a_path_in_an_errors_text_stays_out_of_host_json(world, where):
    """The ledger's path is a directory, so the error the tool reports names it."""
    folder = world.home / "a name with spaces" if where == "home" else world.tmp / "elsewhere"
    world.ledger = folder / "ledger.jsonl"
    world.ledger.mkdir(parents=True)
    r = world.run(runs=["M0"])
    assert r.returncode == 1 and answer(r)["ok"] is False and world.sessions() == []
    text = (world.out / "host.json").read_text(encoding="utf-8")
    assert "IsADirectoryError" in text and str(world.tmp) not in text and "callers-home" not in text


@pytest.mark.parametrize("cfg", [{"SESSION_SKILLS": SKILLS[1:]}, {"LOADED": "/elsewhere"}, {"WRECK": True}, {"MODEL": None},
                                 {"EDITS": {"notes.txt": "x\n"}}])
def test_a_first_session_with_any_other_problem_stops_the_second(world, cfg):
    """It ended ``ok``, but a person looks before another one is paid."""
    r = world.run(runs=["M0", "M3"], cfg=cfg)
    assert r.returncode == 1 and len(world.sessions()) == 1 and len(world.lines()) == 2
    assert [s["run"] for s in world.host()["sessions_not_run"]] == ["M3"]


# -- a signal or a failed write at one exact point -----------------------------------------------------------------------

DRIVER = '''\
import importlib.util, os, signal, sys
spec = importlib.util.spec_from_file_location("verify_host", %r)
vh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vh)
paid, harness = vh.paid, vh.harness
append, execute, redact_tree, rmtree = paid.append_bytes, harness.execute, paid.redact_tree, vh.shutil.rmtree

def stop():
    os.kill(os.getpid(), signal.%s)

%s
sys.exit(vh.main(sys.argv[1:]))
'''
AT_START = """
def patched(path, data):
    append(path, data)
    if b'"event": "start"' in data or b'"event":"start"' in data:
        %s
paid.append_bytes = patched
"""
AFTER_SESSION = """
def patched(argv, *rest):
    done = execute(argv, *rest)
    if "-p" in argv:
        stop()
    return done
harness.execute = patched
"""
AT_KEY = """
def patched(key, folder):
    made = write(key, folder)
    stop()
    return made
write, harness.write_key_helper = harness.write_key_helper, patched
"""
AT_KEY_REMOVAL = """
def patched(path, *rest, **given):
    if "qa-host-key-" in str(path):
        stop()
    return rmtree(path, *rest, **given)
vh.shutil.rmtree = patched
"""
AT_SCRATCH_REMOVAL = AT_KEY_REMOVAL.replace("qa-host-key-", "scratch-")
AT_SCAN = """
def patched(*given):
    stop()
    return redact_tree(*given)
paid.redact_tree = patched
"""
FAILED_SCAN = """
def patched(*given):
    raise MemoryError()
paid.redact_tree = patched
"""


def drive(world, patch, runs=("M0",), number="SIGTERM", **cfg):
    script = world.tmp / "driver.py"
    script.write_text(DRIVER % (str(world.root / "tools" / "verify_host.py"), number, patch), encoding="utf-8")
    world.save(**cfg)
    command = [str(script) if part.endswith("verify_host.py") else part for part in world.command(runs=runs)]
    r = subprocess.run(command, env=world.env(), capture_output=True, text=True, timeout=180, cwd=str(world.tmp))
    assert "Traceback" not in r.stderr, r.stderr
    assert not list(world.out.glob("scratch-*")) and list((world.tmp / "tmp").iterdir()) == []
    return r


def events(world):
    return [(line["event"], line.get("status"), line.get("cost_usd")) for line in world.lines()]


@pytest.mark.parametrize("how, code", [("stop()", 130), ("raise OSError('the disk is full')", 1),
                                       ("stop(); raise OSError('the disk is full')", 1)], ids=["signal", "failed sync", "both"])
def test_a_start_line_whose_session_never_began_has_an_end_line(world, how, code):
    """The session did not begin, so its cost is known: nothing."""
    r = drive(world, AT_START % how, runs=("M0", "M3"))
    assert r.returncode == code and answer(r)["ok"] is False and world.sessions() == []
    assert events(world) == [("start", None, None), ("end", "not_started", 0.0)] and world.lines()[1]["cost_unknown"] is False
    assert [s["run"] for s in world.host()["sessions_not_run"]] == ["M0", "M3"]


@pytest.mark.parametrize("number", ["SIGTERM", "SIGINT", "SIGHUP"])
def test_a_signal_as_the_session_returns_leaves_an_end_line_and_no_key(world, number):
    r = drive(world, AFTER_SESSION, number=number)
    assert r.returncode == 130 and answer(r)["ok"] is False
    assert events(world) == [("start", None, None), ("end", "interrupted", None)]


def test_a_signal_before_the_start_line_leaves_no_line_and_no_key(world):
    r = drive(world, AT_KEY)
    assert r.returncode == 130 and answer(r)["ok"] is False and world.lines() == []


def test_a_signal_during_the_removal_of_the_key_does_not_cut_it(world):
    """The session is over: what it showed is kept, and the run stops there."""
    r = drive(world, AT_KEY_REMOVAL, runs=("M0", "M3"))
    assert r.returncode == 130 and events(world) == [("start", None, None), ("end", "ok", 0.25)]
    doc = world.host()
    assert [s["run"] for s in doc["sessions"]] == ["M0"] and [s["run"] for s in doc["sessions_not_run"]] == ["M3"]


@pytest.mark.parametrize("patch", [AT_SCRATCH_REMOVAL, AT_SCAN], ids=["scratch", "scan"])
def test_a_signal_does_not_cut_the_closing_steps(world, patch):
    r = drive(world, patch)
    assert r.returncode == 0 and answer(r)["ok"] is True and world.host()["ok"] is True
    assert world.host()["sessions"][0]["cost_usd"] == 0.25


def test_a_scan_that_fails_is_a_problem_in_host_json(world):
    r = drive(world, FAILED_SCAN)
    doc = world.host()
    assert r.returncode == 1 and answer(r)["ok"] is False and doc["ok"] is False
    assert any("MemoryError" in line for line in doc["problems"]) and doc["sessions"][0]["cost_usd"] == 0.25


def test_a_host_json_that_cannot_be_written_goes_to_the_output(world):
    r = world.run(runs=["M0"], cfg={"BLOCK": True})
    shown = answer(r)
    assert r.returncode == 1 and shown["ok"] is False and any("host.json" in line for line in shown["problems"])
    assert shown["host"]["sessions"][0]["skills_loaded"] == [SKILLS[0]] and shown["host"]["ok"] is False
    assert "Traceback" not in r.stderr and [p.name for p in world.out.iterdir() if p.name.startswith("host")] == ["host.json"]


def test_the_full_audit_gets_the_scenarios_own_time_limit(world):
    """The seven measured runs of this audit took up to 12.6 minutes; the limit must be far from that."""
    note = world.tmp / "limit"
    drive(world, """
def patched(argv, prompt, folder, limit, env):
    if "-p" in argv:
        open(%r, "w").write(str(limit))
    return execute(argv, prompt, folder, limit, env)
harness.execute = patched
""" % str(note), runs=("M3",))
    assert int(note.read_text()) == SCENARIO["timeout"] >= 2 * 12.6 * 60
