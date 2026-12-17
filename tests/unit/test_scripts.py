"""`qa script run`: the suite's own static scripts, run through the kernel's execution path and recorded (deviation 110)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys

import pytest

from helpers import KERNEL, LAUNCHER, REPO, base
from qa import execution, findings, resource_dir, scripts, state
from qa.errors import QaError

FRONTEND = ("--role", "verifier", "--skill", "qa-frontend")
SECURITY = ("--role", "auditor", "--skill", "qa-security")
SCAN = "static_ui_scan.py"
OUT = ".qa/work/frontend/static-ui.sarif"
CACHED = "pycache_prefix=" + scripts.CACHE_TOKEN  # the composed argv's cache option; the run's own directory replaces the token


def sha256(path):
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def policy_entry(skill, name):
    doc = json.loads((resource_dir("policies") / "static-scripts.json").read_text(encoding="utf-8"))
    return next(e for e in doc["scripts"] if (e["skill"], e["name"]) == (skill, name))


def copied_scripts(target, skill):
    """``skill``'s shipped scripts, every file the policy pins for it, copied to ``target``."""
    target.mkdir(parents=True)
    doc = json.loads((resource_dir("policies") / "static-scripts.json").read_text(encoding="utf-8"))
    for name in sorted({f for e in doc["scripts"] if e["skill"] == skill for f in e["files"]}):
        shutil.copy(str(REPO / "skills" / skill / "scripts" / name), str(target / name))
    return target


def installed(tmp_path, skill):
    """``skill`` as it is installed: its launcher at <skill>/scripts/qa.py, the kernel beside it, its pinned scripts."""
    folder = copied_scripts(tmp_path / "installed" / skill / "scripts", skill)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(str(KERNEL / "qa"), str(folder / "_kernel" / "qa"), ignore=ignore)
    for kind in ("schemas", "policies", "templates"):
        shutil.copytree(str(REPO / "shared" / kind), str(folder / "_kernel" / kind), ignore=ignore)
    shutil.copy(str(LAUNCHER), str(folder / "qa.py"))
    return folder / "qa.py"


def launch(launcher, ws, *args):
    done = subprocess.run([sys.executable, str(launcher), "--workspace", str(ws.root), *args], capture_output=True, timeout=120)
    return done.returncode, json.loads(done.stdout)


def nothing_recorded(ws):
    st = state.load(ws)
    return st["executions"] == {} and st["blocked_commands"] == [] and list(ws.path("evidence").iterdir()) == []


def frontend_page(ws):
    (ws.root / "site").mkdir()
    (ws.root / "site" / "index.html").write_text('<html><body><img src="a.png"></body></html>\n', encoding="utf-8")


# --------------------------------------------------------------------------- the record


def test_script_run_records_a_host_static_analysis_execution(ws, qa_cli, actor, tmp_path):
    frontend_page(ws)
    code, out = qa_cli(*FRONTEND, "script", "run", SCAN, "--", "--root", "site", "--out", OUT)
    assert (code, out["status"], out["command"]) == (0, "passed", "script run"), out
    record = state.load(ws)["executions"][out["execution"]]
    shipped = REPO / "skills" / "qa-frontend" / "scripts" / SCAN
    assert record["command"] == {"argv": [record["command"]["argv"][0], "-I", "-X", CACHED, str(shipped), "--root", "site", "--out", OUT],
                                 "shell": False, "cwd": "."}
    assert (record["activity"], record["isolation"], record["authorization"]) == ("static-analysis", "host", "default:static-analysis")
    assert record["authorizations"] == [{"activity": "static-analysis", "environment": "local", "authorization": "default:static-analysis"}]
    assert record["actor"]["skill"] == "qa-frontend"
    assert record["suite_script"] == {"skill": "qa-frontend", "name": SCAN, "files": {SCAN: sha256(shipped)}}
    assert record["suite_script"]["files"] == policy_entry("qa-frontend", SCAN)["files"]
    # what the script wrote is where it said, and its printed summary is the run's stdout.log
    printed = json.loads((ws.root / out["evidence"] / "stdout.log").read_text(encoding="utf-8"))
    assert printed["ok"] is True and printed["by_rule"] == {"img-without-alt": 1} and (ws.root / OUT).is_file()
    command = json.loads((ws.root / out["evidence"] / "command.json").read_text(encoding="utf-8"))
    assert command["suite_script"] == record["suite_script"]
    # a finding citing the run, or a file of its evidence, stays suspected: the script read source text
    st = state.load(ws)
    stored = next(iter(record["evidence_manifest"]["ids"].values()))
    for cited in (out["execution"], stored):
        confirmed = base(verification_status="confirmed", impact="i", recommendation="r", evidence=[cited])
        assert any("confirmed finding must cite" in p for p in findings.validate_new(st, confirmed))
        assert findings.validate_new(st, base(evidence=[cited])) == []
    # the installed layout runs the copy beside its own launcher, and records the same pin
    launcher = installed(tmp_path, "qa-frontend")
    code, out = launch(launcher, ws, *FRONTEND, "script", "run", SCAN, "--", "--root", "site")
    assert (code, out["status"]) == (0, "passed"), out
    record = state.load(ws)["executions"][out["execution"]]
    assert record["command"]["argv"][1:5] == ["-I", "-X", CACHED, str(launcher.parent / SCAN)]
    assert record["suite_script"]["files"] == {SCAN: sha256(shipped)}


