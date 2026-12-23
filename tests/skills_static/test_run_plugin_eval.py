"""Tests for tools/run_plugin_eval.py, driven by a fake ``claude`` executable (no real agent, no network, no key).

Each test builds a throwaway repository holding a copy of the wrapper and of the harness it imports, plus two skills with
``claude plugin eval`` cases, so the wrapper's ``git archive`` export is of that repository and never of this one.

The test images are hosts whose process environments are readable as files, where the wrapper refuses every run. So the
tests start the wrapper through ``DRIVER``, a script of their own that imports it and calls its internal entry point
with a host check that answers False: a Python-level parameter, which no argument, environment variable or file of a
caller reaches. ``test_plugin_eval_refuses_where_process_environments_are_files`` runs the file itself, with the real
check."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import textwrap
import time

import pytest

from helpers import REPO, pinned

WRAPPER = REPO / "tools" / "run_plugin_eval.py"
HARNESS = REPO / "tools" / "run_skill_eval.py"
SECRET = "sk-test-0123456789-plugin-eval-not-a-real-key"
MARKER = "[REDACTED:ANTHROPIC_API_KEY]"
# Names the platform adds to a child's environment on its own: Python sets LC_CTYPE, macOS sets __CF_USER_TEXT_ENCODING.
OS_ADDED = {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"}
CLEAN = {"PATH", "HOME", "CLAUDE_CONFIG_DIR", "DISABLE_TELEMETRY", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"}
FORBIDDEN_FLAGS = ("--allow-tools", "--scaffold", "--publish-report", "--keep-temp", "--allow-real-servers")

# The fake CLI. Its environment is the wrapper's clean one, so it reads its behaviour (MODE, COST, PASS, EXIT, HELP_OMIT,
# RUN_ERROR, SKIPPED, SHAPE, FIFO, LINK, LEDGER_GONE, DROP, EXTRA, EARLY_LEAK, HANG_SECONDS, ENCODED_LEAK, DEEP, HUGE,
# OBSERVED) from claude.cfg beside it and appends one JSON line per call to LOG. For
# ``plugin eval`` it records what it was given (the export's files, its manifest, the staged prompts) and writes a result
# shaped like the real CLI's: ``runsPerCase`` comes from the case's ``runs:`` frontmatter, ``--runs`` limits the runs
# made, and ``casesPassed`` counts every case, as the real CLI does under ``--threshold 0``.
FAKE = textwrap.dedent('''\
    #!/usr/bin/env python3
    import base64, fnmatch, json, os, re, sys, time
    argv = sys.argv[1:]
    cfg = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude.cfg")))
    mode = cfg.get("MODE", "ok")

    def log(entry):
        with open(cfg["LOG"], "a") as fh:
            fh.write(json.dumps(entry) + "\\n")

    def opt(name):
        return argv[argv.index(name) + 1] if name in argv else None

    if argv[:2] == ["plugin", "eval"] and "--help" in argv:
        log({"argv": argv, "env": dict(os.environ)})
        omit = cfg.get("HELP_OMIT", [])
        for flag in ("--ablation <mode>", "--case <glob>", "--eval-dir <dir>", "--json [path]", "--judge-model <model>",
                     "--max-cost-usd <usd>", "--model <model>", "--no-publish", "--output-dir <dir>", "--runs <n>",
                     "--threshold <0..1>", "--trust-plugin"):
            if flag.split()[0] not in omit:
                print("  " + flag)
        sys.exit(0)
    if argv[:2] != ["plugin", "eval"]:
        log({"argv": argv, "env": dict(os.environ)})
        sys.exit(64)
    root = argv[2]
    eval_dir = os.path.join(root, opt("--eval-dir"))
    files = sorted(os.path.relpath(os.path.join(d, f), root) for d, _, names in os.walk(root) for f in names)
    manifest = os.path.join(root, ".claude-plugin", "plugin.json")
    prompts = {}
    for name in sorted(os.listdir(eval_dir)):
        chosen = fnmatch.fnmatchcase(name, opt("--case") or "*") or name == cfg.get("EXTRA")   # EXTRA: one more case
        if os.path.isfile(os.path.join(eval_dir, name, "prompt.md")) and chosen:
            prompts[name] = open(os.path.join(eval_dir, name, "prompt.md")).read()
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if cfg.get("EARLY_LEAK"):                           # the key in a file under the output dir before the run hangs
        os.makedirs(opt("--output-dir"), exist_ok=True)
        with open(os.path.join(opt("--output-dir"), "early.txt"), "w") as fh:
            fh.write("early " + key + "\\n")
    log({"argv": argv, "env": dict(os.environ), "cwd": os.getcwd(), "files": files, "prompts": prompts,
         "manifest": open(manifest).read() if os.path.exists(manifest) else None,
         "with": {f: open(os.path.join(root, f)).read() for f in files if f.startswith("plugin-evals/_with/")}})
    if mode == "hang":
        time.sleep(float(cfg.get("HANG_SECONDS", 60)))
    runs = int(opt("--runs") or 3)
    cases = []
    for name, prompt in prompts.items():
        if name == cfg.get("DROP"):                         # a case the run was asked for that the result leaves out
            continue
        found = re.search(r"(?m)^runs: (\\d+)$", prompt)
        per_case = 3 if mode == "runs3" or not found else int(found.group(1))
        passed = cfg.get("PASS", {}).get(name, True)
        graders = [{"name": "01-loads-qa-demo", "passed": passed, "weight": 1, "withOnly": False, "scored": True,
                    "explanation": "Skill called %dx (expected 1..∞)" % (1 if passed else 0)}]
        graders += [{"name": g, "passed": p, "weight": 1, "withOnly": False, "scored": True, "explanation": "observed"}
                    for g, p in sorted(cfg.get("OBSERVED", {}).items())]   # OBSERVED: observation graders and results
        with_arm = [{"score": 1 if passed else 0, "passed": passed, "turns": 2, "costUsd": 0.01, "judgeCostUsd": 0,
                     "durationSeconds": 3, "skippedPaidGraders": bool(cfg.get("SKIPPED", False)), "graders": graders,
                     "error": cfg.get("RUN_ERROR")} for _ in range(min(runs, per_case))]
        cases.append({"name": name, "dir": os.path.join(opt("--eval-dir"), name), "runsPerCase": per_case,
                      "arms": {"with": with_arm}, "aggregates": {"score": 1 if passed else 0}})
    doc = {"schemaVersion": 1, "claudeVersion": "9.9.9", "durationSeconds": 12, "costUsd": float(cfg.get("COST", "0.42")),
           "partial": False, "suite": {"root": root, "plugins": [{"name": "qa-engineering-suite", "path": root}]},
           "cases": cases, "aggregates": {"casesTotal": len(cases), "casesPassed": len(cases)}}
    if mode == "nocost":
        del doc["costUsd"]
    if mode == "badcost":
        doc["costUsd"] = "0.42"
    # SHAPE gives one value of the result a JSON type the real CLI does not write there.
    shape = cfg.get("SHAPE")
    if shape == "cases":
        doc["cases"] = 7
    elif shape == "arms":
        doc["cases"][0]["arms"] = ["not an object"]
    elif shape == "with":
        doc["cases"][0]["arms"]["with"] = 7
    elif shape == "graders":
        doc["cases"][0]["arms"]["with"][0]["graders"] = 7
    report = "<html>report</html>"
    if mode == "leak":
        raw = key.encode()
        doc["note"] = "the key is " + key
        doc["partialReason"] = "stopped near " + key        # CLI text the wrapper copies to its ledger end line
        doc["claudeVersion"] = "9.9.9 " + key
        report = "<html>%s %s %s</html>" % (base64.b64encode(b"x" + raw).decode(), raw.hex(), raw.hex().upper())
        print("stdout has " + key)
        print("stderr has " + base64.urlsafe_b64encode(b"yz" + raw + b"!").decode(), file=sys.stderr)
    if cfg.get("ENCODED_LEAK"):         # CLI text holding a non-ASCII character next to key-form characters
        hexed = key.encode().hex()
        doc["partialReason"] = doc["claudeVersion"] = chr(int(hexed[:4], 16)) + hexed[4:]
    body = json.dumps(doc)
    if cfg.get("DEEP"):                 # a value nested DEEP levels deep where the wrapper copies the result's values
        doc["partialReason"] = "@DEEP@"
        doc["cases"][0]["arms"]["with"][0]["graders"][0]["explanation"] = "@DEEP@"
        body = json.dumps(doc).replace('"@DEEP@"', "[" * cfg["DEEP"] + "]" * cfg["DEEP"])
    if cfg.get("HUGE"):                 # amounts too large for a float, an integer and a float
        doc["costUsd"], doc["durationSeconds"] = "@HUGE-INT@", "@HUGE-FLOAT@"
        body = json.dumps(doc).replace('"@HUGE-INT@"', "1" + "0" * 400).replace('"@HUGE-FLOAT@"', "1e306")
    os.makedirs(opt("--output-dir"), exist_ok=True)
    if mode != "noresult":
        for path in (opt("--json"), os.path.join(opt("--output-dir"), "aggregate-result.json")):
            with open(path, "w") as fh:
                fh.write(body)
        with open(os.path.join(opt("--output-dir"), "report.html"), "w") as fh:
            fh.write(report)
        if mode == "leak":
            os.makedirs(os.path.join(opt("--output-dir"), "nested"), exist_ok=True)
            with open(os.path.join(opt("--output-dir"), "nested", "trace.jsonl"), "w") as fh:
                fh.write(json.dumps({"key": key}) + "\\n")
        print("Wrote " + opt("--json"))
    if cfg.get("FIFO"):                                     # a file under the output dir that is not a regular file
        os.mkfifo(os.path.join(opt("--output-dir"), "pipe"))
    if cfg.get("LINK"):                                     # a symbolic link under the output dir
        os.symlink("nowhere", os.path.join(opt("--output-dir"), "latest"))
    if cfg.get("LEDGER_GONE"):                              # the ledger's end-line append will fail after this run
        os.rename(cfg["LEDGER_GONE"], cfg["LEDGER_GONE"] + ".moved")
        os.mkdir(cfg["LEDGER_GONE"])
    sys.exit(int(cfg.get("EXIT", 0)))
''')

# The tests' own launcher: the wrapper's internal entry point with a host check that answers False (see the docstring).
DRIVER = textwrap.dedent('''\
    import importlib.util
    import os, sys, time

    _real_localtime = time.localtime                           # the clock is pinned: midday unless a test sets QA_TEST_NOW=H:M
    _h, _m = (int(x) for x in os.environ.get("QA_TEST_NOW", "12:00").split(":"))
    time.localtime = lambda *a: _real_localtime(*a) if a else time.struct_time((2026, 1, 1, _h, _m, 0, 3, 1, 0))
    spec = importlib.util.spec_from_file_location("run_plugin_eval_under_test", sys.argv[1])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.exit(module._main(sys.argv[2:], lambda: False))
''')


def _case_files(skill, name, prompt, tools="[Skill, Read, Glob, Grep]"):
    return {
        "%s/prompt.md" % name: "---\ntags: [trigger, en]\nruns: 3\nmax_turns: 3\ntimeout_seconds: 180\nallowed_tools: %s\n---\n%s\n"
                               % (tools, prompt),
        "%s/case.yaml" % name: 'schema_version: "1.1"\nname: %s\ndescription: "d"\nexpected_outcome: "o"\n' % name,
        "%s/graders/01-loads-%s.md" % (name, skill): "---\ntype: tool_used\ntool: Skill\nmin: 1\narm: both\n---\n",
    }


def _git(repo, *args):
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(repo.parent / "git-home"), "GIT_AUTHOR_NAME": "a",
           "GIT_AUTHOR_EMAIL": "a@a", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@a"}
    done = subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=false"] + list(args), env=env, capture_output=True,
                          text=True, check=True)
    return done.stdout.strip()


def write(repo, files):
    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def commit(s, files, message="change"):
    write(s.repo, files)
    _git(s.repo, "add", "-A")
    _git(s.repo, "commit", "-qm", message)
    return _git(s.repo, "rev-parse", "HEAD")


@pytest.fixture
def suite(tmp_path):
    """A throwaway repository with the wrapper, the harness, two skills with plugin eval cases and a fake CLI on PATH."""
    if shutil.which("git") is None:
        pytest.skip("tool missing: git")
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    shutil.copy(str(WRAPPER), str(repo / "tools" / "run_plugin_eval.py"))
    shutil.copy(str(HARNESS), str(repo / "tools" / "run_skill_eval.py"))
    files = {".claude-plugin/marketplace.json": '{"name": "qa-engineering-suite", "plugins": []}\n',
             ".gitignore": ".superpowers/\n",
             "skills/qa-demo/SKILL.md": "---\nname: qa-demo\ndescription: Demo.\n---\n\n# Demo\n",
             "skills/qa-demo/evals/harness-case.json": '{"id": "demo-1"}\n',
             "skills/qa-demo/evals/plugin/prompts.json": '{"skill": "qa-demo"}\n',
             "skills/qa-demo/evals/plugin/results/old/aggregate-result.json": "{}\n",
             "skills/qa-other/SKILL.md": "---\nname: qa-other\ndescription: Other.\n---\n",
             "skills/qa-other/evals/grade.py": "print('grader')\n"}
    for name, prompt in (("trigger-en-01", "Committed prompt one."), ("trigger-en-02", "Committed prompt two."),
                         ("near-en-01", "A near miss.")):
        files.update({"skills/qa-demo/evals/plugin/" + k: v for k, v in _case_files("qa-demo", name, prompt).items()})
    files.update({"skills/qa-other/evals/plugin/" + k: v for k, v in _case_files("qa-other", "trigger-en-01", "Other.").items()})
    write(repo, files)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "claude"
    exe.write_text(FAKE.replace("#!/usr/bin/env python3", "#!" + sys.executable, 1))
    exe.chmod(0o755)
    for name in ("home", "tmp"):
        (tmp_path / name).mkdir()
    (tmp_path / "driver.py").write_text(DRIVER)

    class Suite:
        pass

    s = Suite()
    s.root, s.repo, s.bin, s.log = tmp_path, repo, bin_dir, tmp_path / "fake.log"
    s.wrapper, s.driver = repo / "tools" / "run_plugin_eval.py", tmp_path / "driver.py"
    s.ledger = tmp_path / "ledger" / "m5a-costs.jsonl"
    s.home, s.tmp = tmp_path / "home", tmp_path / "tmp"
    s.base = _git(repo, "rev-parse", "HEAD")
    s.count = 0
    return s


def set_fake(s, **cfg):
    cfg.setdefault("LOG", str(s.log))
    (s.bin / "claude.cfg").write_text(json.dumps(cfg))


def start(s, *extra, budget="5", runs="1", case="trigger-*", out=None, env=None, skill="qa-demo", stage="test-stage",
          stage_cap="10", real_host=False, hangup=None, **cfg):
    """Starts the wrapper with a minimal caller environment; ``env`` adds (or, with None, removes) variables. It runs
    through ``DRIVER`` (host check False); ``real_host`` runs the file itself, as a caller does but for the fixed clock.
    A ``stage`` or ``stage_cap`` of None leaves that flag out; ``hangup`` sets the child's SIGHUP disposition before it starts."""
    set_fake(s, **cfg)
    s.count += 1
    s.out = out or s.repo / ".superpowers" / "runs" / str(s.count)
    flags = ["--skill", skill, "--runs", runs, "--model", "test-model", "--budget-usd", budget,
             "--ledger", str(s.ledger), "--out", str(s.out)]
    flags += ["--stage", stage] if stage is not None else []
    flags += ["--stage-cap-usd", stage_cap] if stage_cap is not None else []
    flags += (["--case", case] if case else []) + list(extra)
    entry = pinned(s.wrapper) if real_host else [sys.executable, "-I", str(s.driver), str(s.wrapper)]
    environ = {"PATH": str(s.bin) + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(s.home),
               "TMPDIR": str(s.tmp), "ANTHROPIC_API_KEY": SECRET}
    for k, v in (env or {}).items():
        if v is None:
            environ.pop(k, None)
        else:
            environ[k] = v
    preexec = (lambda: signal.signal(signal.SIGHUP, hangup)) if hangup is not None else None
    return subprocess.Popen(entry + flags, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, env=environ, preexec_fn=preexec)


