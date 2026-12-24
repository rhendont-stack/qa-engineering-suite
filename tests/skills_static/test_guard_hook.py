"""L0 tests for the qa-command-guard plugin's PreToolUse hook (plugins/qa-command-guard/scripts/guard_hook.py).

The hook routes Bash commands through the kernel's own guard while a QA workspace is active. The guard's rules are
exercised by ``tests/corpus/guard/cases.json``; these tests check how the hook maps the guard's answer to a hook decision,
when it stays silent and what it does with input it cannot read.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys
import time

import pytest

from helpers import CORPUS, REPO

PLUGIN = REPO / "plugins" / "qa-command-guard"
HOOK = PLUGIN / "scripts" / "guard_hook.py"
CASES = [c for c in json.loads((CORPUS / "guard" / "cases.json").read_text(encoding="utf-8")) if c["shell"]]
JOINED = [c for c in CASES if c["expect"] == "deny"]


def load_hook():
    """The hook as a module of this process, whose ``qa`` is the shared kernel ``conftest`` imported: it shows what the hook
    does with the guard's answer, not which kernel it ships with. The path entry its import adds is taken off again."""
    spec = importlib.util.spec_from_file_location("guard_hook_under_test", str(HOOK))
    module = importlib.util.module_from_spec(spec)
    before = list(sys.path)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = before
    return module


@pytest.fixture
def hook():
    return load_hook()


def payload(command, cwd, tool="Bash"):
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command}, "cwd": str(cwd)}


def decision(out):
    """(permissionDecision, reason) of a hook output, with the envelope checked."""
    body = out["hookSpecificOutput"]
    assert set(out) == {"hookSpecificOutput"} and body["hookEventName"] == "PreToolUse"
    return body["permissionDecision"], body["permissionDecisionReason"]


def run_hook(stdin_text, cwd):
    r = subprocess.run([sys.executable, "-I", str(HOOK)], input=stdin_text, capture_output=True, text=True, cwd=str(cwd), timeout=60)
    return r.returncode, r.stdout, r.stderr


def grant_or_silence(out):
    """What a guard ``allow`` may become: no decision, or an ``ask`` for a grant. The hook declares static-analysis, so an
    allow that rests on the corpus row's declared activity is a grant here. An ``ask`` that could not check is neither."""
    if out is None:
        return True
    verdict, reason = decision(out)
    return verdict == "ask" and "could not check" not in reason


def test_guard_corpus_allow_cases_never_pass_on_could_not_check(hook, ws, monkeypatch):
    """5a-L78: a hook that could check nothing answers ``ask`` to every command, and must fail every allow row."""
    allowed = [c for c in CASES if c["expect"] == "allow"]
    assert allowed
    assert [c["id"] for c in allowed if not grant_or_silence(hook.decide(payload(c["command"], ws.root)))] == []

    def broken(*args, **kwargs):
        raise RuntimeError("no answer")

    monkeypatch.setattr(hook.guard, "classify", broken)
    assert [c["id"] for c in allowed if grant_or_silence(hook.decide(payload(c["command"], ws.root)))] == []


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_hook_denies_and_asks_from_the_guard_corpus(hook, ws, case):
    out = hook.decide(payload(case["command"], ws.root))
    if case["expect"] == "deny":
        verdict, reason = decision(out)
        assert verdict == "deny" and reason.startswith("qa-command-guard: %s: " % case["rule_id"])
    elif case["expect"] == "require_grant":
        verdict, reason = decision(out)
        assert verdict == "ask"
        for activity in case["adds"]:
            assert activity in reason
    else:
        assert grant_or_silence(out), out


def test_hook_declares_the_least_activity(hook, ws):
    assert decision(hook.decide(payload("pytest -q", ws.root)))[0] == "ask"          # running project code is a grant above static-analysis
    assert "test-execution-local" in decision(hook.decide(payload("pytest -q", ws.root)))[1]
    assert hook.decide(payload("git status", ws.root)) is None                      # a read-only tool stays with the host's own flow