# --------------------------------------------------------------------------- refusals before anything runs

OUTSIDE_PATHS = [  # whole argument lists; "link" is a directory link in the project to a directory outside it
    ("--root", "{outside}"), ("--root", ".."), ("--root=..",), ("--ro", ".."), ("--root", "link"), ("--root", "site/../../.."),
]
OUTSIDE_OUTS = [  # each after --root site; ".qa/work/linked" is a directory link to the same outside directory
    ("--out", "report.sarif"), ("--out", ".qa/work/../config.json"), ("--out=.qa/evidence/x.sarif",), ("--out", ".qa/work"),
    ("--out", "{outside}/x.sarif"), ("--ou", "src.sarif"), ("--out", ".qa/work/linked/x.sarif"),
]


def test_script_run_refuses_a_changed_script_and_paths_outside_the_workspace(ws, qa_cli, actor, tmp_path, monkeypatch):
    frontend_page(ws)
    outside = tmp_path / "outside"
    outside.mkdir()
    (ws.root / "link").symlink_to(outside, target_is_directory=True)
    (ws.path("work") / "linked").symlink_to(outside, target_is_directory=True)
    # a locally edited script: refused, and so is the script that loads it as a sibling
    launcher = installed(tmp_path, "qa-frontend")
    edited = launcher.parent / SCAN
    edited.write_bytes(edited.read_bytes() + b"\n# edited here\n")
    for name, args in ((SCAN, ("--root", "site")), ("wcag_table.py", ())):
        code, out = launch(launcher, ws, *FRONTEND, "script", "run", name, "--", *args)
        assert (code, out["error"]["code"]) == (3, "script_hash_mismatch"), out
        assert out["error"]["details"]["files"] == [SCAN]
    # a path it would read outside the project, or a file it would write outside .qa/work/, links followed
    for cases, before, refusal in ((OUTSIDE_PATHS, (), "script_path_outside_workspace"),
                                   (OUTSIDE_OUTS, ("--root", "site"), "script_output_outside_work")):
        for case in cases:
            args = before + tuple(word.format(outside=outside) for word in case)
            code, out = qa_cli(*FRONTEND, "script", "run", SCAN, "--", *args)
            assert (code, out["error"]["code"]) == (3, refusal), (args, out)
    code, out = qa_cli(*SECURITY, "script", "run", "unicode_scan.py", "--", "--out", ".qa/work/security/u.sarif", str(outside))
    assert (code, out["error"]["code"]) == (3, "script_path_outside_workspace"), out
    code, out = qa_cli(*SECURITY, "script", "run", "unicode_scan.py", "--", "site", "--", "../..")
    assert (code, out["error"]["code"]) == (3, "script_path_outside_workspace"), out
    assert nothing_recorded(ws) and not (outside / "x.sarif").exists()
    # the files hashed again as the last step before the process starts: a change after the check runs nothing
    late = copied_scripts(tmp_path / "late", "qa-frontend")
    monkeypatch.setattr(scripts, "scripts_directory", lambda skill: late if skill == "qa-frontend" else None)
    checked = scripts.check

    def check_then_edit(ws_, script):
        checked(ws_, script)
        (late / SCAN).write_bytes((late / SCAN).read_bytes() + b"\n# edited after the check\n")

    monkeypatch.setattr(scripts, "check", check_then_edit)
    monkeypatch.setattr(execution.runner, "run_process", lambda *a, **k: pytest.fail("the edited script was started"))
    found = scripts.resolve(ws, "qa-frontend", SCAN, ["--root", "site"])
    result = execution.execute(ws, actor, execution.RunRequest(command=list(found.argv), activity="static-analysis",
                                                               suite_script=found))
    assert (result["status"], result["reason"]) == ("blocked", "not_executable")
    assert any(note.startswith("script_hash_mismatch: %s changed after the check" % SCAN) for note in result["limitations"])
    assert [r["status"] for r in state.load(ws)["executions"].values()] == ["blocked"]