def run(s, *extra, **kw):
    proc = start(s, *extra, **kw)
    out, err = proc.communicate(timeout=120)
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)


def calls(s):
    return [json.loads(line) for line in s.log.read_text().splitlines()] if s.log.exists() else []


def eval_calls(s):
    return [c for c in calls(s) if c["argv"][:2] == ["plugin", "eval"] and "--help" not in c["argv"]]


def ledger(s):
    return [json.loads(line) for line in s.ledger.read_text().splitlines()] if s.ledger.exists() else []


def key_forms():
    spec = importlib.util.spec_from_file_location("run_skill_eval_for_plugin_tests", str(HARNESS))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.key_forms(SECRET)


def assert_no_key_saved(s, r):
    """No form of the key in any regular file under the run's output dir, in the wrapper's output or in the ledger."""
    saved = [p for p in s.out.rglob("*") if p.is_file() and not p.is_symlink()]
    assert "result.json" in {p.name for p in saved}
    blobs = [p.read_bytes() for p in saved] + [r.stdout.encode(), r.stderr.encode()]
    blobs += [p.read_bytes() for p in s.ledger.parent.rglob("*") if p.is_file()]
    for form in key_forms():
        assert not [b for b in blobs if form in b], form


def load_wrapper(name="run_plugin_eval_in_process"):
    spec = importlib.util.spec_from_file_location(name, str(WRAPPER))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def max_cost(call):
    return call["argv"][call["argv"].index("--max-cost-usd") + 1]


def wait_for_eval(s, proc):
    deadline = time.time() + 60
    while not eval_calls(s) and time.time() < deadline and proc.poll() is None:
        time.sleep(0.1)
    assert eval_calls(s), "the fake CLI never started"


def test_plugin_eval_refuses_tool_grants_and_redacts_the_key(suite):
    # A forbidden grant in any case of the skill refuses the run, even in a case the glob does not select: the CLI's own
    # glob matching is not the wrapper's to predict.
    grants = {"prompt.md": ["Bash", "Bash(ls:*)", "Write", "Edit", "NotebookEdit", "WebFetch", "WebSearch", "mcp__db__query"]}
    case = "skills/qa-demo/evals/plugin/trigger-en-02/"
    for tool in grants["prompt.md"]:
        rev = commit(suite, {case + "prompt.md": _case_files("qa-demo", "x", "p", "[Skill, Read, %s]" % tool)["x/prompt.md"]})
        r = run(suite, "--commit", rev, case="trigger-en-01")
        assert r.returncode == 3, (tool, r.stdout, r.stderr)
        assert tool.split("(")[0] in r.stderr and "trigger-en-02" in r.stderr
    rev = commit(suite, {case + "prompt.md": _case_files("qa-demo", "x", "p")["x/prompt.md"],      # clean again
                         case + "case.yaml": 'schema_version: "1.1"\nname: trigger-en-02\nexecution:\n  allowed_tools:\n'
                                             '    - Read\n    - Edit\n'})
    r = run(suite, "--commit", rev)
    assert r.returncode == 3 and "Edit" in r.stderr
    assert eval_calls(suite) == [] and not suite.ledger.exists()

    r = run(suite, "--commit", suite.base, MODE="leak")
    assert r.returncode == 0, r.stdout + r.stderr
    saved = [p for p in suite.out.rglob("*") if p.is_file()]
    assert {"result.json", "report.html", "trace.jsonl"} <= {p.name for p in saved}
    blobs = [p.read_bytes() for p in saved] + [r.stdout.encode(), r.stderr.encode(), suite.ledger.read_bytes()]
    for form in key_forms():
        assert not [b for b in blobs if form in b], form
    assert b"[REDACTED:ANTHROPIC_API_KEY]" in (suite.out / "result.json").read_bytes()
    assert b"[REDACTED:ANTHROPIC_API_KEY]" in (suite.out / "results" / "report.html").read_bytes()


@pytest.mark.parametrize("mode", ["nocost", "badcost", "noresult", "interrupted"])
def test_plugin_eval_unknown_cost_blocks_the_ledger(suite, mode):
    if mode == "interrupted":
        proc = start(suite, MODE="hang")
        deadline = time.time() + 60
        while not eval_calls(suite) and time.time() < deadline:
            time.sleep(0.1)
        assert eval_calls(suite), "the fake CLI never started"
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=60)
        returncode = proc.returncode
    else:
        returncode = run(suite, MODE=mode).returncode
    assert returncode == 1
    start_line, end = ledger(suite)
    assert start_line["event"] == "start" and end["event"] == "end" and end["run_id"] == start_line["run_id"]
    assert end["cost_usd"] is None and end["cost_unknown"] is True and end["status"] != "ok"
    if mode == "interrupted":
        assert end["status"] == "interrupted"
    r = run(suite)
    assert r.returncode == 3 and "unknown cost" in r.stderr
    assert len(eval_calls(suite)) == 1 and len(ledger(suite)) == 2


def test_plugin_eval_a_run_with_no_end_line_blocks_the_ledger(suite):
    suite.ledger.parent.mkdir()
    suite.ledger.write_text(json.dumps({"event": "start", "run_id": "inflight", "timestamp": "t"}) + "\n")
    r = run(suite)
    assert r.returncode == 3 and "inflight" in r.stderr and eval_calls(suite) == []