def test_hook_is_inactive_without_a_workspace(hook, tmp_path):
    denied = JOINED[0]["command"]
    assert hook.find_workspace(tmp_path) is None
    assert hook.decide(payload(denied, tmp_path)) is None
    code, out, _ = run_hook(json.dumps(payload(denied, tmp_path)), tmp_path)
    assert (code, out) == (0, "")


def test_hook_finds_the_nearest_workspace_from_a_subdirectory(hook, ws):
    inner = ws.root / "a" / "b"
    inner.mkdir(parents=True)
    found = hook.find_workspace(inner)
    assert found is not None and found.root == ws.root and found.qa_dir == ws.qa_dir
    assert decision(hook.decide(payload(JOINED[0]["command"], inner)))[0] == "deny"


def test_hook_runs_as_the_plugin_runs_it(ws):
    denied = JOINED[0]
    code, out, err = run_hook(json.dumps(payload(denied["command"], ws.root)), ws.root)
    assert code == 0 and err == ""
    verdict, reason = decision(json.loads(out))
    assert verdict == "deny" and "qa-command-guard: %s" % denied["rule_id"] in reason


def test_hook_ignores_other_tools(hook, ws):
    assert hook.decide(payload(JOINED[0]["command"], ws.root, tool="Read")) is None
    assert hook.decide({"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"file_path": "x"}, "cwd": str(ws.root)}) is None


def test_hook_unreadable_input_asks(hook, ws):
    def asks(out):
        verdict, reason = decision(out)
        assert verdict == "ask" and reason.startswith("qa-command-guard could not check this command: ")

    asks(hook.decide(payload(["pytest", "-q"], ws.root)))                    # a list, not a string
    asks(hook.decide(payload("x" * (hook.MAX_COMMAND_BYTES + 1), ws.root)))  # one byte over the limit
    asks(hook.decide({"tool_name": "Bash", "tool_input": {}, "cwd": str(ws.root)}))
    asks(hook.decide({"tool_name": "Bash", "tool_input": "pytest", "cwd": str(ws.root)}))
    asks(hook.decide(["not", "an", "object"]))
    asks(hook.decide({"tool_input": {"command": "ls"}, "cwd": str(ws.root)}))             # no tool name
    for name in (None, 7, ["Bash"], {"Bash": 1}):                                         # a tool name that is not a string
        asks(hook.decide({"tool_name": name, "tool_input": {"command": "ls"}, "cwd": str(ws.root)}))
    assert hook.decide({"tool_name": "bash", "tool_input": {"command": "ls"}, "cwd": str(ws.root)}) is None  # a string that is not Bash
    assert hook.decide(payload("# " + "x" * (hook.MAX_COMMAND_BYTES - 2), ws.root)) is None   # exactly the limit is read
    assert hook.decide(payload("# " + "é" * ((hook.MAX_COMMAND_BYTES - 2) // 2), ws.root)) is None          # the limit counts bytes
    asks(hook.decide(payload("# " + "é" * ((hook.MAX_COMMAND_BYTES - 2) // 2 + 1), ws.root)))
    for text in ("not json", "", "[1]", '{"tool_name": "Bash"', "\x00"):
        out = io.StringIO()
        assert hook.main(io.StringIO(text), out) == 0
        asks(json.loads(out.getvalue()))
    out = io.StringIO()
    assert hook.main(io.StringIO(json.dumps(payload("pytest -q", ws.root, tool="Read"))), out) == 0 and out.getvalue() == ""


def test_hook_reads_its_input_as_exact_utf8_bytes(hook, ws):
    def ask_for(raw):
        source = io.TextIOWrapper(io.BytesIO(raw), encoding="latin-1")   # .buffer holds the bytes as sent
        out = io.StringIO()
        assert hook.main(source, out) == 0
        return decision(json.loads(out.getvalue()))

    good = json.dumps(payload("ls", ws.root)).encode()
    verdict, reason = ask_for(good + b" " * hook.MAX_INPUT_BYTES)
    assert verdict == "ask" and "InputTooLarge" in reason and str(hook.MAX_INPUT_BYTES) in reason
    assert ask_for(b'{"tool_name": "Bash", "x": "\xff\xfe"}')[0] == "ask"      # not UTF-8
    big = json.dumps(payload("ls", ws.root)).encode()
    assert len(big) <= hook.MAX_INPUT_BYTES
    out = io.StringIO()
    assert hook.main(io.TextIOWrapper(io.BytesIO(big), encoding="utf-8"), out) == 0 and out.getvalue() == ""


def test_hook_asks_when_the_check_outlasts_its_deadline(hook, ws, monkeypatch):
    import signal

    if not hasattr(signal, "SIGALRM"):
        pytest.skip("no SIGALRM here: the size cap alone applies")

    def slow(*args, **kwargs):
        while True:   # busy, as the guard is on a command it takes long over
            pass

    monkeypatch.setattr(hook.guard, "classify", slow)
    monkeypatch.setattr(hook, "DEADLINE_S", 0.3)
    before = signal.getsignal(signal.SIGALRM)
    out = io.StringIO()
    start = time.monotonic()
    assert hook.main(io.StringIO(json.dumps(payload("pytest -q", ws.root))), out) == 0
    took = time.monotonic() - start
    assert decision(json.loads(out.getvalue())) == ("ask", "qa-command-guard could not check this command: deadline")
    assert took < 0.3 + 2.0, took
    assert signal.getsignal(signal.SIGALRM) == before and signal.getitimer(signal.ITIMER_REAL)[0] == 0   # timer cleared, handler restored
    monkeypatch.undo()
    assert hook.decide(payload("git status", ws.root)) is None   # and the next call is unaffected


@pytest.mark.parametrize("shape", ["and-chain", "semicolons", "pipes", "newlines", "one-long-argument"])
def test_hook_answers_a_cap_sized_command_inside_its_deadline(hook, ws, shape):
    unit, joiner = {"and-chain": ("ls a", " && "), "semicolons": ("ls a", "; "), "pipes": ("ls a", " | "),
                    "newlines": ("ls a", "\n"), "one-long-argument": ("ls " + "a" * 400, " ")}[shape]
    command = joiner.join([unit] * ((hook.MAX_COMMAND_BYTES - 8) // (len(unit) + len(joiner))))
    assert hook.MAX_COMMAND_BYTES - 64 < len(command.encode()) <= hook.MAX_COMMAND_BYTES
    start = time.monotonic()
    code, out, err = run_hook(json.dumps(payload(command, ws.root)), ws.root)
    took = time.monotonic() - start   # measured in this run, on this image
    assert code == 0 and err == "" and took < hook.DEADLINE_S, took
    if out:
        assert decision(json.loads(out))[0] in ("ask", "deny")


def test_hook_over_the_cap_asks_at_once(hook, ws):
    command = "ls a; " * (hook.MAX_COMMAND_BYTES // 6 + 1)
    assert len(command.encode()) > hook.MAX_COMMAND_BYTES
    start = time.monotonic()
    code, out, _ = run_hook(json.dumps(payload(command, ws.root)), ws.root)
    took = time.monotonic() - start
    verdict, reason = decision(json.loads(out))
    assert code == 0 and verdict == "ask" and str(len(command.encode())) in reason and took < 2.0, (reason, took)


def test_hook_unreadable_config_asks(hook, ws):
    ws.path("config.json").write_text("{not json")
    verdict, reason = decision(hook.decide(payload("pytest -q", ws.root)))
    assert verdict == "ask" and reason.startswith("qa-command-guard could not check this command: ")


def test_hook_never_exits_nonzero(hook, ws, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(hook.guard, "classify", broken)
    out = io.StringIO()
    assert hook.main(io.StringIO(json.dumps(payload("pytest -q", ws.root))), out) == 0
    assert decision(json.loads(out.getvalue())) == ("ask", "qa-command-guard could not check this command: RuntimeError")


def test_hook_never_exits_nonzero_on_a_closed_stdin(hook):
    class Broken:
        def read(self, *args):
            raise OSError("closed")

    out = io.StringIO()
    assert hook.main(Broken(), out) == 0
    assert decision(json.loads(out.getvalue()))[0] == "ask"


@pytest.fixture
def launcher(ws):
    return _shipped_skill(ws.root) / "qa.py"   # the pass-through holds only for the shipped launcher and kernel (FND-040)


def test_hook_launcher_passthrough_needs_a_plain_launcher_call(hook, ws, launcher):
    plain = "python3 %s run --shell -- pytest -q" % shlex.quote(str(launcher))
    assert hook.decide(payload(plain, ws.root)) is None
    assert hook.decide(payload("python %s guard check -- pytest" % shlex.quote(str(launcher)), ws.root)) is None
    assert hook.launcher_call(plain, ws.root)
    joined = JOINED[0]
    joins = {"semicolon": "%s; %s", "and": "%s && %s", "pipe": "%s | %s", "newline": "%s\n%s", "background": "%s & %s",
             "or": "%s || %s"}
    for name, template in joins.items():
        command = template % (plain, joined["command"])
        assert not hook.launcher_call(command, ws.root), name
        verdict, reason = decision(hook.decide(payload(command, ws.root)))
        assert verdict == "deny" and joined["rule_id"] in reason, name
    wrapped = "%s $(%s)" % (plain, joined["command"])
    assert not hook.launcher_call(wrapped, ws.root)
    assert decision(hook.decide(payload(wrapped, ws.root)))[0] == "deny"
    path = shlex.quote(str(launcher))
    expanding = {"pattern-star": "python3 %s run" % path.replace("qa.py", "q*.py"),
                 "pattern-question": "python3 %s run" % path.replace("qa.py", "q?.py"),
                 "pattern-bracket": "python3 %s run" % path.replace("qa.py", "q[a].py"),
                 "brace": "python3 %s run" % path.replace("qa.py", "q{a,b}.py"),
                 "tilde": "python3 ~/scripts/qa.py run", "history-bang": "%s !" % plain,
                 "comment-hash": "%s # note" % plain, "closing-bracket": "%s ]" % plain, "closing-brace": "%s }" % plain}
    for name, command in expanding.items():
        assert not hook.launcher_call(command, ws.root), name
    for command in ("%s `%s`" % (plain, joined["command"]), "%s > out" % plain, "%s < in" % plain, "%s (x)" % plain,
                    "%s $X" % plain):
        assert not hook.launcher_call(command, ws.root), command


def test_hook_launcher_passthrough_needs_the_kernel_beside_the_launcher(hook, ws, launcher, tmp_path):
    kept = (launcher.parent / "_kernel" / "qa" / "guard.py").read_bytes()
    (launcher.parent / "_kernel" / "qa" / "guard.py").unlink()
    assert not hook.launcher_call("python3 %s run -- pytest" % shlex.quote(str(launcher)), ws.root)
    other = launcher.parent / "other.py"
    other.write_text("")
    (launcher.parent / "_kernel" / "qa" / "guard.py").write_bytes(kept)
    path = shlex.quote(str(launcher))
    for command in ("python3 %s run" % shlex.quote(str(other)), "python3 -c 'import sys'", "python3 -I %s run" % path,
                    "sh %s run" % path, "python3.12 %s run" % path, "FOO=1 python3 %s run" % path, "python3", "",
                    "python3 'unclosed"):
        assert not hook.launcher_call(command, ws.root), command
    other.unlink()   # a module the skills do not ship, beside the launcher, would itself stop the pass-through (I1)
    assert hook.launcher_call("python3 %s run" % shlex.quote(str(launcher.relative_to(ws.root))), ws.root)   # a relative path reads against cwd


def test_vendored_kernel_is_the_one_the_hook_imports(tmp_path):
    """5a-L80: in a process of its own, started as the plugin starts it (``-I``), every kernel module the hook loads and the
    policies it reads come from the ``_kernel/`` beside it, whatever PYTHONPATH and the working directory offer."""
    kernel = PLUGIN / "scripts" / "_kernel"
    assert (kernel / "MANIFEST.sha256").is_file()
    assert not (PLUGIN / "scripts" / "qa.py").exists() and not (kernel / "qa.py").exists()
    (tmp_path / "qa").mkdir()
    (tmp_path / "qa" / "__init__.py").write_text("raise RuntimeError('another qa package')\n")
    code = ("import json, runpy, sys; runpy.run_path(sys.argv[1], run_name='hook'); import qa; "
            "print(json.dumps([str(qa.resource_dir('policies')), {n: m.__file__ for n, m in sys.modules.items() "
            "if n.split('.')[0] == 'qa'}]))")
    r = subprocess.run([sys.executable, "-I", "-c", code, str(HOOK)], capture_output=True, text=True, timeout=60, cwd=str(tmp_path),
                       env=dict(os.environ, PYTHONPATH=str(tmp_path)))
    assert r.returncode == 0, r.stderr
    policies, files = json.loads(r.stdout)
    assert {"qa", "qa.config", "qa.guard", "qa.integrity", "qa.workspace"} <= set(files)
    assert [n for n, path in sorted(files.items()) if not os.path.realpath(path).startswith(os.path.realpath(str(kernel)) + os.sep)] == []
    assert os.path.realpath(policies) == os.path.realpath(str(kernel / "policies"))
    before = list(sys.path)
    load_hook()
    assert sys.path == before


def test_hooks_json_has_the_documented_shape():
    doc = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    assert set(doc) == {"description", "hooks"} and doc["description"].strip()
    assert list(doc["hooks"]) == ["PreToolUse"] and len(doc["hooks"]["PreToolUse"]) == 1
    group = doc["hooks"]["PreToolUse"][0]
    assert group["matcher"] == "Bash" and len(group["hooks"]) == 1
    assert group["hooks"][0] == {"type": "command", "command": 'python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/guard_hook.py"',
                                 "timeout": 10}


def test_hook_without_its_vendored_kernel_asks(ws, tmp_path):
    """Rule: when the hook cannot import its vendored kernel it still answers, with one ``ask`` that names the import failure
    (guard_hook.py, the import block and ``_decide``). Input class: a Bash call in a QA workspace, the hook copied to a place
    that has no ``_kernel/`` beside it."""
    bare = tmp_path / "bare-plugin"
    bare.mkdir()
    (bare / "guard_hook.py").write_bytes(HOOK.read_bytes())
    assert not (bare / "_kernel").exists()
    r = subprocess.run([sys.executable, "-I", str(bare / "guard_hook.py")], input=json.dumps(payload("pytest -q", ws.root)),
                       capture_output=True, text=True, cwd=str(ws.root), timeout=60)
    assert r.returncode == 0 and r.stderr == ""
    lines = r.stdout.splitlines()
    assert len(lines) == 1
    verdict, reason = decision(json.loads(lines[0]))
    assert verdict == "ask" and reason == "qa-command-guard could not check this command: ModuleNotFoundError"


# --------------------------------------------------------------------------- milestone 6b (Task 8)

def _shipped_skill(root):
    """A skill's scripts/ as the suite ships it: the launcher and the vendored kernel, byte for byte."""
    import shutil
    scripts = root / "skills" / "qa-shipped" / "scripts"
    scripts.mkdir(parents=True)
    shutil.copyfile(str(REPO / "shared" / "launcher" / "qa.py"), str(scripts / "qa.py"))
    shutil.copytree(str(PLUGIN / "scripts" / "_kernel"), str(scripts / "_kernel"),   # as vendor_kernel writes it: never compiled
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))   # code, whatever a local run left in the source (R30)
    return scripts


def test_hook_passes_through_only_the_shipped_launcher(hook, ws, monkeypatch):
    """FND-040 / R17. Rule: the launcher pass-through (guard_hook.py, ``launcher_call``) holds for a call by identity, not by
    shape: the file's bytes match the launcher hash shipped beside the hook, and the ``_kernel/`` beside it carries the
    hook's own manifest and verifies against it. Input class: a launcher-shaped path inside the project tree whose launcher
    or kernel is not the shipped one; such a call goes to the guard like any other command."""
    scripts = _shipped_skill(ws.root)
    launcher = scripts / "qa.py"
    call = "python3 %s run -- pytest -q" % shlex.quote(str(launcher))
    assert hook.launcher_call(call, ws.root)
    assert hook.launcher_call("python3 %s run" % shlex.quote(str(launcher.relative_to(ws.root))), ws.root)

    original = launcher.read_bytes()
    launcher.write_bytes(original + b"\n")                 # a launcher that differs by one byte
    assert not hook.launcher_call(call, ws.root)
    seen = []
    real = hook.guard.classify
    monkeypatch.setattr(hook.guard, "classify", lambda *a, **k: seen.append(a[0]) or real(*a, **k))
    hook.decide(payload(call, ws.root))
    assert seen == [call]                                  # it went to the guard
    launcher.write_bytes(original)

    module = scripts / "_kernel" / "qa" / "ids.py"
    kept = module.read_bytes()
    module.write_bytes(kept + b"\n")                       # a kernel that no longer matches its manifest
    assert not hook.launcher_call(call, ws.root)
    from qa import integrity
    integrity.write_manifest(scripts / "_kernel")          # ... nor a manifest rewritten to match it
    assert not hook.launcher_call(call, ws.root)
    module.write_bytes(kept)
    integrity.write_manifest(scripts / "_kernel")
    assert hook.launcher_call(call, ws.root)

    cache = scripts / "_kernel" / "qa" / "__pycache__"
    cache.mkdir()
    (cache / "ids.cpython-39.pyc").write_bytes(b"")        # compiled code the manifest does not cover
    assert not hook.launcher_call(call, ws.root)
    import shutil
    shutil.rmtree(str(cache))

    monkeypatch.setattr(hook, "SHIPPED_LAUNCHER", None)    # no launcher hash beside the hook: nothing passes through
    assert not hook.launcher_call(call, ws.root)


# --------------------------------------------------------------------------- milestone 6b (Task 8, fix round 1)

def _with_helpers(root, skill="qa-codebase-intelligence"):
    """A shipped skill's scripts/: the launcher, the kernel, and that skill's own helper scripts, byte for byte."""
    import shutil
    scripts = _shipped_skill(root)
    for path in sorted((REPO / "skills" / skill / "scripts").glob("*.py")):
        if path.name != "qa.py":
            shutil.copyfile(str(path), str(scripts / path.name))
    return scripts


def test_hook_identity_covers_every_path_the_launcher_call_can_load(hook, ws):
    """Fix round 1, I1 (R17). Rule: the pass-through holds only when everything a launcher call can load is the shipped set
    (guard_hook.py, ``shipped_launcher``). Input classes: an importable file beside the launcher that the skills do not ship,
    or a shipped helper name with other bytes (the interpreter searches that directory first); a directory or a link beside
    it; and an entry under ``_kernel/`` that is not a directory or a regular file (the manifest check skips those)."""
    import shutil
    scripts = _with_helpers(ws.root)
    call = "python3 %s run -- pytest -q" % shlex.quote(str(scripts / "qa.py"))
    assert hook.launcher_call(call, ws.root)                      # the shipped helpers may sit beside it
    (scripts / "NOTES.txt").write_text("a note")                  # a file no import can load
    assert hook.launcher_call(call, ws.root)

    def refused_while(make, undo):
        make()
        try:
            assert not hook.launcher_call(call, ws.root), make.__doc__
        finally:
            undo()
        assert hook.launcher_call(call, ws.root), make.__doc__

    extra = scripts / "fixture_module.py"
    refused_while(lambda: extra.write_text("x = 1\n"), extra.unlink)
    compiled = scripts / "fixture_module.cpython-39-x86_64-linux-gnu.so"
    refused_while(lambda: compiled.write_bytes(b"\x7fELF"), compiled.unlink)
    helper = scripts / "_repo.py"
    kept = helper.read_bytes()
    refused_while(lambda: helper.write_bytes(kept + b"\n"), lambda: helper.write_bytes(kept))
    cache = scripts / "__pycache__"
    refused_while(cache.mkdir, cache.rmdir)
    package = scripts / "fixture_package"
    refused_while(package.mkdir, package.rmdir)
    link = scripts / "fixture_link.py"
    refused_while(lambda: os.symlink(str(helper), str(link)), link.unlink)

    kernel = scripts / "_kernel"
    dir_link = kernel / "qa" / "fixture_dir"
    refused_while(lambda: os.symlink(str(kernel / "schemas"), str(dir_link)), dir_link.unlink)
    file_link = kernel / "fixture_file.py"
    refused_while(lambda: os.symlink(str(kernel / "qa" / "ids.py"), str(file_link)), file_link.unlink)
    if hasattr(os, "mkfifo"):
        fifo = kernel / "qa" / "fixture_fifo"
        refused_while(lambda: os.mkfifo(str(fifo)), fifo.unlink)
    shutil.rmtree(str(scripts / "_kernel" / "qa" / "__pycache__"), ignore_errors=True)
    assert hook.launcher_call(call, ws.root)


HELPER_SKILLS = sorted(p.parent.parent.name for p in (REPO / "skills").glob("*/scripts/*.py")
                       if p.name != "qa.py" and "_kernel" not in p.parts)


@pytest.mark.parametrize("skill", sorted(set(HELPER_SKILLS)))
def test_helpers_leave_no_compiled_code_so_the_launcher_still_passes(hook, ws, tmp_path, skill):
    """Fix round 1, I2: a helper script that loads the vendored kernel or a sibling writes no bytecode, beside it or in
    ``_kernel/``, so the launcher of that skill still passes through after any helper has run. Each helper runs as a skill
    runs it (``python3 <skill-dir>/scripts/<name>``, bytecode writes not turned off from outside); ``--help`` is enough,
    since the loads happen before the arguments are read."""
    scripts = _with_helpers(ws.root, skill)
    work = tmp_path / "cwd"
    work.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")}
    env["HOME"] = str(work)
    for helper in sorted(p for p in scripts.glob("*.py") if p.name != "qa.py"):
        subprocess.run([sys.executable, str(helper), "--help"], cwd=str(work), env=env, capture_output=True, timeout=60,
                       stdin=subprocess.DEVNULL)
        compiled = [str(p.relative_to(scripts)) for p in scripts.rglob("*") if p.name == "__pycache__" or p.suffix == ".pyc"]
        assert compiled == [], (helper.name, compiled)
    assert hook.launcher_call("python3 %s run -- pytest -q" % shlex.quote(str(scripts / "qa.py")), ws.root)


LOADS_LOCAL_CODE = re.compile(r"^\s*(?:sys\.path\.insert|.*spec_from_file_location|(?:from|import) (?:qa|_[A-Za-z]\w*|git_hotspots|"
                              r"import_graph|inventory_tests|static_ui_scan|unicode_scan)\b)", re.M)


def test_every_helper_turns_off_bytecode_before_it_loads_local_code():
    """Fix round 1, I2: every helper script that loads the vendored kernel or a sibling sets ``sys.dont_write_bytecode``
    before the first such load, so no run leaves compiled code beside the launcher or in ``_kernel/``."""
    problems = []
    for path in sorted((REPO / "skills").glob("*/scripts/*.py")):
        if path.name == "qa.py":
            continue
        text = path.read_text(encoding="utf-8")
        load = LOADS_LOCAL_CODE.search(text)
        if load is None:
            continue
        flag = text.find("sys.dont_write_bytecode = True")
        if flag < 0 or flag > load.start():
            problems.append("%s: loads local code at %r before turning bytecode off" % (path.relative_to(REPO), load.group(0).strip()))
    assert problems == []


def test_the_test_session_writes_no_compiled_code():
    """R30: tests/conftest.py turns bytecode writes off before it imports anything that could load a vendored kernel or a
    helper, and fails the session when it leaves compiled code in a shipped tree; so one pytest process over the whole
    suite (as CI runs it) leaves the hook's pass-through as a fresh install has it."""
    text = (REPO / "tests" / "conftest.py").read_text(encoding="utf-8")
    flag = text.find("\nsys.dont_write_bytecode = True\n")
    assert 0 < flag < text.find("\nimport pytest") and flag < text.find("\nfrom helpers import")
    assert "def pytest_sessionfinish" in text and "session.exitstatus = 1" in text
    assert sys.dont_write_bytecode is True