def test_script_run_refuses_a_name_the_policy_does_not_list_for_the_skill(ws, qa_cli, actor, tmp_path):
    for name in ("unicode_scan.py", "evil.py", "../qa-security/scripts/unicode_scan.py", "qa.py"):
        code, out = qa_cli(*FRONTEND, "script", "run", name)
        assert (code, out["error"]["code"]) == (3, "unknown_script"), (name, out)
    code, out = qa_cli("--role", "verifier", "script", "run", SCAN)
    assert (code, out["error"]["code"]) == (2, "skill_required")
    code, out = qa_cli("--role", "verifier", "--skill", "qa-demo", "script", "run", SCAN)
    assert (code, out["error"]["code"]) == (3, "unknown_script")
    # an installed launcher runs its own skill's scripts only
    launcher = installed(tmp_path, "qa-frontend")
    code, out = launch(launcher, ws, *SECURITY, "script", "run", "unicode_scan.py")
    assert (code, out["error"]["code"]) == (3, "unknown_script"), out
    # a request that is not exactly what the kernel composes from the policy is refused before anything is recorded
    found = scripts.resolve(ws, "qa-frontend", SCAN, ["--root", "."])
    other = REPO / "skills" / "qa-frontend" / "scripts" / "wcag_table.py"
    forged = [
        (found._replace(name="wcag_table.py"), "unknown_script"),
        (found._replace(argv=found.argv[:4] + [str(other), "--root", "."]), "unknown_script"),
        (found._replace(argv=[sys.executable, "-c", "pass", "-X", CACHED, "--root", "."]), "unknown_script"),
        (found._replace(argv=found.argv[:3] + ["pycache_prefix=" + str(tmp_path)] + found.argv[4:]), "unknown_script"),
        (found._replace(argv=["/bin/echo"] + found.argv[1:]), "unknown_script"),
        (found._replace(files={SCAN: "sha256:" + "0" * 64}), "unknown_script"),
        (found._replace(skill="qa-security"), "unknown_script"),
    ]
    for script, refusal in forged:
        with pytest.raises(QaError) as refused:
            execution.execute(ws, actor, execution.RunRequest(command=list(script.argv), activity="static-analysis",
                                                              suite_script=script))
        assert refused.value.code == refusal, script
    for request in (execution.RunRequest(command=list(found.argv) + ["--out", OUT], activity="static-analysis", suite_script=found),
                    execution.RunRequest(command=list(found.argv), activity="test-execution-local", suite_script=found),
                    execution.RunRequest(command=list(found.argv), activity="static-analysis", suite_script=found,
                                         cwd=ws.root / ".qa"),
                    execution.RunRequest(command=list(found.argv), activity="static-analysis", suite_script=tuple(found))):
        with pytest.raises(QaError) as refused:
            execution.execute(ws, actor, request)
        assert refused.value.code == "invalid_command"
    assert nothing_recorded(ws)


def test_script_run_uses_no_shell_and_an_isolated_interpreter(ws, actor, tmp_path, monkeypatch):
    """-I: no PYTHON* variable, no user site directory and not the script's own directory on the path."""
    frontend_page(ws)
    folder = copied_scripts(tmp_path / "copy", "qa-frontend")
    beside, elsewhere = tmp_path / "loaded-beside", tmp_path / "loaded-from-pythonpath"
    planted = tmp_path / "pythonpath"
    planted.mkdir()
    for directory, marker in ((folder, beside), (planted, elsewhere)):  # static_ui_scan.py imports bisect
        (directory / "bisect.py").write_text("open(%r, 'w').close()\nraise ImportError('planted')\n" % str(marker))
    # without -I either plant is what the script imports
    subprocess.run([sys.executable, str(folder / SCAN), "--help"], capture_output=True, timeout=60)
    subprocess.run([sys.executable, "-c", "import bisect"], capture_output=True, timeout=60, cwd=str(tmp_path),
                   env=dict(os.environ, PYTHONPATH=str(planted)))
    assert beside.exists() and elsewhere.exists()
    beside.unlink()
    elsewhere.unlink()
    monkeypatch.setattr(scripts, "scripts_directory", lambda skill: folder if skill == "qa-frontend" else None)
    started = []
    spawn = execution.runner.run_process

    def recording(command, **kw):
        started.append((list(command), kw["shell"]))
        return spawn(command, **kw)

    monkeypatch.setattr(execution.runner, "run_process", recording)
    found = scripts.resolve(ws, "qa-frontend", SCAN, ["--root", "site", "--out", OUT])
    assert found.argv == [sys.executable, "-I", "-X", CACHED, str(folder / SCAN), "--root", "site", "--out", OUT]
    result = execution.execute(ws, actor, execution.RunRequest(command=list(found.argv), activity="static-analysis",
                                                               suite_script=found),
                               environ=dict(os.environ, PYTHONPATH=str(planted)))
    assert result["status"] == "passed", result
    [(command, shell)] = started  # the composed argv, with the run's own cache directory in place of the token
    assert shell is False and command[:3] + command[4:] == found.argv[:3] + found.argv[4:]
    assert command[3] != CACHED and command[3].startswith("pycache_prefix=")
    assert not beside.exists() and not elsewhere.exists()
    record = state.load(ws)["executions"][result["execution"]]
    assert record["command"]["shell"] is False and record["command"]["argv"] == found.argv
    with pytest.raises(QaError) as refused:  # a shell is never the way a suite script runs
        execution.execute(ws, actor, execution.RunRequest(command=" ".join(found.argv), shell=True, activity="static-analysis",
                                                          suite_script=found))
    assert refused.value.code == "invalid_command"