def test_plugin_eval_uses_an_export_not_the_working_tree(suite):
    head = commit(suite, {"skills/qa-demo/evals/plugin/trigger-en-01/prompt.md":
                          _case_files("qa-demo", "x", "Second commit prompt.")["x/prompt.md"]})
    write(suite.repo, {"skills/qa-demo/evals/plugin/trigger-en-01/prompt.md":
                       _case_files("qa-demo", "x", "Uncommitted prompt.")["x/prompt.md"],
                       "skills/qa-demo/untracked.md": "not committed\n"})
    assert run(suite).returncode == 0
    assert run(suite, "--commit", suite.base).returncode == 0
    now, before = eval_calls(suite)
    for call in (now, before):
        root = call["argv"][2]
        assert os.path.basename(root) == "qa-engineering-suite"
        assert not os.path.realpath(root).startswith(os.path.realpath(str(suite.repo)))
        assert not os.path.exists(root)                                   # the export is deleted afterwards
        files = call["files"]
        assert "skills/qa-demo/SKILL.md" in files and "skills/qa-demo/untracked.md" not in files
        assert not [f for f in files if f.startswith("skills/") and "evals" in f.split("/")]
        assert json.loads(call["manifest"]) == {"name": "qa-engineering-suite"}
        eval_dir = call["argv"][call["argv"].index("--eval-dir") + 1]
        assert eval_dir == "plugin-evals/qa-demo" and not eval_dir.startswith("skills/") and not os.path.isabs(eval_dir)
        staged = sorted(f for f in files if f.startswith(eval_dir + "/"))
        assert staged and not [f for f in staged if f.endswith("prompts.json") or "/results/" in f]
        assert not [f for f in files if f.startswith("plugin-evals/") and not f.startswith(eval_dir + "/")]
        assert sorted(call["prompts"]) == ["trigger-en-01", "trigger-en-02"]
    assert "Second commit prompt." in now["prompts"]["trigger-en-01"]
    assert "Committed prompt one." in before["prompts"]["trigger-en-01"]
    assert ledger(suite)[1]["commit"] == head and ledger(suite)[3]["commit"] == suite.base
    work = suite.repo / "skills/qa-demo/evals/plugin/trigger-en-01/prompt.md"
    assert "Uncommitted prompt." in work.read_text() and "runs: 3" in work.read_text()   # the working tree is untouched
    assert not (suite.repo / ".claude-plugin" / "plugin.json").exists()


def test_plugin_eval_never_uses_the_callers_config(suite):
    real_home, real_config = suite.root / "realhome", suite.root / "realhome" / ".claude"
    real_config.mkdir(parents=True)
    (real_config / "settings.json").write_text("{}")
    (real_home / ".claude.json").write_text("{}")
    snapshot = sorted((str(p), p.stat().st_mtime_ns) for p in real_home.rglob("*"))
    r = run(suite, env={"HOME": str(real_home), "CLAUDE_CONFIG_DIR": str(real_config), "SOME_OTHER_SECRET": "x",
                        "GIT_DIR": "/nowhere", "ANTHROPIC_BASE_URL": "http://127.0.0.1:9"})
    assert r.returncode == 0, r.stdout + r.stderr
    probes = [c for c in calls(suite) if "--help" in c["argv"]]
    assert probes and eval_calls(suite)
    for call in probes + eval_calls(suite):
        env = call["env"]
        want = CLEAN | ({"ANTHROPIC_API_KEY"} if call in eval_calls(suite) else set())
        assert set(env) - OS_ADDED == want, sorted(env)
        assert env["DISABLE_TELEMETRY"] == "1" and env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"
        for name in ("HOME", "CLAUDE_CONFIG_DIR"):
            assert not os.path.realpath(env[name]).startswith(os.path.realpath(str(real_home)))
            assert not os.path.exists(env[name])                          # temporary, and gone afterwards
    assert eval_calls(suite)[0]["env"]["ANTHROPIC_API_KEY"] == SECRET
    assert sorted((str(p), p.stat().st_mtime_ns) for p in real_home.rglob("*")) == snapshot


def test_plugin_eval_passes_no_publish_and_the_remaining_budget(suite):
    suite.ledger.parent.mkdir()
    suite.ledger.write_text(json.dumps({"event": "start", "run_id": "old", "timestamp": "t"}) + "\n"
                            + json.dumps({"event": "end", "run_id": "old", "cost_usd": 1.25, "cost_unknown": False}) + "\n")
    r = run(suite, budget="5", runs="2")
    assert r.returncode == 0, r.stdout + r.stderr
    argv = eval_calls(suite)[0]["argv"]
    out = str(suite.out.resolve())
    assert argv == ["plugin", "eval", argv[2], "--eval-dir", "plugin-evals/qa-demo", "--ablation", "none", "--runs", "2",
                    "--model", "test-model", "--judge-model", "claude-haiku-5-5", "--threshold", "0", "--no-publish",
                    "--trust-plugin", "--json", os.path.join(out, "result.json"), "--output-dir", os.path.join(out, "results"),
                    "--max-cost-usd", "3.7500", "--case", "trigger-*"]
    assert not [a for a in argv if a.startswith(FORBIDDEN_FLAGS)]
    start_line, end = ledger(suite)[2:]
    assert start_line == {"event": "start", "run_id": end["run_id"], "timestamp": start_line["timestamp"],
                          "case_id": "plugin-eval:qa-demo", "config": "plugin-eval", "model": "test-model",
                              "stage": "test-stage", "held_out": None}
    assert end["engine"] == "claude plugin eval" and end["skill"] == "qa-demo" and end["case_id"] == "plugin-eval:qa-demo"
    assert end["cases"] == ["trigger-en-01", "trigger-en-02"] and end["runs"] == 2 and end["exit_code"] == 0
    assert end["partial"] is False and end["cost_usd"] == 0.42 and end["cost_unknown"] is False
    assert end["duration_ms"] == 12000 and end["status"] == "ok" and end["stage"] == "test-stage"

    assert run(suite, "--judge-model", "judge-x").returncode == 0
    argv = eval_calls(suite)[1]["argv"]
    assert argv[argv.index("--judge-model") + 1] == "judge-x" and argv[argv.index("--max-cost-usd") + 1] == "3.3300"

    r = run(suite, budget="1.67")
    assert r.returncode == 3 and "budget reached" in r.stderr and len(eval_calls(suite)) == 2
    for flag in ("--no-publish", "--max-cost-usd"):
        r = run(suite, HELP_OMIT=[flag])
        assert r.returncode == 3 and flag in r.stderr and len(eval_calls(suite)) == 2


def test_plugin_eval_refuses_a_result_whose_runs_per_case_differ(suite):
    assert run(suite, runs="1").returncode == 0
    for prompt in eval_calls(suite)[0]["prompts"].values():           # the scratch copy carries the run count asked for
        assert "\nruns: 1\n" in prompt and "runs: 3" not in prompt
    r = run(suite, runs="1", MODE="runs3")
    assert r.returncode == 1
    end = ledger(suite)[-1]
    assert end["status"] == "runs_mismatch" and end["cost_usd"] == 0.42 and end["cost_unknown"] is False
    assert end["runs"] == 1 and "runs_mismatch" in r.stdout


def test_plugin_eval_takes_verdicts_from_each_runs_graders(suite):
    r = run(suite, PASS={"trigger-en-01": False})
    assert r.returncode == 0, r.stdout + r.stderr
    result = json.loads((suite.out / "result.json").read_text())
    assert result["aggregates"]["casesPassed"] == 2                     # what the CLI says under --threshold 0
    shown = {c["name"]: c for c in json.loads(r.stdout)["cases"]}
    assert (shown["trigger-en-01"]["passes"], shown["trigger-en-01"]["fails"]) == (0, 1)
    assert (shown["trigger-en-02"]["passes"], shown["trigger-en-02"]["fails"]) == (1, 0)
    summary = {c["name"]: c for c in json.loads((suite.out / "summary.json").read_text())["cases"]}
    assert summary["trigger-en-01"]["runs"][0]["passed"] is False
    assert summary["trigger-en-01"]["runs"][0]["graders"][0]["explanation"].startswith("Skill called 0x")


def test_plugin_eval_a_turn_limit_stop_is_not_a_failed_run(suite):
    # A trigger case allows a few turns: the run that loads the skill and then stops at the case's own limit is graded as
    # usual. Any other run error fails the invocation.
    r = run(suite, RUN_ERROR="exit 1: Reached maximum number of turns (3)")
    assert r.returncode == 0, r.stdout + r.stderr
    end = ledger(suite)[-1]
    assert end["status"] == "ok" and end["max_turns_stops"] == 2 and end["run_errors"] == 0
    r = run(suite, RUN_ERROR="exit 1: API Error: 529 overloaded")
    end = ledger(suite)[-1]
    assert r.returncode == 1 and end["status"] == "failed" and end["run_errors"] == 2 and end["max_turns_stops"] == 0


@pytest.mark.parametrize("shape", ["cases", "arms", "with", "graders"])
def test_plugin_eval_scans_its_output_after_a_result_of_an_unexpected_shape(suite, shape):
    # Input class: a result that is valid JSON with one value of an unexpected JSON type, from a CLI that also writes the
    # key into its files and output. The run is recorded as failed with its known cost, and the scan still runs.
    r = run(suite, MODE="leak", SHAPE=shape)
    assert r.returncode == 1, r.stdout + r.stderr
    start_line, end = ledger(suite)
    assert end["event"] == "end" and end["run_id"] == start_line["run_id"] and end["status"] == "failed"
    assert end["shape_problems"] and end["cost_usd"] == 0.42 and end["cost_unknown"] is False
    assert_no_key_saved(suite, r)


def test_plugin_eval_scans_its_output_when_the_ledger_line_cannot_be_written(suite):
    # Input class: an error on the ledger's end-line append after a run whose CLI wrote the key into its files.
    r = run(suite, MODE="leak", LEDGER_GONE=str(suite.ledger))
    assert r.returncode == 1 and "LEDGER WRITE FAILED" in r.stderr
    moved = suite.ledger.with_name(suite.ledger.name + ".moved")
    assert [json.loads(line)["event"] for line in moved.read_text().splitlines()] == ["start"]
    assert_no_key_saved(suite, r)


def test_plugin_eval_names_what_its_scan_could_not_read(suite):
    # Input class: a path under the output dir that is not a regular file. The scan names it and the run exits 1.
    r = run(suite, MODE="leak", FIFO=True)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "results/pipe" in r.stderr and "results/pipe" in " ".join(json.loads(r.stdout)["unscanned"])
    assert ledger(suite)[-1]["status"] == "ok"
    assert_no_key_saved(suite, r)


def test_plugin_eval_scan_goes_on_past_what_it_cannot_read(tmp_path, monkeypatch):
    # Input classes: a directory that cannot be listed and a file that cannot be read. Each is named, and every other
    # file is still redacted, whatever the walk's order.
    spec = importlib.util.spec_from_file_location("run_plugin_eval_for_scan_test", str(WRAPPER))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = tmp_path / "out"
    for rel in ("a.txt", "locked/inner.txt", "bad.txt", "z/last.txt"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("before " + SECRET + " after\n")
    real_scandir, real_read = os.scandir, pathlib.Path.read_bytes

    def scandir(path="."):
        if os.path.basename(os.fspath(path)) == "locked":
            raise PermissionError(13, "Permission denied", os.fspath(path))
        return real_scandir(path)

    def read_bytes(self):
        if self.name == "bad.txt":
            raise PermissionError(13, "Permission denied", str(self))
        return real_read(self)

    monkeypatch.setattr(os, "scandir", scandir)
    monkeypatch.setattr(pathlib.Path, "read_bytes", read_bytes)
    scan = module.redact_tree(root, SECRET)
    monkeypatch.undo()
    unscanned = " ".join(scan["unscanned"])
    assert "locked" in unscanned and "bad.txt" in unscanned
    assert sorted(scan["redacted"]) == ["a.txt", "z/last.txt"]
    for rel in ("a.txt", "z/last.txt"):
        assert SECRET not in (root / rel).read_text()


def test_plugin_eval_a_run_whose_paid_graders_were_skipped_is_not_a_pass(suite):
    r = run(suite, SKIPPED=True)
    assert r.returncode == 0, r.stdout + r.stderr
    summary = {c["name"]: c for c in json.loads((suite.out / "summary.json").read_text())["cases"]}
    for name in ("trigger-en-01", "trigger-en-02"):
        case = summary[name]
        assert (case["passes"], case["fails"], case["skipped"]) == (0, 0, 1)
        assert case["runs"][0]["verdict"] == "skipped" and case["runs"][0]["passed"] is False
    shown = {c["name"]: c for c in json.loads(r.stdout)["cases"]}
    assert (shown["trigger-en-01"]["passes"], shown["trigger-en-01"]["skipped"]) == (0, 1)
    assert ledger(suite)[-1]["verdicts"] == {"pass": 0, "fail": 0, "skipped": 2}
    assert run(suite).returncode == 0
    assert ledger(suite)[-1]["verdicts"] == {"pass": 2, "fail": 0, "skipped": 0}


def test_a_failed_unpaid_grader_is_not_counted_as_skipped(suite):
    """5a-L186. Input class: a run whose paid graders the CLI skipped and whose unpaid grader failed. The fail was measured, so
    it is counted as one; a paid grader's own missing pass is not, and neither is a grader whose kind nothing states."""
    r = run(suite, SKIPPED=True, PASS={"trigger-en-01": False})
    assert r.returncode == 0, r.stdout + r.stderr
    shown = {c["name"]: c for c in json.loads(r.stdout)["cases"]}
    assert [(shown[n]["passes"], shown[n]["fails"], shown[n]["skipped"]) for n in ("trigger-en-01", "trigger-en-02")] == [(0, 1, 0), (0, 0, 1)]
    assert ledger(suite)[-1]["verdicts"] == {"pass": 0, "fail": 1, "skipped": 1}

    module = load_wrapper()
    cases = suite.root / "graders-by-kind"
    write(cases, {"boundary-x/graders/01-loads-qa-demo.md": "---\ntype: tool_used\ntool: Skill\n---\n",
                  "boundary-x/graders/02-rule.md": "---\ntype: llm\nfocus: trace\n---\nThe rule holds.\n",
                  "boundary-x/graders/03-unclear.md": "no frontmatter\ntype: tool_used\n",
                  "boundary-x/graders/90-observe-loads-qa-other.md": "---\ntype: tool_used\ntool: Skill\n---\n"})
    unpaid = module.unpaid_graders(cases)
    assert unpaid == {"boundary-x": {"01-loads-qa-demo", "90-observe-loads-qa-other"}}

    def verdict(**passed):
        graders = [{"name": n, "passed": passed.get(k, True)} for k, n in (
            ("own", "01-loads-qa-demo"), ("paid", "02-rule"), ("unclear", "03-unclear"), ("seen", "90-observe-loads-qa-other"))]
        doc = {"cases": [{"name": "boundary-x", "arms": {"with": [{"graders": graders, "skippedPaidGraders": True}]}}]}
        return module.verdicts(doc, unpaid)[0][0]["runs"][0]["verdict"]

    assert [verdict(own=False), verdict(paid=False), verdict(unclear=False), verdict(seen=False), verdict()] == ["fail"] + ["skipped"] * 4

    # M1: only ``false`` is a measured fail. A free grader with no result, or another value, is a shape problem, not a fail.
    def read(**result):
        graders = [dict({"name": "01-loads-qa-demo"}, **result), {"name": "02-rule"}]
        doc = {"cases": [{"name": "boundary-x", "arms": {"with": [{"graders": graders, "skippedPaidGraders": True}]}}]}
        shown, odd = module.verdicts(doc, unpaid)
        return shown[0]["runs"][0]["verdict"], odd

    named = ["cases[0].arms.with[0]: the grader 01-loads-qa-demo's passed is not a boolean"]
    assert [read(), read(passed=None), read(passed="no"), read(passed=0)] == [("skipped", named)] * 4
    assert (read(passed=False), read(passed=True)) == (("fail", []), ("skipped", []))


def test_links_under_dir_are_named_on_every_exit_path(suite, tmp_path, monkeypatch, capsys):
    """5a-L185. Input class: a symbolic link under the output directory, which the scan for the key does not follow. It is named
    on the normal path, when the ledger line cannot be written, and when an exception ends the run."""
    said = "symbolic links under --out, not followed: results/latest"
    r = run(suite, LINK=True)
    assert r.returncode == 1 and r.stderr.count(said) == 1, r.stderr
    assert ledger(suite)[-1]["status"] == "ok"
    r = run(suite, LINK=True, LEDGER_GONE=str(suite.ledger))
    assert r.returncode == 1 and "LEDGER WRITE FAILED" in r.stderr and r.stderr.count(said) == 1, r.stderr

    module = load_wrapper("run_plugin_eval_for_links")
    out = tmp_path / "out"

    def execute(*args, **kwargs):
        (out / "results").mkdir(parents=True)
        (out / "results" / "latest").symlink_to("nowhere")
        return {}

    def broken(*args, **kwargs):
        raise RuntimeError("an unforeseen error")

    monkeypatch.setattr(module._harness, "execute", execute)
    monkeypatch.setattr(module, "_record", broken)
    monkeypatch.setattr(module, "in_quiet_window", lambda: False)
    args = argparse.Namespace(ledger=str(tmp_path / "books" / "costs.jsonl"), skill="qa-demo", runs=1, stage="s", stage_cap_usd=1.0,
                              budget_usd=1.0, model="m", judge_model="j", case=None, out=str(out), held_out=None)
    (tmp_path / "work").mkdir()
    with pytest.raises(RuntimeError):
        module._run(args, SECRET, "claude", tmp_path, tmp_path, "0" * 40, {}, ["trigger-en-01"], out, [pathlib.Path("trigger-en-01")])
    assert capsys.readouterr().err.count(said) == 1


def test_run_plugin_eval_docstring_names_every_summary_field(suite):
    """6a-L136: the module's docstring, the wrapper's only documentation, names each field of ``summary.json``."""
    assert run(suite).returncode == 0
    summary = json.loads((suite.out / "summary.json").read_text())
    told = load_wrapper().__doc__.split("``summary.json`` holds ", 1)[1].split("\n\n", 1)[0]
    fields = set(summary) | set(summary["cases"][0]) | set(summary["cases"][0]["runs"][0])
    assert "observed" in fields and sorted(f for f in fields if "``%s``" % f not in told) == []


def test_run_plugin_eval_binds_no_unused_helper_name():
    """5a-L177: every name the wrapper takes from the harness is used by the wrapper."""
    source = WRAPPER.read_text(encoding="utf-8")
    bound = re.findall(r"^(\w+) = _harness\.\w+$", source, re.M)
    assert len(bound) > 5 and [name for name in bound if len(re.findall(r"\b%s\b" % name, source.replace("_harness." + name, ""))) < 2] == []


def test_plugin_eval_refuses_a_prompt_frontmatter_it_cannot_parse(suite):
    # Input class: a prompt.md whose frontmatter the grant check cannot delimit, in a case the glob does not select.
    # Every form grants read-only tools only: the refusal is for a frontmatter that cannot be read, not for its grant.
    good = _case_files("qa-demo", "x", "p", "[Skill, Read]")["x/prompt.md"]
    forms = {"other line endings": good.replace("\n", "\r\n").encode("utf-8"),
             "a carriage return inside the frontmatter": good.replace("runs: 3\n", "runs: 3\r\n").encode("utf-8"),
             "a leading byte-order mark": ("﻿" + good).encode("utf-8"),
             "a leading blank line": ("\n" + good).encode("utf-8"),
             "no closing delimiter": good.replace("[Skill, Read]\n---\n", "[Skill, Read]\n").encode("utf-8"),
             "a closing delimiter with more on its line": good.replace("\n---\np", "\n--- x\np").encode("utf-8"),
             "a grant line after the frontmatter": (good + "allowed_tools: [Read]\n").encode("utf-8"),
             "bytes that are not UTF-8": good.encode("utf-8").replace(b"tags", b"t\xffgs")}
    path = suite.repo / "skills/qa-demo/evals/plugin/trigger-en-02/prompt.md"
    for label, data in forms.items():
        path.write_bytes(data)
        rev = commit(suite, {}, label)
        r = run(suite, "--commit", rev, case="trigger-en-01")
        assert r.returncode == 3, (label, r.stdout, r.stderr)
        assert "trigger-en-02/prompt.md" in r.stderr, (label, r.stderr)
    assert eval_calls(suite) == [] and not suite.ledger.exists()
    path.write_bytes(good.encode("utf-8"))
    assert run(suite, "--commit", commit(suite, {}, "clean"), case="trigger-en-01").returncode == 0


def test_plugin_eval_refuses_bad_arguments_before_anything_runs(suite):
    assert run(suite, env={"ANTHROPIC_API_KEY": None}).returncode == 3
    assert run(suite, env={"ANTHROPIC_API_KEY": ""}).returncode == 3
    assert run(suite, skill="../qa-demo").returncode == 2
    assert run(suite, skill="qa-missing").returncode == 2
    assert run(suite, runs="0").returncode == 2
    assert run(suite, budget="0").returncode == 2
    for stage, cap in ((None, "10"), ("s", None), ("s", "0"), ("s", "-1"), ("s", "nan"), ("s", "inf"), ("a b", "10"),
                       ("", "10"), ("x" * 65, "10"), ("../s", "10")):
        r = run(suite, stage=stage, stage_cap=cap)
        assert r.returncode == 2 and "--stage" in r.stderr, (stage, cap, r.stderr)
    assert run(suite, case="a/b").returncode == 2
    assert run(suite, case="no-such-case-*").returncode == 2
    assert run(suite, "--commit", "no-such-rev").returncode == 2
    used = suite.repo / ".superpowers" / "used"
    (used / "results").mkdir(parents=True)
    assert run(suite, out=used).returncode == 2
    # --out must resolve, symbolic links included, under the repository's .superpowers/, and never under skills/.
    elsewhere = suite.root / "elsewhere"
    elsewhere.mkdir()
    (suite.repo / ".superpowers" / "link").symlink_to(elsewhere, target_is_directory=True)
    refused = [elsewhere / "run", suite.repo / "skills" / "qa-demo" / "evals" / "run", suite.repo / ".superpowers",
               suite.repo / ".superpowers" / "link" / "run", suite.repo / ".superpowers" / ".." / "skills" / "run"]
    for out in refused:
        r = run(suite, out=out)
        assert r.returncode == 2 and "--out" in r.stderr, (out, r.stderr)
    assert not (elsewhere / "run").exists() and not (suite.repo / "skills" / "run").exists()
    assert not (suite.repo / "skills" / "qa-demo" / "evals" / "run").exists()
    assert eval_calls(suite) == [] and not suite.ledger.exists()


# -- review findings closed before the next paid plugin-eval run (milestone 5a's ledger and final review) -------------

def test_plugin_eval_refuses_a_grant_it_cannot_read(suite):
    """L187: a line that names the grant key in a form the grant check does not parse refuses the run
    (unreadable_grant), in a case the glob does not select, in prompt.md's frontmatter or in case.yaml. Input classes:
    other YAML key forms (quoted, explicit, tagged, written with an escape, split over an escaped line break, inside a
    list item or a flow mapping) and a leading byte-order mark. Every form grants read-only tools only: the refusal is
    for a grant that cannot be read, not for what it grants."""
    plain = "allowed_tools: [Skill, Read]"
    good = _case_files("qa-demo", "x", "p", "[Skill, Read]")["x/prompt.md"]
    case_yaml = 'schema_version: "1.1"\nname: trigger-en-02\n'
    forms = {
        "prompt.md": {"a double-quoted key": '"allowed_tools": [Skill, Read]',
                      "a single-quoted key": "'allowed_tools': [Skill, Read]",
                      "an explicit key": "? allowed_tools\n: [Skill, Read]",
                      "a tagged key": "!!str allowed_tools: [Skill, Read]",
                      "a key written with an escape": '"allowed\\x5ftools": [Skill, Read]',
                      "a key split over an escaped line break": '? "allowed\\\n  _tools"\n: [Skill, Read]',
                      "a key inside a list item": "extra:\n  - allowed_tools: [Skill, Read]",
                      "a key inside a flow mapping": "extra: {allowed_tools: [Skill, Read]}",
                      "a byte-order mark before the key": "﻿" + plain},
        "case.yaml": {"a leading byte-order mark": "﻿" + plain + "\n" + case_yaml,
                      "a quoted key under execution": case_yaml + 'execution:\n  "allowed_tools": [Read]\n'},
    }
    case = suite.repo / "skills/qa-demo/evals/plugin/trigger-en-02"
    for name, shown in forms.items():
        for label, form in shown.items():
            files = {"prompt.md": good, "case.yaml": case_yaml}
            files[name] = good.replace(plain, form) if name == "prompt.md" else form
            for file, text in files.items():
                (case / file).write_bytes(text.encode("utf-8"))
            r = run(suite, "--commit", commit(suite, {}, label), case="trigger-en-01")
            assert r.returncode == 3, (label, r.stdout, r.stderr)
            assert json.loads(r.stdout)["status"] == "unreadable_grant", (label, r.stdout)
            assert "trigger-en-02/%s: unreadable_grant:" % name in r.stderr, (label, r.stderr)
    assert eval_calls(suite) == [] and not suite.ledger.exists()
    (case / "prompt.md").write_text(good)
    (case / "case.yaml").write_text(case_yaml)
    assert run(suite, "--commit", commit(suite, {}, "clean"), case="trigger-en-01").returncode == 0


def test_plugin_eval_refuses_symlinked_case_files(suite):
    """L175: a symbolic link anywhere in the eval directory refuses the run, in a case the glob does not select: a
    linked prompt.md, case.yaml or grader file, a linked case directory, and a link that leads out of the eval
    directory."""
    base = suite.repo / "skills/qa-demo/evals/plugin"
    forms = {"a linked prompt.md": ("trigger-en-02/prompt.md", "../trigger-en-01/prompt.md"),
             "a linked case.yaml": ("trigger-en-02/case.yaml", "../trigger-en-01/case.yaml"),
             "a linked grader": ("trigger-en-02/graders/01-loads-qa-demo.md",
                                 "../../trigger-en-01/graders/01-loads-qa-demo.md"),
             "a linked case directory": ("trigger-en-03", "trigger-en-01"),
             "a link out of the eval directory": ("trigger-en-02/prompt.md", "../../../SKILL.md")}
    for label, (rel, target) in forms.items():
        path = base / rel
        kept = path.read_bytes() if path.exists() else None
        if kept is not None:
            path.unlink()
        path.symlink_to(target)
        r = run(suite, "--commit", commit(suite, {}, label), case="trigger-en-01")
        assert r.returncode == 3, (label, r.stdout, r.stderr)
        assert "symbolic link" in r.stderr and rel in r.stderr, (label, r.stderr)
        path.unlink()
        if kept is not None:
            path.write_bytes(kept)
        commit(suite, {}, "restore: " + label)
    assert eval_calls(suite) == [] and not suite.ledger.exists()
    assert run(suite, case="trigger-en-01").returncode == 0


def test_plugin_eval_flags_a_selected_case_missing_from_the_result(suite):
    """L176: a case the wrapper selected that the CLI's result leaves out is named in the end line's runs_mismatch, and
    so is a result case the wrapper did not select (the end line's cases and the projection come from its selection);
    either makes the run not ok."""
    module = load_wrapper()
    shown = [{"name": "a", "runs_per_case": 1, "runs": [{}]}, {"name": 7, "runs_per_case": 1, "runs": [{}]}]
    assert module.runs_differ(shown, 1, ["a", "b"]) == ["b", "cases[1]"]
    r = run(suite, DROP="trigger-en-02")
    end = ledger(suite)[-1]
    assert r.returncode == 1 and end["status"] == "runs_mismatch" and end["runs_mismatch"] == ["trigger-en-02"]
    assert end["cases"] == ["trigger-en-01", "trigger-en-02"] and end["cost_usd"] == 0.42
    assert json.loads(r.stdout)["status"] == "runs_mismatch"
    r = run(suite, EXTRA="near-en-01")
    end = ledger(suite)[-1]
    assert r.returncode == 1 and end["status"] == "runs_mismatch" and end["runs_mismatch"] == ["near-en-01"]
    assert run(suite).returncode == 0 and ledger(suite)[-1]["runs_mismatch"] == []


def test_plugin_eval_end_line_and_failure_print_are_redacted_after_encoding(suite):
    """L183. Input class: CLI text that the end line copies, holding a non-ASCII character next to key-form characters,
    so that a key form shows only once the line is encoded. The ledger's end line, its copy in costs.jsonl,
    summary.json and the record printed when the ledger cannot be written hold no form of the key, and each still
    parses as JSON."""
    r = run(suite, ENCODED_LEAK=True)
    assert r.returncode == 0, r.stdout + r.stderr
    end = ledger(suite)[-1]
    assert end["event"] == "end" and end["partial_reason"] == MARKER and end["claude_version"] == MARKER
    assert [json.loads(line) for line in (suite.out / "costs.jsonl").read_text().splitlines()] == [end]
    assert json.loads((suite.out / "summary.json").read_text())["status"] == "ok"
    assert_no_key_saved(suite, r)
    r = run(suite, ENCODED_LEAK=True, LEDGER_GONE=str(suite.ledger))
    assert r.returncode == 1 and "LEDGER WRITE FAILED" in r.stderr, r.stderr
    printed = r.stderr.split("the record follows so the spend is not lost:\n", 1)[1].splitlines()[0]
    assert json.loads(printed)["partial_reason"] == MARKER
    assert_no_key_saved(suite, r)


@pytest.mark.parametrize("shape", ["deep-600", "deep-5000", "deep-200000", "huge", "raising"])
def test_plugin_eval_deep_or_huge_values_still_write_the_end_line(suite, tmp_path, monkeypatch, shape):
    """L184, L188: whatever the CLI's result holds, a paid run's end line is written and parses, and the scan still
    runs. Input classes: a value nested deeper than a recursive copy or a JSON reader allows (in text the end line
    copies and in a grader's result), amounts too large for a float (an integer and a float), and, in process, any
    error raised while the record is built."""
    if shape == "raising":
        module = load_wrapper()

        def broken(*_args):
            raise RuntimeError("an unforeseen value")

        monkeypatch.setattr(module, "verdicts", broken)
        out = tmp_path / "out"
        out.mkdir()
        (out / "result.json").write_text(json.dumps({"costUsd": 0.42, "cases": []}))
        books = module.Ledger(tmp_path / "books" / "costs.jsonl")
        args = argparse.Namespace(model="m", judge_model="j", skill="qa-demo", case=None, runs=1, stage="s",
                                  stage_cap_usd=1.0, held_out="heldout-x1.json")
        outcome = {"interrupted": False, "timed_out": False, "exit_code": 0, "stdout": "", "stderr": "", "swept": [],
                   "sweeper_blind": False, "wall_ms": 5}
        staged = {"eval_dir": "plugin-evals/qa-demo", "evals_removed": 2, "manifest_written": True}
        written = module._record(args, SECRET, tmp_path, "0" * 40, staged, ["trigger-en-01"], out, books, "rid",
                                 "plugin-eval:qa-demo", ["claude", "plugin", "eval"], outcome, 0.1)
        end = json.loads(books.path.read_text())
        assert written[0] == "failed" and end["event"] == "end" and end["run_id"] == "rid" and end["stage"] == "s"
        assert end["cost_unknown"] is True and end["cost_usd"] is None and end["record_error"] == "RuntimeError"
        assert end["held_out"] == "heldout-x1.json"            # T12-C: this line names the table too
        return
    r = run(suite, MODE="leak", **({"HUGE": True} if shape == "huge" else {"DEEP": int(shape.split("-")[1])}))
    assert "Traceback" not in r.stderr, r.stderr
    start_line, end = ledger(suite)
    assert end["event"] == "end" and end["run_id"] == start_line["run_id"] and end["stage"] == "test-stage"
    assert "record_error" not in end            # each value is handled where it is read, not by the last resort
    assert_no_key_saved(suite, r)
    if shape == "huge":
        assert r.returncode == 1 and end["status"] == "failed" and end["cost_unknown"] is True
        assert end["cost_usd"] is None and end["duration_ms"] is None
        assert run(suite).returncode == 3                   # an unknown cost refuses every later run
    elif end["cost_unknown"]:                   # the JSON reader gave up on the nesting: an unreadable result
        assert shape != "deep-600" and r.returncode == 1 and end["status"] == "failed"
    else:                                       # read, then copied only down to a fixed depth
        assert load_wrapper().DEEPER in json.dumps(end["partial_reason"])
        assert load_wrapper().DEEPER in (suite.out / "summary.json").read_text()


def test_plugin_eval_sighup_writes_the_end_line_and_scans(suite):
    """L189: a hang-up while the CLI runs ends the run as a termination does: the end line (interrupted, unknown cost),
    the scan of the output directory (here a file the CLI wrote the key into before it hung) and a non-zero exit. A
    hang-up the caller set to be ignored stays ignored, and the run goes on."""
    proc = start(suite, MODE="hang", EARLY_LEAK=True, hangup=signal.SIG_DFL)
    wait_for_eval(suite, proc)
    proc.send_signal(signal.SIGHUP)
    out, err = proc.communicate(timeout=60)
    assert proc.returncode == 1, (proc.returncode, out, err)
    start_line, end = ledger(suite)
    assert end["run_id"] == start_line["run_id"] and end["status"] == "interrupted" and end["cost_unknown"] is True
    assert (suite.out / "results" / "early.txt").read_bytes() == ("early %s\n" % MARKER).encode("ascii")
    blobs = [p.read_bytes() for p in suite.out.rglob("*") if p.is_file()] + [out.encode(), err.encode()]
    blobs += [p.read_bytes() for p in suite.ledger.parent.rglob("*") if p.is_file()]
    for form in key_forms():
        assert not [b for b in blobs if form in b], form

    suite.ledger = suite.root / "ledger-2" / "costs.jsonl"
    proc = start(suite, MODE="hang", HANG_SECONDS=3, hangup=signal.SIG_IGN)
    wait_for_eval(suite, proc)
    proc.send_signal(signal.SIGHUP)
    out, err = proc.communicate(timeout=60)
    assert proc.returncode == 0, (proc.returncode, out, err)
    assert ledger(suite)[-1]["status"] == "ok"


def test_plugin_eval_stage_cap_refuses_a_projection_over_the_cap(suite):
    """m4: what the stage has spent (its end lines in the ledger) plus the run's projection (each selected case's projected
    cost by kind, times --runs) must not pass --stage-cap-usd, and the CLI's --max-cost-usd is the smaller of the
    ledger's remainder and the stage's. A case of a kind with no worst cost cannot be projected, which refuses the run
    too."""
    module = load_wrapper()
    assert module.CASE_PROJECTION_USD == {"trigger": 0.10, "near": 0.10, "boundary": 0.20}
    cases = [pathlib.Path("plugin-evals/x/trigger-en-01"), pathlib.Path("near-es-02"), pathlib.Path("boundary-host")]
    assert module.projection(cases, 3, {}) == 1.2 and module.projection(cases[:1], 1, {}) == 0.1

    r = run(suite, stage="s1", stage_cap="0.19", COST="0.15")          # two trigger cases, one run each: 0.20
    assert r.returncode == 3 and json.loads(r.stdout)["status"] == "stage_cap_reached", r.stdout + r.stderr
    assert "stage_cap_reached" in r.stderr and eval_calls(suite) == [] and ledger(suite) == []
    assert run(suite, stage="s1", stage_cap="0.2", COST="0.15").returncode == 0
    assert max_cost(eval_calls(suite)[-1]) == "0.2000" and ledger(suite)[-1]["stage"] == "s1"
    assert run(suite, stage="s1", stage_cap="0.5", COST="0.15").returncode == 0          # 0.15 spent in s1
    assert max_cost(eval_calls(suite)[-1]) == "0.3500"
    r = run(suite, stage="s1", stage_cap="0.49", COST="0.15")          # 0.30 spent and 0.20 projected
    assert r.returncode == 3 and json.loads(r.stdout)["status"] == "stage_cap_reached" and len(eval_calls(suite)) == 2
    assert run(suite, stage="s2", stage_cap="0.49", COST="0.15").returncode == 0         # s1's spend does not count
    assert max_cost(eval_calls(suite)[-1]) == "0.4900"
    assert run(suite, stage="s3", stage_cap="9", budget="0.6", COST="0.15").returncode == 0   # 0.45 of 0.60 spent
    assert max_cost(eval_calls(suite)[-1]) == "0.1500"

    boundary = {"skills/qa-demo/evals/plugin/" + k: v for k, v in _case_files("qa-demo", "boundary-host", "B.").items()}
    rev = commit(suite, boundary)                       # every kind: four cases, two runs each, 2 x 0.50
    r = run(suite, "--commit", rev, stage="s4", stage_cap="0.99", runs="2", case=None)
    assert r.returncode == 3 and json.loads(r.stdout)["status"] == "stage_cap_reached"
    assert run(suite, "--commit", rev, stage="s4", stage_cap="1", runs="2", case=None).returncode == 0
    assert max_cost(eval_calls(suite)[-1]) == "1.0000"
    other = {"skills/qa-demo/evals/plugin/" + k: v for k, v in _case_files("qa-demo", "other-en-01", "O.").items()}
    r = run(suite, "--commit", commit(suite, other), stage="s5", case=None)
    assert r.returncode == 3 and json.loads(r.stdout)["status"] == "stage_cap_reached" and "other-en-01" in r.stderr
    assert len(eval_calls(suite)) == 5


def test_plugin_eval_unknown_stage_spend_refuses(suite):
    """m4: an end line of the stage whose cost is unknown makes the stage's spend unknown, which refuses the run
    (stage_cap_reached) before anything is paid; another stage's lines and start lines do not count toward it."""
    module = load_wrapper()
    end = {"event": "end", "run_id": "a", "stage": "s", "cost_usd": 0.1, "cost_unknown": False}
    assert module.stage_spend([end, dict(end, run_id="b", cost_usd=0.2)], "s") == 0.3
    for unknown in ({"cost_unknown": True}, {"cost_usd": None}, {"cost_usd": "0.1"}, {"cost_usd": -1},
                    {"cost_usd": float("nan")}, {"cost_usd": True}):
        assert module.stage_spend([end, dict(end, run_id="b", **unknown)], "s") is None, unknown
        assert module.stage_spend([end, dict(end, run_id="b", stage="other", **unknown)], "s") == 0.1, unknown
    assert module.stage_spend([{"event": "start", "run_id": "c", "stage": "s"}], "s") == 0.0

    suite.ledger.parent.mkdir()
    lines = [{"event": "start", "run_id": "a", "timestamp": "t"}, dict(end, cost_usd=None, cost_unknown=True)]
    suite.ledger.write_text("".join(json.dumps(line) + "\n" for line in lines))
    r = run(suite, stage="s")
    assert r.returncode == 3 and json.loads(r.stdout)["status"] == "stage_cap_reached", r.stdout + r.stderr
    assert "unknown" in r.stderr
    with suite.ledger.open("a") as fh:          # a later end line of the same run does not hide the unknown one
        fh.write(json.dumps(end) + "\n")
    r = run(suite, stage="s")
    assert r.returncode == 3 and json.loads(r.stdout)["status"] == "stage_cap_reached", r.stdout + r.stderr
    assert eval_calls(suite) == []


def test_plugin_eval_refuses_where_process_environments_are_files(suite):
    """m5: the wrapper run as a caller runs it, with the only host check its command line has. On a host whose process
    environments are readable as files (procfs class; the Linux test images are such hosts) it refuses before anything
    is exported: no CLI call (not even the help probe), no ledger line, no output directory and no scratch copy."""
    exposed = load_wrapper().environ_exposed()
    assert exposed or not sys.platform.startswith("linux")
    r = run(suite, real_host=True)
    if not exposed:                                     # a host with no such filesystem runs as usual
        assert r.returncode == 0, r.stdout + r.stderr
        return
    assert r.returncode == 3, r.stdout + r.stderr
    assert json.loads(r.stdout)["status"] == "key_reachable_by_read_tools"
    assert "key_reachable_by_read_tools" in r.stderr
    assert calls(suite) == [] and not suite.ledger.exists() and not suite.out.exists()
    assert list(suite.tmp.iterdir()) == []


def test_no_paid_call_starts_in_the_quiet_window(suite):
    """6a.3: no invocation starts from 23:20 (included) to 00:00 (excluded) local time: exit 3, quiet_window, no ledger
    line and no CLI call; just before the window it runs."""
    module = load_wrapper()
    at = lambda h, m: time.struct_time((2026, 1, 1, h, m, 0, 3, 1, 0))
    assert [module.in_quiet_window(at(h, m)) for h, m in ((23, 19), (23, 20), (23, 59), (0, 0))] == [False, True, True, False]
    r = run(suite, env={"QA_TEST_NOW": "23:30"})
    assert r.returncode == 3 and json.loads(r.stdout)["status"] == "quiet_window", r.stdout + r.stderr
    assert "quiet_window" in r.stderr and ledger(suite) == [] and eval_calls(suite) == []
    assert run(suite, env={"QA_TEST_NOW": "23:19"}).returncode == 0 and len(ledger(suite)) == 2


def test_every_ledger_line_carries_the_stage(suite):
    """6a.3: the start line carries the stage, as the end line does."""
    assert run(suite, stage="s1").returncode == 0
    assert [(line["event"], line["stage"]) for line in ledger(suite)] == [("start", "s1"), ("end", "s1")]


def test_case_projection_takes_the_stage_measured_unit_when_larger(suite):
    """6a.3: the projection is the larger of the kind's floor and the stage's measured unit (largest end-line cost per case
    and run among the stage's lines whose cases are all of one kind); the unit changes what the stage cap sees."""
    module = load_wrapper()
    trig_a, trig_b = pathlib.Path("trigger-en-01"), pathlib.Path("trigger-en-02")
    near = pathlib.Path("near-en-01")
    end = {"event": "end", "stage": "t", "cases": ["trigger-en-01", "trigger-en-02"], "runs": 3, "cost_usd": 1.08,
           "cost_unknown": False}
    mixed = dict(end, cases=["trigger-en-01", "near-en-01"], cost_usd=9.0)
    other = dict(end, stage="u", cost_usd=9.0)
    unknown = dict(end, cost_usd=None, cost_unknown=True)
    assert module.stage_units([end, mixed, other, unknown, {"event": "start", "stage": "t"}], "t") == {"trigger": 0.18}
    assert module.stage_units([end, dict(end, cost_usd=0.6)], "t") == {"trigger": 0.18}
    assert module.projection([trig_a, trig_b], 3, {"trigger": 0.18}) == pytest.approx(1.08)
    assert module.projection([trig_a, trig_b], 3, {"trigger": 0.05}) == pytest.approx(0.60)
    assert module.projection([near], 3, {}) == pytest.approx(0.30)
    # in a run: stage s1 measured 0.30 per case (0.60 for two cases, one run); the next run's projection is 0.60, not 0.20
    assert run(suite, stage="s1", stage_cap="5", COST="0.60").returncode == 0
    r = run(suite, stage="s1", stage_cap="1.1")                # 0.60 spent and 0.60 projected pass 1.1; the floor's 0.20 would not
    assert r.returncode == 3 and json.loads(r.stdout)["status"] == "stage_cap_reached" and len(eval_calls(suite)) == 1
    assert run(suite, stage="s1", stage_cap="1.2").returncode == 0


# -- 6a: observation graders and collision staging --------------------------------------------------------------------

def test_observation_graders_are_reported_and_left_out_of_the_verdict(suite):
    """A grader named with ``OBSERVE_PREFIX`` records what else loaded; it never decides a run. Each run's verdict comes
    from its other graders, its ``observed`` maps each observation grader to whether it passed, and each case's
    ``observed`` counts the runs in which each one passed. Every grader result stays in the run's ``graders``."""
    module = load_wrapper()
    assert module.OBSERVE_PREFIX == "90-observe-"

    def graders(own, release, security):
        return [{"name": "01-loads-qa-demo", "passed": own}, {"name": "90-observe-loads-qa-release", "passed": release},
                {"name": "90-observe-loads-qa-security", "passed": security}]

    doc = {"cases": [{"name": "trigger-en-01", "runsPerCase": 3, "arms": {"with": [
        {"graders": graders(True, False, True)}, {"graders": graders(False, True, True)},
        {"graders": graders(True, False, False), "skippedPaidGraders": True}]}}]}
    shown, odd = module.verdicts(doc)
    assert odd == []
    first, second, third = shown[0]["runs"]
    assert first["verdict"] == "pass" and first["passed"] is True
    assert first["observed"] == {"90-observe-loads-qa-release": False, "90-observe-loads-qa-security": True}
    assert second["verdict"] == "fail" and second["observed"] == {"90-observe-loads-qa-release": True,
                                                                  "90-observe-loads-qa-security": True}
    assert third["verdict"] == "skipped" and third["observed"] == {"90-observe-loads-qa-release": False,
                                                                   "90-observe-loads-qa-security": False}
    assert [len(r["graders"]) for r in (first, second, third)] == [3, 3, 3]
    assert (shown[0]["passes"], shown[0]["fails"], shown[0]["skipped"]) == (1, 1, 1)
    assert shown[0]["observed"] == {"90-observe-loads-qa-release": 1, "90-observe-loads-qa-security": 2}
    # A run with observation graders only has no grader that decides it: it is not a pass.
    alone = {"cases": [{"name": "x", "arms": {"with": [{"graders": graders(True, True, True)[1:]}]}}]}
    run_alone = module.verdicts(alone)[0][0]["runs"][0]
    assert run_alone["verdict"] == "fail" and run_alone["observed"] == {"90-observe-loads-qa-release": True,
                                                                        "90-observe-loads-qa-security": True}
    # A case with no observation grader reports an empty map.
    plain = {"cases": [{"name": "y", "arms": {"with": [{"graders": graders(True, True, True)[:1]}]}}]}
    assert module.verdicts(plain)[0][0]["observed"] == {} and module.verdicts(plain)[0][0]["runs"][0]["observed"] == {}

    # Through the CLI: the observation failed in every run, and every run passed.
    r = run(suite, OBSERVED={"90-observe-loads-qa-release": False})
    assert r.returncode == 0, r.stdout + r.stderr
    summary = {c["name"]: c for c in json.loads((suite.out / "summary.json").read_text())["cases"]}
    printed = {c["name"]: c for c in json.loads(r.stdout)["cases"]}
    for name in ("trigger-en-01", "trigger-en-02"):
        assert (summary[name]["passes"], summary[name]["fails"]) == (1, 0)
        assert summary[name]["runs"][0]["verdict"] == "pass"
        assert summary[name]["runs"][0]["observed"] == {"90-observe-loads-qa-release": False}
        assert summary[name]["observed"] == {"90-observe-loads-qa-release": 0}
        assert printed[name]["observed"] == {"90-observe-loads-qa-release": 0}
    assert ledger(suite)[-1]["verdicts"] == {"pass": 2, "fail": 0, "skipped": 0} and ledger(suite)[-1]["status"] == "ok"
    r = run(suite, OBSERVED={"90-observe-loads-qa-release": True})
    assert json.loads(r.stdout)["cases"][0]["observed"] == {"90-observe-loads-qa-release": 1}


def _collection(base, files):
    """A downloaded collection's folder: ``files`` maps relative paths to text."""
    for rel, text in files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return base


def _digest(files):
    """The recorded digest of a staged collection: SHA-256 over, for each staged file in sorted path order, its path, a
    NUL byte, the SHA-256 hex digest of its bytes and a newline."""
    total = hashlib.sha256()
    for rel in sorted(files):
        total.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(files[rel].encode("utf-8")).hexdigest().encode() + b"\n")
    return total.hexdigest()