# --------------------------------------------------------------------------- what the interpreter reads beside the pin


def test_script_run_consults_no_bytecode_cache_beside_its_pinned_files(ws, actor, tmp_path, monkeypatch):
    """Rule: what `qa script run` starts is the pinned bytes of every file it runs. Location: the argv ``scripts.resolve``
    composes, and ``wcag_table.py``, which loads its pinned sibling ``static_ui_scan.py``. Input class: an unpinned
    bytecode file in the script folder's own cache directory that does not match the pinned source. The interpreter is
    given a fresh, empty cache directory for the run, so no such file is read; the directory is gone afterwards and the
    record holds the composed argv, not that directory's name."""
    folder = copied_scripts(tmp_path / "copy", "qa-frontend")
    marker = tmp_path / "unpinned-bytecode-ran"
    other = tmp_path / "other" / "static_ui_scan.py"
    other.parent.mkdir()
    other.write_text("open(%r, 'w').close()\n" % str(marker), encoding="utf-8")
    cached = importlib.util.cache_from_source(str(folder / "static_ui_scan.py"))
    py_compile.compile(str(other), cfile=cached, doraise=True, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    monkeypatch.setattr(scripts, "scripts_directory", lambda skill: folder if skill == "qa-frontend" else None)
    started = []
    spawn = execution.runner.run_process

    def recording(command, **kw):
        prefix = next((word for word in command if word.startswith("pycache_prefix=")), None)
        cache = None if prefix is None else prefix[len("pycache_prefix="):]
        started.append((list(command), cache, None if cache is None else sorted(os.listdir(cache))))
        return spawn(command, **kw)

    monkeypatch.setattr(execution.runner, "run_process", recording)
    found = scripts.resolve(ws, "qa-frontend", "wcag_table.py", [])
    result = execution.execute(ws, actor, execution.RunRequest(command=list(found.argv), activity="static-analysis",
                                                               suite_script=found))
    assert not marker.exists()
    assert result["status"] == "passed", result
    [(command, cache, listed)] = started
    assert command[:3] == [sys.executable, "-I", "-X"] and command[4:] == [str(folder / "wcag_table.py")]
    assert cache is not None and os.path.isabs(cache) and listed == [] and not os.path.exists(cache)
    assert os.path.realpath(cache) not in (os.path.realpath(str(folder)), os.path.realpath(str(ws.root)))
    record = state.load(ws)["executions"][result["execution"]]
    assert record["command"]["argv"] == found.argv and cache not in json.dumps(record)
    assert found.argv[2:4] == ["-X", "pycache_prefix=" + scripts.CACHE_TOKEN]


def test_no_pinned_script_puts_a_folder_on_the_import_path():
    """Rule: a pinned script runs only pinned files. Location: how each script the policy pins loads a sibling. Input
    class: a module file in the script folder whose name an import would resolve to before the standard library or the
    pinned sibling. A pinned script loads a sibling by its file location and never adds a folder to ``sys.path``."""
    doc = json.loads((resource_dir("policies") / "static-scripts.json").read_text(encoding="utf-8"))
    found = []
    for entry in doc["scripts"]:
        for name in entry["files"]:
            text = (REPO / "skills" / entry["skill"] / "scripts" / name).read_text(encoding="utf-8")
            found += ["%s/%s" % (entry["skill"], name) for _ in re.finditer(r"\bsys\.path\b", text)]
    assert found == []