def test_with_plugin_stages_only_skill_markdown_and_names_it_in_each_case(suite):
    """``--with-plugin DIR`` stages another collection's skill text beside the suite for a collision run: only the regular
    files ``skills/*/SKILL.md`` and ``skills/*/references/*.md`` are copied to ``plugin-evals/_with/<name>/`` of the export,
    with a generated manifest naming it; nothing else of the collection (manifests, hooks, agents, scripts, other files)
    reaches the export. Each staged case's prompt.md names the suite and each staged collection in ``plugins:``, relative
    to the case. The end line records each collection's name, source and digest. Nothing is written to the repository."""
    collisions = suite.repo.resolve() / ".superpowers" / "collisions"
    staged_a = {"skills/alpha/SKILL.md": "---\nname: alpha\ndescription: A.\n---\nalpha\n",
                "skills/alpha/references/guide.md": "guide\n", "skills/beta/SKILL.md": "---\nname: beta\n---\nbeta\n"}
    acme = _collection(collisions / "acme@abc123", dict(staged_a, **{
        ".claude-plugin/plugin.json": '{"name": "acme", "hooks": "./hooks/hooks.json"}\n',
        "hooks/hooks.json": "{}\n", "agents/a.md": "agent\n", "README.md": "readme\n", "skills/SKILL.md": "top\n",
        "skills/alpha/scripts/run.sh": "echo run\n", "skills/alpha/references/nested/deep.md": "deep\n",
        "skills/alpha/references/data.json": "{}\n", "skills/alpha/notes.md": "notes\n",
        "skills/alpha/evals/case.md": "case\n", "skills/beta/SKILL.MD.bak": "bak\n"}))
    staged_b = {"skills/gamma/SKILL.md": "---\nname: gamma\n---\ngamma\n"}
    other = _collection(collisions / "other-kit", staged_b)
    before = {p: p.read_bytes() for p in collisions.rglob("*") if p.is_file()}

    r = run(suite, "--with-plugin", str(acme), "--with-plugin", str(other), case=None)
    assert r.returncode == 0, r.stdout + r.stderr
    call = eval_calls(suite)[0]
    assert sorted(f for f in call["files"] if f.startswith("plugin-evals/_with/")) == sorted(
        ["plugin-evals/_with/acme/" + rel for rel in staged_a] + ["plugin-evals/_with/other-kit/" + rel for rel in staged_b]
        + ["plugin-evals/_with/acme/.claude-plugin/plugin.json", "plugin-evals/_with/other-kit/.claude-plugin/plugin.json"])
    for name, files in (("acme", staged_a), ("other-kit", staged_b)):
        assert json.loads(call["with"]["plugin-evals/_with/%s/.claude-plugin/plugin.json" % name]) == {"name": name}
        for rel, text in files.items():
            assert call["with"]["plugin-evals/_with/%s/%s" % (name, rel)] == text
    assert json.loads(call["manifest"]) == {"name": "qa-engineering-suite"}
    eval_dir = call["argv"][call["argv"].index("--eval-dir") + 1]
    assert sorted(call["prompts"]) == ["near-en-01", "trigger-en-01", "trigger-en-02"]
    for case, prompt in call["prompts"].items():
        head = prompt.split("\n---\n", 1)[0]
        lines = [line for line in head.splitlines() if line.startswith("plugins:")]
        assert lines == ['plugins: ["../../..", "../../_with/acme", "../../_with/other-kit"]'], (case, head)
        named = json.loads(lines[0][len("plugins: "):])
        assert [os.path.normpath(os.path.join(eval_dir, case, p)) for p in named] == [
            ".", "plugin-evals/_with/acme", "plugin-evals/_with/other-kit"]
        assert "\nruns: 1\n" in prompt and "allowed_tools: [Skill, Read, Glob, Grep]" in head
    end = ledger(suite)[-1]
    assert end["status"] == "ok" and end["with_plugins"] == [
        {"name": "acme", "source": ".superpowers/collisions/acme@abc123", "files": 3, "sha256": _digest(staged_a)},
        {"name": "other-kit", "source": ".superpowers/collisions/other-kit", "files": 1, "sha256": _digest(staged_b)}]
    assert {p: p.read_bytes() for p in collisions.rglob("*") if p.is_file()} == before
    changed = [line for line in _git(suite.repo, "status", "--porcelain").splitlines() if "__pycache__" not in line]
    assert not (suite.repo / "plugin-evals").exists() and changed == []      # the bytecode of the imported harness aside

    # Without the option nothing is staged beside the suite and no case names a plugin.
    assert run(suite).returncode == 0
    call = eval_calls(suite)[-1]
    assert call["with"] == {} and not [f for f in call["files"] if f.startswith("plugin-evals/_with")]
    assert not [p for p in call["prompts"].values() if "plugins:" in p]
    assert ledger(suite)[-1]["with_plugins"] == []


def test_with_plugin_refuses_a_path_outside_the_collisions_folder_or_a_link(suite):
    """Rule: ``DIR`` must resolve to a folder strictly under the repository's ``.superpowers/collisions/``, with no
    symbolic link in its path or anywhere inside it, holding at least one ``skills/*/SKILL.md`` and named so that its
    staged name is a plugin name of its own. Anything else exits 2 with the reason, before the export, the CLI and any
    ledger line. Input classes: a folder elsewhere, elsewhere under ``.superpowers/``, the collisions folder itself, a
    path that leaves it through ``..``, a missing folder, a file, a linked folder, a link in the path, a link inside the
    folder (to a file or a directory, staged or not), a folder with no skill, and names that are not plugin names, clash
    with the suite's or clash with each other."""
    repo = suite.repo.resolve()
    superpowers, collisions = repo / ".superpowers", repo / ".superpowers" / "collisions"
    skill = {"skills/a/SKILL.md": "---\nname: a\n---\n"}
    good = _collection(collisions / "good", skill)
    elsewhere = _collection(suite.root / "elsewhere" / "kit", skill)
    _collection(superpowers / "other" / "kit", skill)
    _collection(collisions / "real-parent" / "kit", skill)
    (collisions / "a-file").write_text("x\n")
    (collisions / "linked").symlink_to(good, target_is_directory=True)
    (collisions / "link-parent").symlink_to(collisions / "real-parent", target_is_directory=True)
    inner_file = _collection(collisions / "inner-file", {"skills/b/SKILL.md": "b\n"})
    (inner_file / "skills" / "a").mkdir()
    (inner_file / "skills" / "a" / "SKILL.md").symlink_to(elsewhere / "skills" / "a" / "SKILL.md")
    inner_dir = _collection(collisions / "inner-dir", {"skills/b/SKILL.md": "b\n"})
    (inner_dir / "skills" / "a").symlink_to(elsewhere / "skills" / "a", target_is_directory=True)
    unstaged = _collection(collisions / "unstaged-link", skill)
    (unstaged / "README.md").symlink_to(elsewhere / "skills" / "a" / "SKILL.md")
    _collection(collisions / "no-skill", {"README.md": "x\n", "skills/a/notes.md": "x\n"})
    _collection(collisions / "qa-engineering-suite@1", skill)
    _collection(collisions / "-dash", skill)
    _collection(collisions / "twin@1", skill)
    _collection(collisions / "twin@2", skill)
    refused = {
        "a folder elsewhere": ([elsewhere], "strictly under"),
        "elsewhere under .superpowers": ([superpowers / "other" / "kit"], "strictly under"),
        "the collisions folder itself": ([collisions], "strictly under"),
        "a path that leaves through ..": ([str(collisions) + "/../other/kit"], "strictly under"),
        "a missing folder": ([collisions / "missing"], "is not a folder"),
        "a file": ([collisions / "a-file"], "is not a folder"),
        "a linked folder": ([collisions / "linked"], "symbolic link"),
        "a link in the path": ([collisions / "link-parent" / "kit"], "symbolic link"),
        "a link to a file inside": ([inner_file], "symbolic link"),
        "a link to a directory inside": ([inner_dir], "symbolic link"),
        "a link inside that would not be staged": ([unstaged], "symbolic link"),
        "no skill": ([collisions / "no-skill"], "holds no skills/*/SKILL.md"),
        "the suite's own name": ([collisions / "qa-engineering-suite@1"], "plugin name"),
        "not a plugin name": ([collisions / "-dash"], "plugin name"),
        "two folders with one name": ([collisions / "twin@1", collisions / "twin@2"], "plugin name"),
    }
    for label, (dirs, reason) in refused.items():
        flags = [arg for d in dirs for arg in ("--with-plugin", str(d))]
        r = run(suite, *flags)
        assert r.returncode == 2, (label, r.stdout, r.stderr)
        assert "--with-plugin" in r.stderr and reason in r.stderr, (label, r.stderr)
    # The collisions folder itself reached through a link.
    real = superpowers / "collisions-real"
    _collection(real / "kit", skill)
    moved = superpowers / "collisions-moved"
    collisions.rename(moved)
    collisions.symlink_to(real, target_is_directory=True)
    r = run(suite, "--with-plugin", str(collisions / "kit"))
    assert r.returncode == 2 and "symbolic link" in r.stderr, r.stderr
    collisions.unlink()
    moved.rename(collisions)
    assert eval_calls(suite) == [] and not suite.ledger.exists()
    assert run(suite, "--with-plugin", str(good)).returncode == 0
    assert run(suite, "--with-plugin", str(collisions / "twin@1")).returncode == 0


def test_a_directory_at_an_allow_listed_path_is_named_not_skipped(suite):
    """6a-L152. Input class: a folder where the allow list expects a skill's text. The collection holds another skill that could
    be staged, so skipping the folder would run without part of the collection and say nothing."""
    collisions = suite.repo.resolve() / ".superpowers" / "collisions"
    for name, folder in (("skill-folder", "skills/b/SKILL.md"), ("reference-folder", "skills/a/references/guide.md")):
        made = _collection(collisions / name, {"skills/a/SKILL.md": "---\nname: a\n---\n"})
        (made / folder).mkdir(parents=True)
        r = run(suite, "--with-plugin", str(made))
        assert r.returncode == 2 and folder in r.stderr and "is not a regular file" in r.stderr, (name, r.stdout, r.stderr)
    assert eval_calls(suite) == [] and not suite.ledger.exists()


def test_with_plugin_refuses_a_file_it_cannot_stage_as_one_regular_file(suite, monkeypatch, capsys):
    """R23. Rule: every allow-listed file of a collection is one regular file with one link, every folder of it can be listed,
    and the staged names differ when letter case is ignored, from each other and from the suite's. Anything else exits 2
    with the reason, before the CLI and any ledger line, even when the collection holds another skill that could be
    staged. A file outside the allow list may have more than one link: none of its bytes are read."""
    collisions = suite.repo.resolve() / ".superpowers" / "collisions"
    skill = {"skills/a/SKILL.md": "---\nname: a\n---\n"}
    outside = _collection(suite.root / "elsewhere", {"notes.md": "notes\n"})
    irregular = _collection(collisions / "irregular", skill)
    (irregular / "skills" / "a" / "references").mkdir()
    os.mkfifo(str(irregular / "skills" / "a" / "references" / "guide.md"))
    linked = _collection(collisions / "linked-twice", skill)
    (linked / "skills" / "b").mkdir()
    os.link(str(outside / "notes.md"), str(linked / "skills" / "b" / "SKILL.md"))
    twins = [_collection(collisions / name, skill) for name in ("Twin@1", "tWin@2")]
    shouted = _collection(collisions / "QA-Engineering-Suite@2", skill)
    for dirs, reason in (([irregular], "is not a regular file"), ([linked], "more than one link"), (twins, "plugin name"),
                         ([shouted], "plugin name")):
        r = run(suite, *[arg for d in dirs for arg in ("--with-plugin", str(d))])
        assert r.returncode == 2 and reason in r.stderr, (reason, r.stdout, r.stderr)

    # The test user may be root, whom file modes do not bind, so the folder's listing fails in process instead.
    locked = _collection(collisions / "locked-folder", dict(skill, **{"skills/b/references/guide.md": "guide\n"}))
    spec = importlib.util.spec_from_file_location("run_plugin_eval_for_listing", str(suite.wrapper))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    real = os.scandir

    def scandir(path="."):
        if os.path.basename(os.fspath(path)) == "references":
            raise PermissionError(13, "Permission denied", os.fspath(path))
        return real(path)

    with monkeypatch.context() as patch:
        patch.setattr(os, "scandir", scandir)
        with pytest.raises(SystemExit) as stopped:
            module.read_collection(str(locked))
    assert stopped.value.code == 2 and "cannot be listed" in capsys.readouterr().err
    assert eval_calls(suite) == [] and not suite.ledger.exists()

    spare = _collection(collisions / "spare", skill)
    os.link(str(outside / "notes.md"), str(spare / "NOTES.md"))
    assert run(suite, "--with-plugin", str(spare)).returncode == 0


# -- held-out tables (``--held-out``) -----------------------------------------------------------------------------------

HELD_OUT = {"skill": "qa-demo",
            "trigger": [{"id": "h1-en-01", "lang": "en", "prompt": "Held-out request."}],
            "near_miss": [{"id": "h1-es-01", "lang": "es", "prompt": "Otra cosa.", "target": "qa-other"}]}


def _with_held_out(s, spec, name="heldout-x1.json"):
    """Commits a catalog, the case renderer and a held-out table (an object, or a text as it is) for ``qa-demo``."""
    shutil.copy(str(REPO / "tools" / "build_evals.py"), str(s.repo / "tools" / "build_evals.py"))
    return commit(s, {"catalog.json": json.dumps({"skills": ["qa-demo", "qa-other"]}),
                      "skills/qa-demo/evals/" + name: spec if isinstance(spec, str) else json.dumps(spec)})


def test_held_out_runs_only_the_tables_prompts_rendered_as_cases(suite):
    head = _with_held_out(suite, HELD_OUT)
    write(suite.repo, {"skills/qa-demo/evals/heldout-x1.json": "not committed"})     # the export's table counts
    r = run(suite, "--held-out", "heldout-x1.json", case=None, runs="3")
    assert r.returncode == 0, r.stderr
    call = eval_calls(suite)[0]
    assert sorted(call["prompts"]) == ["near-h1-es-01", "trigger-h1-en-01"]           # none of the skill's own cases
    assert "Held-out request." in call["prompts"]["trigger-h1-en-01"] and "runs: 3" in call["prompts"]["trigger-h1-en-01"]
    staged = [f for f in call["files"] if f.startswith("plugin-evals/")]
    assert "plugin-evals/qa-demo/trigger-h1-en-01/graders/01-loads-qa-demo.md" in staged
    assert "plugin-evals/qa-demo/near-h1-es-01/graders/01-does-not-load-qa-demo.md" in staged
    assert "plugin-evals/qa-demo/near-h1-es-01/graders/02-loads-qa-other.md" in staged
    assert not [f for f in call["files"] if "heldout" in f or (f.startswith("skills/") and "evals" in f.split("/"))]
    start_line, end = ledger(suite)
    assert end["held_out"] == "heldout-x1.json" and end["commit"] == head and end["status"] == "ok"
    named = (start_line, json.loads(r.stdout), json.loads((suite.out / "summary.json").read_text()))       # T12-C
    assert [doc.get("held_out") for doc in named] == ["heldout-x1.json"] * 3
    assert run(suite, "--held-out", "heldout-x1.json", case="trigger-*").returncode == 0
    assert sorted(eval_calls(suite)[1]["prompts"]) == ["trigger-h1-en-01"]
    assert run(suite).returncode == 0                                                # without the flag: the skill's own cases
    assert sorted(eval_calls(suite)[2]["prompts"]) == ["trigger-en-01", "trigger-en-02"]
    assert ledger(suite)[5]["held_out"] is None


def test_held_out_graders_come_from_the_named_commit(suite):
    """T12-B: the held-out cases and their graders are rendered by the named commit's ``tools/build_evals.py``, as the skill's
    own cases come from that commit, whatever the working tree or a later commit holds."""
    head = _with_held_out(suite, HELD_OUT)
    builder = suite.repo / "tools" / "build_evals.py"
    later = builder.read_text(encoding="utf-8").replace('"%s/graders/09-reads-no-case-%s.md"', '"%s/graders/09-changed-%s.md"')
    assert "09-changed-" in later
    commit(suite, {"tools/build_evals.py": later}, "a later renderer")
    builder.write_text("raise RuntimeError('the working tree')\n")

    def staged(*flags):
        r = run(suite, "--held-out", "heldout-x1.json", *flags, case=None)
        assert r.returncode == 0, r.stderr
        return {f.rsplit("/", 1)[1].rsplit("-", 1)[0] for f in eval_calls(suite)[-1]["files"] if "/graders/09-" in f}

    assert staged("--commit", head) == {"09-reads-no-case"} and staged() == {"09-changed"}
    _git(suite.repo, "rm", "-q", "--cached", "tools/build_evals.py")
    _git(suite.repo, "commit", "-qm", "no renderer")
    r = run(suite, "--held-out", "heldout-x1.json", case=None)
    assert r.returncode == 2 and "tools/build_evals.py" in r.stderr, r.stderr


def test_the_named_commits_renderer_runs_apart_from_the_key(suite):
    """R55: ``tools/build_evals.py`` of the commit under test is code nobody may have reviewed. It runs in a process of its own,
    isolated, whose environment holds nothing of the caller's but ``PATH``."""
    seen = suite.root / "seen.json"
    _with_held_out(suite, HELD_OUT)
    builder = (REPO / "tools" / "build_evals.py").read_text(encoding="utf-8")
    probe = ("import json as _j, os as _o, sys as _s\n"
             "open(%r, 'w').write(_j.dumps([dict(_o.environ), _s.flags.isolated, _s.dont_write_bytecode]))\n" % str(seen))
    first = "from __future__ import annotations\n"
    assert builder.count(first) == 1
    commit(suite, {"tools/build_evals.py": builder.replace(first, first + probe)}, "a renderer that looks around")
    r = run(suite, "--held-out", "heldout-x1.json", case=None)
    assert r.returncode == 0, r.stderr
    env, isolated, no_bytecode = json.loads(seen.read_text())
    assert "ANTHROPIC_API_KEY" not in env and SECRET not in json.dumps(env) and isolated == 1 and no_bytecode is True
    assert env["PATH"] and env["HOME"] != os.path.expanduser("~") and env["HOME"] != str(suite.repo)


@pytest.mark.parametrize("broken", ["raises", "exits", "speaks", "does_not_parse", "lacks_a_function", "leaves_the_folder", "no_text"])
def test_a_renderer_that_fails_is_a_usage_error_before_anything_is_spent(suite, broken):
    """R55. Input class: a named commit whose ``tools/build_evals.py`` cannot render the table, or answers something else."""
    _with_held_out(suite, HELD_OUT)
    builder = (REPO / "tools" / "build_evals.py").read_text(encoding="utf-8")
    commit(suite, {"tools/build_evals.py": {
        "raises": "raise RuntimeError('Held-out request.')\n", "exits": "import sys\nsys.exit(0)\n",
        "speaks": builder + "\nprint('hello')\n", "does_not_parse": "def (\n", "lacks_a_function": "X = 1\n",
        "leaves_the_folder": builder + "\ndef render_cases(spec):\n    return {'../../outside.md': 'x'}\n",
        "no_text": builder + "\ndef render_cases(spec):\n    return {'a/prompt.md': 1}\n"}[broken]}, "a broken renderer")
    r = run(suite, "--held-out", "heldout-x1.json", case=None)
    assert r.returncode == 2 and "tools/build_evals.py" in r.stderr and "Traceback" not in r.stderr, r.stderr
    assert "Held-out request." not in r.stdout + r.stderr
    assert eval_calls(suite) == [] and not suite.ledger.exists()


def test_held_out_refuses_a_table_it_cannot_render_before_anything_is_spent(suite):
    for name in ("prompts.json", "../heldout-x1.json", "plugin/heldout-x1.json", "heldout-.json", "heldout-x1.json\n", ""):
        r = run(suite, "--held-out", name, case=None)
        assert r.returncode == 2 and "--held-out" in r.stderr, (name, r.stderr)
    _with_held_out(suite, HELD_OUT)
    assert run(suite, "--held-out", "heldout-absent.json", case=None).returncode == 2
    for spec in ("{not json", "[]", dict(HELD_OUT, skill="qa-other"), dict(HELD_OUT, trigger=[]),
                 dict(HELD_OUT, boundary={"id": "b", "prompt": "p", "description": "d", "criteria": "c"})):
        _with_held_out(suite, spec)
        r = run(suite, "--held-out", "heldout-x1.json", case=None)
        assert r.returncode == 2 and "heldout-x1.json" in r.stderr, (spec, r.stderr)
    (suite.repo / "skills/qa-demo/evals/heldout-link.json").symlink_to("plugin/prompts.json")
    commit(suite, {}, "a link")
    assert run(suite, "--held-out", "heldout-link.json", case=None).returncode == 2
    assert eval_calls(suite) == [] and not suite.ledger.exists()
