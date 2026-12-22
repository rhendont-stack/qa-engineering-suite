from __future__ import annotations

import inspect
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

import qa
from helpers import WHOLE_READ_SAFE, WRITE_JUNIT, finishes, replace_file, req, write_event_at
from qa import authz, canonical, config, envinfo, execution, ids, ingest, integrity, ledger, schema, state, workspace
from qa.errors import QaError


# --------------------------------------------------------------------------- the brief's tests

def test_passed_structured_with_evidence(trusted, actor, py):
    r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))
    ev = trusted.path("evidence", r["execution"])
    assert (r["status"], r["strength"], r["tests"]["total"]) == ("passed", "structured", 1)
    assert r["tests"] == {"total": 1, "passed": 1, "failed": 0, "errors": 0, "skipped": 0} and r["findings"] == {"opened": 0, "updated": 0}
    assert {"command.json", "stdout.log", "stderr.log", "manifest.json"} <= {p.name for p in ev.iterdir()}
    st = state.load(trusted)
    assert st["executions"][r["execution"]]["command"]["argv"][-2] == "{evidence}/junit.xml" and len(st["results"]) == 1
    assert integrity.verify_evidence(trusted, st) == []


def test_stale_report_is_report_missing(trusted, actor, py):
    stale = trusted.root / "out" / "junit.xml"; stale.parent.mkdir()
    stale.write_text('<testsuite><testcase classname="c" name="t"/></testsuite>')
    r = execution.execute(trusted, actor, execution.RunRequest(command=py.argv("import sys; sys.exit(0)"), reports=(("junit", str(stale)),)))
    assert (r["status"], r["reason"]) == ("inconclusive", "report_missing")


def test_untrusted_is_blocked_before_spawn(ws, actor, py, tmp_path):
    config.record_initialized(ws, actor); marker = tmp_path / "ran"
    r = execution.execute(ws, actor, execution.RunRequest(command=py.argv(f"open({str(marker)!r}, 'w')")))
    assert (r["status"], r["reason"]) == ("blocked", "not_authorized") and not marker.exists()


def test_guard_deny_records_command_blocked(trusted, actor):
    r = execution.execute(trusted, actor, execution.RunRequest(command=["git", "push"]))
    assert (r["status"], r["reason"]) == ("blocked", "policy_denied") and state.load(trusted)["blocked_commands"]


def test_drift_blocks(trusted, actor, py):
    trusted.path("config.json").write_bytes(trusted.path("config.json").read_bytes() + b" ")
    assert execution.execute(trusted, actor, execution.RunRequest(command=py.argv("pass")))["reason"] == "config_drift"


def test_secret_in_output_redacted_and_hashed_after(trusted, actor, py):
    tok = "gh" + "p_" + "Q7w8E9r0T1" * 3 + "y2U3i4"   # through the environment, never argv (§12.5)
    r = execution.execute(trusted, actor, execution.RunRequest(command=py.argv("import os; print(os.environ['QA_TEST_OUT'])")),
                          environ={**os.environ, "QA_TEST_OUT": tok})
    ev = trusted.path("evidence", r["execution"]); m = json.loads((ev / "manifest.json").read_text())
    assert tok not in (ev / "stdout.log").read_text() and m["stdout.log"]["redactions"] == 1
    assert m["stdout.log"]["sha256"] == canonical.sha256_file(ev / "stdout.log")


def test_huge_binary_output_truncated_with_marker(trusted, actor, py):
    config.set_value(trusted, actor, "defaults.max_log_mb", 1, "test approval")
    r = execution.execute(trusted, actor, execution.RunRequest(command=py.argv("import sys; sys.stdout.buffer.write(b'\\xff\\xfe' + b'x' * (3 * 2**19))")))
    data = trusted.path("evidence", r["execution"], "stdout.log").read_bytes()
    assert data.startswith(b"\xff\xfe") and data.endswith(b" bytes omitted by qa]\n") and len(data) < 2**20 + 100


def test_orphaned_output_recorded(trusted, actor, py):
    code = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])"
    r = execution.execute(trusted, actor, execution.RunRequest(command=py.argv(code)), grace_s=0.5)
    e = state.load(trusted)["executions"][r["execution"]]
    assert "orphaned_output" in e["limitations"] and "partial" in r["anomalies"]


def test_timeout_and_missing_tool(trusted, actor, py):
    assert execution.execute(trusted, actor, execution.RunRequest(command=py.argv("import time; time.sleep(30)"), timeout_s=1))["reason"] == "timeout"
    assert execution.execute(trusted, actor, execution.RunRequest(command=["qa-no-such-tool"]))["reason"] == "tool_missing"


def test_flaky_protocol(trusted, actor, py):
    outcomes = ["fail", "pass", "fail"]; first = None
    for o in outcomes:
        r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", o, attempt_of=first)); first = first or r["execution"]
    v = execution.flaky_view(state.load(trusted), first)["c::t"]
    assert (v["attempts"], v["passes"], v["flaky"], v["status"], v["reproducible"]) == (3, 1, True, "failed", False)
    assert r["flaky"]["c::t"] == v   # the last attempt's summary carries the chain view
    extra = [execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "fail", attempt_of=first)) for _ in range(2)]
    assert extra[-1]["reason"] == "policy_denied"   # chain longer than 1 + flaky_reruns


def test_reproducible_failure(trusted, actor, py):
    first = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "fail"))["execution"]
    execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "fail", attempt_of=first))
    assert execution.flaky_view(state.load(trusted), first)["c::t"]["reproducible"] is True


def test_reclassify_limits(trusted, actor, py):
    r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "fail"))
    res = next(iter(state.load(trusted)["results"]))
    execution.reclassify(trusted, actor, res, "blocked", "env was down", [r["execution"]])
    with pytest.raises(QaError): execution.reclassify(trusted, actor, res, "passed", "looks fine", [r["execution"]])


def test_ingest_strength_depends_on_manifest_match(trusted, actor, py, tmp_path):
    r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))
    stored = trusted.path("evidence", r["execution"], "reports", "junit.xml")
    assert execution.ingest_file(trusted, actor, "junit", stored, from_execution=r["execution"])["strength"] == "structured"
    other = tmp_path / "x.xml"; other.write_text(stored.read_text().replace('name="t"', 'name="u"'))
    assert execution.ingest_file(trusted, actor, "junit", other, from_execution=r["execution"])["strength"] == "attested"


def test_shell_mode_quotes_evidence_path(trusted, actor, py):
    cmd = shlex.join(py.argv(WRITE_JUNIT)) + " {evidence}/junit.xml pass"   # the evidence path holds "My Skills"
    r = execution.execute(trusted, actor, execution.RunRequest(command=cmd, shell=True, reports=(("junit", "{evidence}/junit.xml"),)))
    assert (r["status"], r["strength"]) == ("passed", "structured")


def test_url_hosts_are_authorized_by_their_environment(trusted, actor, py):
    assert execution.execute(trusted, actor, execution.RunRequest(command=py.argv("pass", "http://localhost:8080/x")))["status"] == "passed"
    r = execution.execute(trusted, actor, execution.RunRequest(command=py.argv("pass", "https://example.com/x")))
    assert (r["status"], r["reason"]) == ("blocked", "not_authorized")   # undeclared host → production


def test_cwd_is_used_and_recorded(trusted, actor, py):
    sub = trusted.root / "sub dir"; sub.mkdir()
    r = execution.execute(trusted, actor, execution.RunRequest(command=py.argv("import os; print(os.getcwd())"), cwd=sub))
    assert trusted.path("evidence", r["execution"], "stdout.log").read_text().strip() == str(sub)
    assert state.load(trusted)["executions"][r["execution"]]["command"]["cwd"] == "sub dir"


def test_env_values_only_for_allowlist(trusted, actor, py):
    env = {**os.environ, "CI": "true", "NODE_ENV": "test", "OTHER_SETTING": "x"}
    r = execution.execute(trusted, actor, execution.RunRequest(command=py.argv("pass")), environ=env)
    e = state.load(trusted)["executions"][r["execution"]]
    assert e["env_values"] == {"CI": "true", "NODE_ENV": "test"} and "OTHER_SETTING" in e["env_names"]


# --------------------------------------------------------------------------- helpers for the rulings

PASS_XML = '<testsuite><testcase classname="c" name="t"/></testsuite>'
CTRF = '{"results": {"tests": [{"name": "u", "status": "passed"}]}}'
SARIF_CLEAN = '{"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "x"}}, "results": []}]}'
SARIF_ONE = ('{"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "x"}}, "results": '
             '[{"ruleId": "r", "level": "error", "message": {"text": "m"}}]}]}')
# python -c code: writes argv[1] to each of the paths that follow it.
WRITE_FILES = "import pathlib, sys; [pathlib.Path(p).write_text(sys.argv[1]) for p in sys.argv[2:]]"
STAGING = {"id": "staging", "class": "staging", "base_urls": ["https://staging.shop.example"]}
STAGING_HOST = "staging.shop.example"
STAGING_URL = "https://staging.shop.example/x"
APPROVAL = "test approval"
BRIEF_KEYS = {"execution", "status", "reason", "strength", "anomalies", "tests", "flaky", "evidence", "findings"}
TOKEN = "gh" + "p_" + "Q7w8E9r0T1" * 3 + "y2U3i4"
needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def _run(ws, actor, py, code, *args, environ=None, grace_s=5.0, **kw):
    return execution.execute(ws, actor, execution.RunRequest(command=py.argv(code, *args), **kw),
                             environ=environ, grace_s=grace_s)


def _record(ws, result):
    return state.load(ws)["executions"][result["execution"]]


def _dir(ws, result):
    return ws.path("evidence", result["execution"])


def _manifest(ws, result):
    return json.loads((_dir(ws, result) / "manifest.json").read_text(encoding="utf-8"))


def _data(ws, type_):
    return [e["data"] for e in ledger.iter_all_events(ws) if e["type"] == type_]


def _touch(marker):
    return "open(%r, 'w').close()" % str(marker)


def _drift(ws):
    ws.path("config.json").write_bytes(ws.path("config.json").read_bytes() + b" ")


def _declare(ws, actor, *environments):
    cfg = config.load_config(ws)
    config.set_value(ws, actor, "environments", cfg["environments"] + list(environments), APPROVAL)


def _stub(directory, name="curl", body="exit 0", mode=0o755):
    path = directory / name
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(mode)
    return str(path)


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


@pytest.fixture
def repo(trusted):
    _git(trusted.root, "init", "-q", "-b", "main")
    (trusted.root / "a.txt").write_text("1")
    _git(trusted.root, "add", "a.txt")
    _git(trusted.root, "commit", "-q", "-m", "c1")
    return trusted


TS = "2026-11-08T12:00:00.000Z"
T0 = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
EXE_A, EXE_B, EXE_C = ("EXE-" + "0" * 25 + c for c in "ABC")
RES_A, RES_B, RES_C = ("RES-" + "0" * 25 + c for c in "ABC")


def _execution_data(exe_id, **changes):
    """Complete, schema-valid execution.recorded data, for events made by hand."""
    data = {
        "id": exe_id, "command": {"argv": ["t"], "shell": False, "cwd": "."},
        "started_at": TS, "ended_at": TS, "duration_ms": 0, "exit_code": 0, "signal": None, "timed_out": False,
        "git": None,
        "environment": {"class": "local", "platform": "p", "python": "3", "implementation": "CPython",
                        "cpu_count": 8, "memory_bytes": None, "tools": {}},
        "environment_id": "local", "env_names": [], "env_values": {}, "isolation": "host",
        "evidence_manifest": None, "reports": [], "report": None,
        "status": "passed", "reason": None, "strength": "exit_code", "anomalies": [], "classification": "deterministic",
        "authorization": "trusted:local", "authorizations": [], "activity": "test-execution-local",
        "scope": "targeted", "category": "functional", "attempt_of": None,
        "config_hash": "sha256:" + "0" * 64, "kernel": {"version": "0.1.0-dev", "manifest": None},
        "actor": {"role": "verifier", "skill": None, "session": "S-" + "0" * 26},
        "independence": "I1", "redactions": 0, "limitations": [],
    }
    data.update(changes)
    return data


def _result_data(res_id, exe_id, status="failed", test_id="c::t", **changes):
    data = {"id": res_id, "execution": exe_id, "test_id": test_id, "status": status,
            "failure_kind": "assertion" if status == "failed" else None, "skip_reason": None, "flaky": False,
            "duration_ms": None}
    data.update(changes)
    return data


def _reclassified(res_id, new_status):
    return {"result": res_id, "new_status": new_status, "reason": "why", "evidence": [EXE_A]}


def _ingested(exe_id):
    return {"execution": exe_id, "format": "junit", "kind": "tests", "total": 1, "file": "ingested/x.xml",
            "sha256": "sha256:" + "0" * 64, "ev_id": "EV-" + "0" * 12, "strength": "attested", "category": "security"}


def _fold(*events):
    return state.fold([{"id": "EVT-%026d" % (i + 1), "type": t, "data": d} for i, (t, d) in enumerate(events)])


def _exe(exe_id, **changes):
    return "execution.recorded", _execution_data(exe_id, **changes)


def _res(res_id, exe_id, status="failed", **changes):
    return "result.recorded", _result_data(res_id, exe_id, status, **changes)


def _refusal(ws, actor, **fields):
    with pytest.raises(QaError) as e:
        execution.execute(ws, actor, execution.RunRequest(**fields))
    return e.value


# --------------------------------------------------------------------------- T14-R1: malformed requests

REFUSED = [
    ({"command": []}, "invalid_command"),
    ({"command": ""}, "invalid_command"),
    ({"command": ["ok", 1]}, "invalid_command"),
    ({"command": None}, "invalid_command"),
    ({"shell": True}, "invalid_command"),   # the request keeps its list command
    ({"scope": "everything"}, "invalid_scope"),
    ({"category": "nonsense"}, "invalid_category"),
    ({"timeout_s": 0}, "invalid_timeout"),
    ({"timeout_s": -1.5}, "invalid_timeout"),
    ({"timeout_s": float("nan")}, "invalid_timeout"),
    ({"reports": (("junit", "a.xml"), ("sarif", "b.sarif"))}, "kind_mismatch"),
    ({"environment": "nowhere"}, "unknown_environment"),
    ({"cwd": "no-such-directory"}, "invalid_cwd"),
    ({"activity": "nonsense"}, "invalid_activity"),
]


@pytest.mark.parametrize("changes,code", REFUSED, ids=[c + "-" + str(i) for i, (_, c) in enumerate(REFUSED)])
def test_malformed_request_is_refused_before_anything_runs(trusted, actor, py, tmp_path, changes, code):
    marker = tmp_path / "ran"
    before = len(ledger.iter_all_events(trusted))
    error = _refusal(trusted, actor, **{"command": py.argv(_touch(marker)), **changes})
    assert error.code == code and not marker.exists()
    assert len(ledger.iter_all_events(trusted)) == before


def test_report_format_without_a_parser_is_refused(trusted, actor, py, tmp_path):
    marker = tmp_path / "ran"
    error = _refusal(trusted, actor, command=py.argv(_touch(marker)), reports=(("nosuchformat", "a.xml"),))
    assert (error.code, error.details["detail"]) == ("report_invalid", "unknown_format") and not marker.exists()
    assert isinstance(error, ingest.ReportInvalid)


def test_format_kinds_name_every_parser():
    assert set(ingest.FORMAT_KINDS) == set(ingest._PARSERS)
    assert ingest.FORMAT_KINDS == {"junit": "tests", "ctrf": "tests", "sarif": "alerts", "lcov": "coverage", "cobertura": "coverage",
                                   "jacoco": "coverage", "mutation": "mutants", "k6": "tests", "axe": "alerts",
                                   "lighthouse": "metrics"}


def test_string_without_the_shell_flag_goes_to_the_guard(trusted, actor):
    r = execution.execute(trusted, actor, execution.RunRequest(command="echo hi"))
    assert (r["status"], r["reason"]) == ("blocked", "policy_denied")
    assert state.load(trusted)["blocked_commands"][0]["rule_id"] == "shell-without-flag"


def test_unparseable_config_is_config_invalid_and_nothing_runs(trusted, actor, py, tmp_path):
    marker = tmp_path / "ran"
    trusted.path("config.json").write_bytes(b"{ not json")
    assert _refusal(trusted, actor, command=py.argv(_touch(marker))).code == "config_invalid"
    assert not marker.exists()


def test_cwd_outside_the_workspace_is_invalid(trusted, actor, py, tmp_path):
    marker = tmp_path / "ran"
    assert _refusal(trusted, actor, command=py.argv(_touch(marker)), cwd=tmp_path).code == "invalid_cwd"
    assert not marker.exists()


def test_cwd_that_is_a_file_is_invalid(trusted, actor, py, tmp_path):
    (trusted.root / "f.txt").write_text("x")
    assert _refusal(trusted, actor, command=py.argv("pass"), cwd="f.txt").code == "invalid_cwd"


def test_symlinked_cwd_leaving_the_workspace_is_invalid(trusted, actor, py, tmp_path):
    (trusted.root / "out").symlink_to(tmp_path)
    assert _refusal(trusted, actor, command=py.argv("pass"), cwd="out").code == "invalid_cwd"


def test_cwd_holding_a_nul_is_invalid(trusted, actor, py):
    assert _refusal(trusted, actor, command=py.argv("pass"), cwd="a\0b").code == "invalid_cwd"


def test_relative_cwd_is_read_against_the_workspace_root(trusted, actor, py):
    (trusted.root / "pkg").mkdir()
    r = _run(trusted, actor, py, "import os; print(os.getcwd())", cwd="pkg")
    assert (_dir(trusted, r) / "stdout.log").read_text().strip() == str(trusted.root / "pkg")
    assert _record(trusted, r)["command"]["cwd"] == "pkg"


def test_default_cwd_is_the_workspace_root_recorded_as_a_dot(trusted, actor, py):
    r = _run(trusted, actor, py, "import os; print(os.getcwd())")
    assert (_dir(trusted, r) / "stdout.log").read_text().strip() == str(trusted.root)
    assert _record(trusted, r)["command"]["cwd"] == "."


# --------------------------------------------------------------------------- T14-R2: stages 1-4 all run

def test_policy_denied_outranks_config_drift(trusted, actor, py):
    _drift(trusted)
    r = _run(trusted, actor, py, "pass", activity="deploy")
    assert (r["status"], r["reason"]) == ("blocked", "policy_denied")
    assert state.load(trusted)["config"]["drift"]    # the drift stage still ran


def test_config_drift_outranks_not_authorized(ws, actor, py):
    config.record_initialized(ws, actor)     # untrusted, so authorization fails too
    _drift(ws)
    assert _run(ws, actor, py, "pass")["reason"] == "config_drift"


def test_guard_deny_with_drift_still_reads_policy_denied_and_records_both(trusted, actor):
    _drift(trusted)
    r = execution.execute(trusted, actor, execution.RunRequest(command=["git", "push"]))
    st = state.load(trusted)
    assert r["reason"] == "policy_denied" and st["blocked_commands"] and st["config"]["drift"]


def test_attempt_violation_outranks_not_authorized(ws, actor, py):
    config.record_initialized(ws, actor)
    assert _run(ws, actor, py, "pass", attempt_of=EXE_A)["reason"] == "policy_denied"


def test_drift_is_checked_for_every_required_activity(trusted, actor):
    _drift(trusted)     # static-analysis skips the drift check; the guard adds install-dependencies
    r = execution.execute(trusted, actor, execution.RunRequest(command=["npm", "install"], activity="static-analysis"))
    assert r["reason"] == "config_drift"


def test_static_analysis_alone_is_not_blocked_by_drift(trusted, actor):
    _drift(trusted)
    assert execution.execute(trusted, actor, execution.RunRequest(command=["ls"], activity="static-analysis"))["status"] == "passed"


def test_only_a_guard_deny_records_command_blocked(trusted, actor, py):
    assert _run(trusted, actor, py, "pass", activity="deploy")["reason"] == "policy_denied"
    assert state.load(trusted)["blocked_commands"] == []


def test_command_blocked_shape_and_order(trusted, actor):
    r = execution.execute(trusted, actor, execution.RunRequest(command=["git", "push"]))
    entry = state.load(trusted)["blocked_commands"][0]
    assert set(entry) == {"event", "execution", "activity", "rule_id", "reason", "command"}
    assert (entry["execution"], entry["activity"], entry["rule_id"]) == (r["execution"], "test-execution-local", "git-write")
    assert entry["command"] == {"argv": ["git", "push"], "shell": False, "cwd": "."}
    order = [e["type"] for e in ledger.iter_all_events(trusted)]
    assert order.index("command.blocked") < order.index("execution.recorded")


@pytest.mark.parametrize("command, activity, needle", [
    (["git", "push"], "test-execution-local", "git-write"),   # the rule
    (["echo"], "deploy", "deploy"),                           # the activity
    (["npm", "install"], "test-execution-local", "install-dependencies"),   # a required activity
])
def test_every_denial_is_explained_in_limitations(trusted, actor, command, activity, needle):
    r = execution.execute(trusted, actor, execution.RunRequest(command=command, activity=activity))
    assert r["status"] == "blocked" and any(needle in text for text in r["limitations"])
    assert _record(trusted, r)["limitations"] == r["limitations"]


def test_denial_for_drift_and_attempt_are_explained(trusted, actor, py):
    _drift(trusted)
    assert any("drift" in text for text in _run(trusted, actor, py, "pass")["limitations"])
    limitations = _run(trusted, actor, py, "pass", attempt_of=EXE_A, activity="static-analysis")["limitations"]
    assert any("attempt_of" in text for text in limitations)


def test_execute_returns_the_brief_keys_plus_limitations(trusted, actor, py):
    assert set(execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))) == BRIEF_KEYS | {"limitations"}
    assert set(execution.execute(trusted, actor, execution.RunRequest(command=["git", "push"]))) == BRIEF_KEYS | {"limitations"}


def test_a_require_grant_decision_goes_to_authorization(trusted, actor):
    r = execution.execute(trusted, actor, execution.RunRequest(command=["npm", "install"]))
    assert (r["status"], r["reason"]) == ("blocked", "not_authorized")
    assert state.load(trusted)["blocked_commands"] == []


# --------------------------------------------------------------------------- T14-R3: runs blocked before stage 5

def test_blocked_run_has_no_evidence_and_starts_no_probe(ws, actor, py, tmp_path, monkeypatch):
    config.record_initialized(ws, actor)
    def refuse(**_kw):
        raise AssertionError("tool probes run only for an execution that reaches stage 5")
    monkeypatch.setattr(envinfo, "environment_fingerprint", refuse)
    r = _run(ws, actor, py, _touch(tmp_path / "ran"), reports=(("junit", "x.xml"),))
    e = _record(ws, r)
    assert r["evidence"] is None and e["evidence_manifest"] is None and e["report"] is None
    assert list(ws.path("evidence").iterdir()) == []
    assert e["started_at"] == e["ended_at"] and e["duration_ms"] == 0
    assert (e["exit_code"], e["signal"], e["timed_out"]) == (None, None, False)
    assert e["environment"] == {"class": "local", **envinfo.host_facts(), "tools": {}}
    assert e["reports"] == [{"format": "junit", "pattern": "x.xml", "files": [], "error": None}]
    assert e["redactions"] == 0 and r["tests"]["total"] == 0 and not (tmp_path / "ran").exists()


def test_a_run_that_reaches_stage_5_reports_its_evidence_path(trusted, actor, py):
    r = _run(trusted, actor, py, "pass")
    assert r["evidence"] == ".qa/evidence/" + r["execution"]


def test_a_run_that_reaches_stage_5_records_the_tool_fingerprint(trusted, actor, py):
    r = _run(trusted, actor, py, "pass")
    assert _record(trusted, r)["environment"] == {"class": "local", **envinfo.environment_fingerprint()}


def test_spawn_failure_is_blocked_with_clean_evidence(trusted, actor):
    r = execution.execute(trusted, actor, execution.RunRequest(command=["qa-no-such-tool"], reports=(("junit", "x.xml"),)))
    assert (r["status"], r["reason"], r["strength"]) == ("blocked", "tool_missing", None)
    assert r["evidence"] == ".qa/evidence/" + r["execution"]
    st = state.load(trusted)
    assert st["executions"][r["execution"]]["evidence_manifest"] is not None
    assert (st["executions"][r["execution"]]["exit_code"], st["executions"][r["execution"]]["signal"]) == (None, None)
    assert integrity.verify_evidence(trusted, st) == []


def test_not_executable_file_is_blocked(trusted, actor, tmp_path):
    r = execution.execute(trusted, actor, execution.RunRequest(command=[_stub(tmp_path, "tool", mode=0o644)]))
    assert (r["status"], r["reason"]) == ("blocked", "not_executable")


def test_shell_exit_127_is_tool_missing(trusted, actor):
    r = execution.execute(trusted, actor, execution.RunRequest(command="qa-no-such-tool --help", shell=True))
    assert (r["status"], r["reason"]) == ("blocked", "tool_missing")
    assert _record(trusted, r)["command"] == {"argv": ["qa-no-such-tool --help"], "shell": True, "cwd": "."}


# --------------------------------------------------------------------------- T14-R4: authorization groups

def test_per_target_activities_live_in_vocab():
    assert qa.vocab.PER_TARGET_ACTIVITIES == ("network-download", "dast-passive", "dast-active")
    assert not hasattr(authz, "_PER_TARGET")


def test_url_host_needs_a_grant_on_its_own_environment(trusted, actor, tmp_path):
    _declare(trusted, actor, STAGING)
    command = execution.RunRequest(command=[_stub(tmp_path), STAGING_URL])
    blocked = execution.execute(trusted, actor, command)
    assert (blocked["status"], blocked["reason"]) == ("blocked", "not_authorized")
    assert any("staging" in text for text in blocked["limitations"])
    grant = authz.grant(trusted, actor, environment_id="staging", targets=[STAGING_HOST],
                        activities=["test-execution-local"], limits={}, approval="ok", expires_at=None)
    allowed = execution.execute(trusted, actor, command)
    assert allowed["status"] == "passed"
    e = _record(trusted, allowed)
    assert e["authorization"] == "trusted:local"
    assert e["authorizations"] == [
        {"activity": "test-execution-local", "environment": "local", "authorization": "trusted:local"},
        {"activity": "test-execution-local", "environment": "staging", "authorization": grant["data"]["id"]},
    ]


def test_per_target_activity_skips_an_environment_no_host_resolves_to(trusted, actor, tmp_path):
    _declare(trusted, actor, STAGING)
    grant = authz.grant(trusted, actor, environment_id="staging", targets=[STAGING_HOST],
                        activities=["network-download"], limits={}, approval="ok", expires_at=None)
    r = execution.execute(trusted, actor, execution.RunRequest(command=[_stub(tmp_path), STAGING_URL], activity="network-download"))
    assert r["status"] == "passed"
    e = _record(trusted, r)
    assert e["authorization"] == grant["data"]["id"]
    assert e["authorizations"] == [{"activity": "network-download", "environment": "staging", "authorization": grant["data"]["id"]}]


def test_per_target_activity_with_no_host_at_all_is_checked_and_denied(trusted, actor, py):
    r = _run(trusted, actor, py, "pass", activity="network-download")
    assert (r["status"], r["reason"]) == ("blocked", "not_authorized")
    assert _record(trusted, r)["authorization"] is None


def test_authorization_is_null_when_the_first_check_denies(trusted, actor, tmp_path):
    _declare(trusted, actor, STAGING)
    r = execution.execute(trusted, actor, execution.RunRequest(command=[_stub(tmp_path), STAGING_URL], activity="db-readonly"))
    e = _record(trusted, r)
    assert e["authorization"] is None and e["authorizations"] == []


def test_authorization_is_null_when_only_a_later_check_allows(trusted, actor, tmp_path):
    _declare(trusted, actor, STAGING)
    grant = authz.grant(trusted, actor, environment_id="staging", targets=[STAGING_HOST], activities=["db-readonly"],
                        limits={}, approval="ok", expires_at=None)
    r = execution.execute(trusted, actor, execution.RunRequest(command=[_stub(tmp_path), STAGING_URL], activity="db-readonly"))
    e = _record(trusted, r)
    assert r["reason"] == "not_authorized" and e["authorization"] is None
    assert e["authorizations"] == [{"activity": "db-readonly", "environment": "staging", "authorization": grant["data"]["id"]}]


def test_an_authorized_activity_is_still_checked_on_every_group(trusted, actor, py):
    r = _run(trusted, actor, py, "pass", STAGING_URL)     # no environment declares this host here
    assert (r["status"], r["reason"]) == ("blocked", "not_authorized")
    assert any("<undeclared>" in text for text in r["limitations"])
    assert _record(trusted, r)["authorization"] == "trusted:local"


def test_groups_keep_the_runs_environment_first_then_first_seen(trusted, actor, py):
    second = {"id": "second", "class": "staging", "base_urls": ["https://second.shop.example"]}
    _declare(trusted, actor, second, STAGING)
    for env, host in (("staging", STAGING_HOST), ("second", "second.shop.example")):
        authz.grant(trusted, actor, environment_id=env, targets=[host], activities=["test-execution-local"],
                    limits={}, approval="ok", expires_at=None)
    r = _run(trusted, actor, py, "pass", "https://second.shop.example/a", STAGING_URL, "https://second.shop.example/b")
    assert [a["environment"] for a in _record(trusted, r)["authorizations"]] == ["local", "second", "staging"]


def test_undeclared_hosts_are_not_covered_by_an_environment_named_production(trusted, actor, py):
    _declare(trusted, actor, {"id": "production", "class": "ephemeral", "ephemeral_basis": "user-declared", "base_urls": []})
    config.set_value(trusted, actor, "standing_authorizations",
                     [{"environment": "production", "activities": ["test-execution-local"]}], APPROVAL)
    r = _run(trusted, actor, py, "pass", "https://example.com/x")
    assert (r["status"], r["reason"]) == ("blocked", "not_authorized")


def test_undeclared_host_counts_as_production_for_never_on_production(trusted, actor, py):
    r = _run(trusted, actor, py, "pass", "https://example.com/x", activity="db-write")
    assert (r["status"], r["reason"]) == ("blocked", "policy_denied")


# --------------------------------------------------------------------------- T14-R5: attempt rules

def _denied_attempt(ws, actor, py, **kw):
    r = execution.execute(ws, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass", **kw))
    assert (r["status"], r["reason"]) == ("blocked", "policy_denied")
    return r


@pytest.mark.parametrize("attempt_of", ["EXE-" + "9" * 26, "not-an-id"])
def test_attempt_of_an_unknown_execution_is_refused_and_kept_as_requested(trusted, actor, py, attempt_of):
    r = _denied_attempt(trusted, actor, py, attempt_of=attempt_of)
    assert _record(trusted, r)["attempt_of"] == attempt_of and r["flaky"] == {} and r["evidence"] is None


def test_attempt_of_a_blocked_execution_is_refused(trusted, actor, py):
    first = execution.execute(trusted, actor, execution.RunRequest(command=["qa-no-such-tool"]))["execution"]
    _denied_attempt(trusted, actor, py, attempt_of=first)


def test_attempt_needs_test_execution_local_on_both_sides(trusted, actor, py):
    other = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass", activity="static-analysis"))["execution"]
    _denied_attempt(trusted, actor, py, attempt_of=other)
    first = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))["execution"]
    _denied_attempt(trusted, actor, py, attempt_of=first, activity="static-analysis")


def test_attempt_needs_the_same_environment(trusted, actor, py):
    _declare(trusted, actor, {"id": "second", "class": "local", "base_urls": []})
    first = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))["execution"]
    _denied_attempt(trusted, actor, py, attempt_of=first, environment="second")


@needs_git
def test_attempt_needs_the_same_diff(repo, actor, py):
    first = execution.execute(repo, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))["execution"]
    (repo.root / "a.txt").write_text("2")
    _denied_attempt(repo, actor, py, attempt_of=first)


@needs_git
def test_attempt_needs_the_same_commit(repo, actor, py):
    first = execution.execute(repo, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))["execution"]
    _git(repo.root, "commit", "-q", "--allow-empty", "-m", "c2")
    _denied_attempt(repo, actor, py, attempt_of=first)


@needs_git
def test_attempt_on_the_same_commit_and_diff_runs(repo, actor, py):
    first = execution.execute(repo, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))["execution"]
    assert execution.execute(repo, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass", attempt_of=first))["status"] == "passed"


@needs_git
def test_two_runs_without_git_count_as_equal_and_keep_their_limitation(trusted, actor, py):
    first = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))
    second = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass", attempt_of=first["execution"]))
    assert second["status"] == "passed"
    assert all("not_a_git_repo" in r["limitations"] for r in (first, second))


def test_chain_length_limit_counts_only_unblocked_attempts(trusted, actor, py):
    config.set_value(trusted, actor, "defaults.flaky_reruns", 1, APPROVAL)
    first = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "fail"))["execution"]
    blocked = execution.execute(trusted, actor, execution.RunRequest(command=["git", "push"], attempt_of=first))
    assert blocked["status"] == "blocked" and _record(trusted, blocked)["attempt_of"] == first
    assert execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass", attempt_of=first))["status"] == "passed"
    _denied_attempt(trusted, actor, py, attempt_of=first)


def test_chain_length_is_counted_from_the_chains_root(trusted, actor, py):
    config.set_value(trusted, actor, "defaults.flaky_reruns", 1, APPROVAL)
    first = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "fail"))["execution"]
    second = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass", attempt_of=first))["execution"]
    _denied_attempt(trusted, actor, py, attempt_of=second)


def test_zero_reruns_allows_no_attempt(trusted, actor, py):
    config.set_value(trusted, actor, "defaults.flaky_reruns", 0, APPROVAL)
    first = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "fail"))["execution"]
    _denied_attempt(trusted, actor, py, attempt_of=first)


def test_chain_root_follows_parents_and_stops_on_a_repeated_id():
    st = {"executions": {"A": {"attempt_of": None}, "B": {"attempt_of": "A"}, "C": {"attempt_of": "B"},
                         "O": {"attempt_of": "gone"}, "X": {"attempt_of": "Y"}, "Y": {"attempt_of": "X"},
                         "S": {"attempt_of": "S"}}}
    assert state.chain_root(st, "C") == "A" and state.chain_root(st, "A") == "A"
    assert state.chain_root(st, "O") == "O" and state.chain_root(st, "S") == "S"
    assert state.chain_root(st, "X") in ("X", "Y") and state.chain_root(st, "Y") in ("X", "Y")


def test_flaky_is_empty_without_attempt_of_and_without_results(trusted, actor, py):
    first = _run(trusted, actor, py, "pass")
    assert first["flaky"] == {}
    second = _run(trusted, actor, py, "pass", attempt_of=first["execution"])
    assert second["status"] == "passed" and second["flaky"] == {}


def test_flaky_is_empty_for_a_run_with_results_and_no_attempt_of(trusted, actor, py):
    r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "fail"))
    assert r["tests"]["total"] == 1 and r["flaky"] == {}


def test_blocked_attempt_reports_the_view_of_its_chain(trusted, actor, py):
    first = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "fail"))["execution"]
    r = execution.execute(trusted, actor, execution.RunRequest(command=["git", "push"], attempt_of=first))
    assert r["flaky"]["c::t"]["attempts"] == 1


# --------------------------------------------------------------------------- T14-R6: report resolution

def test_stale_match_inside_a_glob_is_not_stored(trusted, actor, py):
    out = trusted.root / "out"; out.mkdir()
    (out / "old.xml").write_text(PASS_XML.replace('name="t"', 'name="old"'))
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "out/new.xml", reports=(("junit", "out/*.xml"),))
    assert r["tests"]["total"] == 1
    assert _record(trusted, r)["reports"] == [{"format": "junit", "pattern": "out/*.xml", "files": ["reports/new.xml"], "error": None}]


def test_glob_with_only_stale_matches_is_report_missing(trusted, actor, py):
    out = trusted.root / "out"; out.mkdir()
    (out / "old.xml").write_text(PASS_XML)
    r = _run(trusted, actor, py, "pass", reports=(("junit", "out/*.xml"),))
    assert (r["status"], r["reason"]) == ("inconclusive", "report_missing")
    assert _record(trusted, r)["reports"][0]["files"] == [] and any("out/*.xml" in t for t in r["limitations"])


def test_rewritten_file_with_the_same_content_counts_by_mtime(trusted, actor, py):
    out = trusted.root / "out"; out.mkdir()
    (out / "r.xml").write_text(PASS_XML)
    os.utime(out / "r.xml", ns=(10**18, 10**18))
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "out/r.xml", reports=(("junit", "out/r.xml"),))
    assert (r["status"], r["strength"]) == ("passed", "structured")


def test_changed_content_with_the_same_mtime_counts_by_hash(trusted, actor, py):
    out = trusted.root / "out"; out.mkdir()
    (out / "r.xml").write_text(PASS_XML)
    code = ("import os, pathlib, sys; p = pathlib.Path(sys.argv[2]); s = p.stat(); p.write_text(sys.argv[1]); "
            "os.utime(str(p), ns=(s.st_atime_ns, s.st_mtime_ns))")
    r = _run(trusted, actor, py, code, PASS_XML.replace('name="t"', 'name="u"'), "out/r.xml", reports=(("junit", "out/r.xml"),))
    assert (r["status"], r["strength"]) == ("passed", "structured") and "c::u" in {x["test_id"] for x in _data(trusted, "result.recorded")}


def test_relative_pattern_is_read_against_the_runs_cwd(trusted, actor, py):
    (trusted.root / "pkg" / "out").mkdir(parents=True)
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "out/a.xml", cwd="pkg", reports=(("junit", "out/*.xml"),))
    assert (r["status"], r["strength"]) == ("passed", "structured")
    assert _record(trusted, r)["reports"][0]["files"] == ["reports/a.xml"]


def test_recursive_glob(trusted, actor, py):
    (trusted.root / "a" / "b").mkdir(parents=True)
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "a/b/r.xml", reports=(("junit", "**/r.xml"),))
    assert (r["status"], r["strength"]) == ("passed", "structured")


def test_pattern_naming_an_existing_path_is_taken_literally(trusted, actor, py):
    out = trusted.root / "out[1]"; out.mkdir()
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "out[1]/r.xml", reports=(("junit", "out[1]/r.xml"),))
    assert (r["status"], r["strength"]) == ("passed", "structured")


def test_repeated_basename_gets_a_suffix_in_sorted_source_order(trusted, actor, py):
    for name in ("b", "a"):
        (trusted.root / name).mkdir()
    other = PASS_XML.replace('name="t"', 'name="u"')
    code = "import pathlib, sys; pathlib.Path('a/junit.xml').write_text(sys.argv[1]); pathlib.Path('b/junit.xml').write_text(sys.argv[2])"
    r = _run(trusted, actor, py, code, PASS_XML, other, reports=(("junit", "*/junit.xml"),))
    copies = _dir(trusted, r) / "reports"
    assert (copies / "junit.xml").read_text() == PASS_XML and (copies / "junit-2.xml").read_text() == other
    assert r["tests"]["total"] == 2
    assert _record(trusted, r)["reports"][0]["files"] == ["reports/junit.xml", "reports/junit-2.xml"]


def test_symlink_is_ignored(trusted, actor, py, tmp_path):
    code = "import os, pathlib, sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[3]); os.symlink(sys.argv[1], sys.argv[2])"
    r = _run(trusted, actor, py, code, str(tmp_path / "real.xml"), "{evidence}/link.xml", PASS_XML, reports=(("junit", "{evidence}/link.xml"),))
    assert (r["status"], r["reason"]) == ("inconclusive", "report_missing")


def test_directory_matching_a_pattern_is_ignored(trusted, actor, py):
    r = _run(trusted, actor, py, "import os, sys; os.mkdir(sys.argv[1])", "{evidence}/d.xml", reports=(("junit", "{evidence}/*.xml"),))
    assert (r["status"], r["reason"]) == ("inconclusive", "report_missing")


def test_report_over_the_cap_is_not_stored_and_is_invalid(trusted, actor, py):
    config.set_value(trusted, actor, "defaults.max_log_mb", 1, APPROVAL)
    code = "import sys; open(sys.argv[1], 'wb').write(b' ' * (2**20 + 1))"
    r = _run(trusted, actor, py, code, "out.xml", reports=(("junit", "out.xml"),))
    assert (r["status"], r["reason"]) == ("inconclusive", "report_invalid")
    assert not (_dir(trusted, r) / "reports" / "out.xml").exists()
    assert _record(trusted, r)["reports"][0] == {"format": "junit", "pattern": "out.xml", "files": [], "error": "report_invalid"}
    assert any("out.xml" in t and "cap" in t for t in r["limitations"])


def test_stored_copy_that_fails_to_parse_is_invalid_and_kept(trusted, actor, py):
    r = _run(trusted, actor, py, WRITE_FILES, "not xml", "{evidence}/bad.xml", reports=(("junit", "{evidence}/bad.xml"),))
    assert (r["status"], r["reason"]) == ("inconclusive", "report_invalid")
    assert _record(trusted, r)["reports"][0] == {"format": "junit", "pattern": "{evidence}/bad.xml", "files": ["reports/bad.xml"], "error": "report_invalid"}
    assert "reports/bad.xml" in _manifest(trusted, r) and any("bad.xml" in t for t in r["limitations"])


@pytest.mark.parametrize("swap, reason", [(False, "report_missing"), (True, "report_invalid")])
def test_first_problem_in_declaration_order_gives_the_reason(trusted, actor, py, swap, reason):
    pairs = [("junit", "{evidence}/absent.xml"), ("junit", "{evidence}/bad.xml")]
    r = _run(trusted, actor, py, WRITE_FILES, "not xml", "{evidence}/bad.xml", reports=tuple(reversed(pairs) if swap else pairs))
    assert (r["status"], r["reason"]) == ("inconclusive", reason)
    assert any("absent.xml" in t for t in r["limitations"]) and any("bad.xml" in t for t in r["limitations"])


def test_summary_merges_the_copies_that_parsed(trusted, actor, py):
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "{evidence}/a.xml", "{evidence}/b.xml", reports=(("junit", "{evidence}/*.xml"),))
    assert r["tests"]["total"] == 2 and _record(trusted, r)["report"]["tests"] == 2


def test_two_test_formats_merge_as_mixed(trusted, actor, py):
    code = "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text(sys.argv[3]); pathlib.Path(sys.argv[2]).write_text(sys.argv[4])"
    r = _run(trusted, actor, py, code, "{evidence}/a.xml", "{evidence}/b.json", PASS_XML, CTRF,
             reports=(("junit", "{evidence}/a.xml"), ("ctrf", "{evidence}/b.json")))
    assert _record(trusted, r)["report"] == {"format": "mixed", "kind": "tests", "tests": 2, "failures": 0, "errors": 0, "skipped": 0}


def test_workspace_path_holding_glob_characters(tmp_path, actor, py):
    ws = workspace.init_workspace(tmp_path / "My [x] Skills")[0]
    config.record_initialized(ws, actor)
    config.set_value(ws, actor, "project.trust", "trusted", APPROVAL)
    (ws.root / "out").mkdir()
    r = _run(ws, actor, py, WRITE_FILES, PASS_XML, "{evidence}/a.xml", "out/b.xml",
             reports=(("junit", "{evidence}/*.xml"), ("junit", "out/*.xml")))
    assert (r["status"], r["strength"], r["tests"]["total"]) == ("passed", "structured", 2)


def test_no_report_declared_is_exit_code_strength(trusted, actor, py):
    r = _run(trusted, actor, py, "pass")
    assert (r["status"], r["strength"], r["reason"]) == ("passed", "exit_code", None)
    assert _record(trusted, r)["reports"] == [] and _record(trusted, r)["report"] is None


def test_file_matched_by_two_patterns_is_stored_and_counted_once(trusted, actor, py):
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "{evidence}/a.xml", reports=(("junit", "{evidence}/a.xml"), ("junit", "{evidence}/*.xml")))
    assert r["tests"]["total"] == 1 and len(_data(trusted, "result.recorded")) == 1
    assert [e["files"] for e in _record(trusted, r)["reports"]] == [["reports/a.xml"], ["reports/a.xml"]]


def test_a_report_written_into_the_evidence_directory_leaves_only_its_redacted_copy(trusted, actor, py):
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "{evidence}/junit.xml", reports=(("junit", "{evidence}/junit.xml"),))
    assert not (_dir(trusted, r) / "junit.xml").exists() and (_dir(trusted, r) / "reports" / "junit.xml").exists()


def test_a_report_written_straight_into_reports_stays_as_its_own_copy(trusted, actor, py):
    code = "import os, sys; os.makedirs(os.path.dirname(sys.argv[2])); open(sys.argv[2], 'w').write(sys.argv[1])"
    r = _run(trusted, actor, py, code, PASS_XML, "{evidence}/reports/junit.xml", reports=(("junit", "{evidence}/reports/junit.xml"),))
    assert (r["status"], r["strength"]) == ("passed", "structured")
    assert integrity.verify_evidence(trusted, state.load(trusted)) == []


def test_a_file_already_in_reports_keeps_its_name_when_another_shares_it(trusted, actor, py):
    code = ("import os, pathlib, sys\n"
            "for path, text in zip(sys.argv[1:3], sys.argv[3:]):\n"
            "    os.makedirs(os.path.dirname(path), exist_ok=True); pathlib.Path(path).write_text(text)\n")
    other = PASS_XML.replace('name="t"', 'name="u"')
    r = _run(trusted, actor, py, code, "{evidence}/a/junit.xml", "{evidence}/reports/junit.xml", other, PASS_XML,
             reports=(("junit", "{evidence}/a/junit.xml"), ("junit", "{evidence}/reports/junit.xml")))
    copies = _dir(trusted, r) / "reports"
    assert (copies / "junit.xml").read_text() == PASS_XML and (copies / "junit-2.xml").read_text() == other
    assert r["tests"]["total"] == 2 and not (_dir(trusted, r) / "a" / "junit.xml").exists()
    assert integrity.verify_evidence(trusted, state.load(trusted)) == []


def test_a_report_that_cannot_be_stored_is_invalid_not_a_crash(trusted, actor, py):
    code = "import os, pathlib, sys; os.makedirs(sys.argv[1] + '/reports/j.xml'); pathlib.Path(sys.argv[1], 'j.xml').write_text(sys.argv[2])"
    r = _run(trusted, actor, py, code, "{evidence}", PASS_XML, reports=(("junit", "{evidence}/j.xml"),))
    assert (r["status"], r["reason"]) == ("inconclusive", "report_invalid")
    assert _record(trusted, r)["reports"][0]["files"] == [] and any("could not be stored" in t for t in r["limitations"])
    assert integrity.verify_evidence(trusted, state.load(trusted)) == []


LONE_SURROGATE = [
    ("ctrf", '{"results": {"tests": [{"name": "a\\ud800b", "status": "passed"}]}}'),
    ("sarif", '{"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "x"}}, "results": '
              '[{"ruleId": "r", "level": "error", "message": {"text": "\\ud800"}}]}]}'),
]


@pytest.mark.parametrize("fmt, body", LONE_SURROGATE, ids=["ctrf", "sarif"])
def test_a_report_holding_text_utf8_cannot_store_is_invalid_not_a_crash(trusted, actor, py, fmt, body):
    r = _run(trusted, actor, py, WRITE_FILES, body, "{evidence}/r.out", reports=((fmt, "{evidence}/r.out"),))
    assert (r["status"], r["reason"]) == ("inconclusive", "report_invalid")
    assert _data(trusted, "result.recorded") == [] and integrity.problems(trusted, state.load(trusted)) == []


def test_ingesting_text_utf8_cannot_store_is_refused(trusted, actor, tmp_path, base_run):
    bad = tmp_path / "x.json"
    bad.write_text(LONE_SURROGATE[0][1])
    with pytest.raises(ingest.ReportInvalid) as e:
        execution.ingest_file(trusted, actor, "ctrf", bad, from_execution=base_run["execution"])
    assert e.value.details["detail"] == "not_storable"
    assert not (_dir(trusted, base_run) / "ingested").exists()


@pytest.mark.parametrize("depth", [600, 985, 5000])
def test_a_deeply_nested_report_is_parsed_or_invalid_but_never_a_crash(tmp_path, depth):
    report = tmp_path / "deep.sarif"
    report.write_text('{"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "x"}}, "results": '
                      '[{"ruleId": "r", "level": "note", "message": {"text": "m"}, "partialFingerprints": {"a": %s}}]}]}'
                      % ("[" * depth + "1" + "]" * depth))
    try:
        ingest.parse_report("sarif", report, 2 ** 26)
    except ingest.ReportInvalid:
        pass    # which of the two depends on the interpreter's recursion limit


def test_allow_empty_decides_a_report_with_no_cases(trusted, actor, py):
    arguments = (WRITE_FILES, "<testsuite/>", "{evidence}/e.xml")
    reports = (("junit", "{evidence}/e.xml"),)
    assert _run(trusted, actor, py, *arguments, reports=reports)["reason"] == "no_tests_collected"
    r = _run(trusted, actor, py, *arguments, reports=reports, allow_empty=True)
    assert r["status"] == "passed" and "no_tests_collected" in r["anomalies"]


def test_report_token_in_the_middle_of_an_argument_is_substituted(trusted, actor, py):
    code = "import pathlib, sys; pathlib.Path(sys.argv[1].split('=', 1)[1]).write_text(sys.argv[2])"
    r = _run(trusted, actor, py, code, "--out={evidence}/a.xml", PASS_XML, reports=(("junit", "{evidence}/a.xml"),))
    assert (r["status"], r["strength"]) == ("passed", "structured")
    assert _record(trusted, r)["command"]["argv"][-2] == "--out={evidence}/a.xml"


# --------------------------------------------------------------------------- T14-R7: redaction

def test_secret_only_in_the_runs_environ_never_reaches_the_ledger(trusted, actor, py):
    secret = "run-only-" + "v4lue-42"
    environ = {**os.environ, "QA_RUN_TOKEN": secret}
    r = _run(trusted, actor, py, "import sys; print(sys.argv[1])", secret, environ=environ)
    ledger_text = "".join(p.read_text(encoding="utf-8") for p in trusted.path("ledger").iterdir())
    assert secret not in ledger_text and "[REDACTED:env_value:" in ledger_text
    for name in ("command.json", "stdout.log"):
        text = (_dir(trusted, r) / name).read_text(encoding="utf-8")
        assert secret not in text and "[REDACTED:env_value:" in text
    assert _manifest(trusted, r)["command.json"]["redactions"] == 1


def test_secret_in_stderr_redacted_and_hashed_after(trusted, actor, py):
    r = _run(trusted, actor, py, "import os, sys; sys.stderr.write(os.environ['QA_TEST_OUT'])",
             environ={**os.environ, "QA_TEST_OUT": TOKEN})
    stored = _dir(trusted, r) / "stderr.log"
    assert TOKEN not in stored.read_text() and _manifest(trusted, r)["stderr.log"]["redactions"] == 1
    assert _manifest(trusted, r)["stderr.log"]["sha256"] == canonical.sha256_file(stored)


def test_secret_in_a_report_is_gone_from_the_stored_copy_and_the_hash_covers_it(trusted, actor, py):
    xml = '<testsuite><testcase classname="c" name="t"><system-out>%s</system-out></testcase></testsuite>'
    code = "import os, sys; open(sys.argv[1], 'w').write(sys.argv[2] % os.environ['QA_TEST_OUT'])"
    r = _run(trusted, actor, py, code, "{evidence}/r.xml", xml, environ={**os.environ, "QA_TEST_OUT": TOKEN},
             reports=(("junit", "{evidence}/r.xml"),))
    copy = _dir(trusted, r) / "reports" / "r.xml"
    entry = _manifest(trusted, r)["reports/r.xml"]
    assert TOKEN not in copy.read_text() and entry["redactions"] == 1
    assert entry["sha256"] == canonical.sha256_file(copy) and r["tests"]["total"] == 1
    assert integrity.verify_evidence(trusted, state.load(trusted)) == []
    for path in _dir(trusted, r).rglob("*"):     # the tool's own unredacted file stays out of the store
        assert not path.is_file() or TOKEN.encode() not in path.read_bytes()


def test_event_redactions_sum_the_manifests_files(trusted, actor, py):
    code = "import os; print(os.environ['QA_TEST_OUT']); print(os.environ['QA_TEST_OUT'])"
    r = _run(trusted, actor, py, code, environ={**os.environ, "QA_TEST_OUT": TOKEN})
    manifest = _manifest(trusted, r)
    assert _record(trusted, r)["redactions"] == sum(e["redactions"] for e in manifest.values()) == 2


def test_a_secret_in_a_stored_file_name_reaches_neither_the_manifest_nor_the_ledger(trusted, actor, py):
    secret = "name-only-" + "v4lue-42"
    environ = {**os.environ, "QA_RUN_TOKEN": secret}
    code = "import os, pathlib, sys; pathlib.Path(sys.argv[1] + '/' + os.environ['QA_RUN_TOKEN'] + '.xml').write_text(sys.argv[2])"
    r = _run(trusted, actor, py, code, "{evidence}", PASS_XML, environ=environ, reports=(("junit", "{evidence}/*.xml"),))
    assert secret not in "".join(_manifest(trusted, r)) and r["status"] == "passed"
    assert secret not in trusted.path("ledger", actor.session + ".jsonl").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- T14-R8: tail and directories

def test_environment_error_signature_in_the_last_64_kib(trusted, actor, py):
    code = "import sys; sys.stderr.write('ModuleNotFoundError: x\\n'); sys.stderr.write('y' * 1000); sys.exit(1)"
    r = _run(trusted, actor, py, code)
    assert (r["status"], r["reason"]) == ("blocked", "environment_error")
    assert _record(trusted, r)["classification"] == "heuristic"


def test_signature_before_the_last_64_kib_is_not_seen(trusted, actor, py):
    code = "import sys; sys.stderr.write('ModuleNotFoundError: x\\n'); sys.stderr.write('y' * 70000); sys.exit(1)"
    assert _run(trusted, actor, py, code)["reason"] == "nonzero_exit"


def test_evidence_directories_are_private(trusted, actor, py):
    r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))
    for path in (_dir(trusted, r), _dir(trusted, r) / "reports"):
        assert stat.S_IMODE(path.stat().st_mode) == 0o700


# --------------------------------------------------------------------------- T14-R9, T14-R10: stored files

def test_command_json_is_the_request_as_recorded(trusted, actor, py):
    r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass", timeout_s=30, scope="full",
                                              category="security", allow_empty=True))
    assert json.loads((_dir(trusted, r) / "command.json").read_text()) == {
        "argv": py.argv(WRITE_JUNIT, "{evidence}/junit.xml", "pass"), "shell": False, "cwd": ".",
        "reports": [{"format": "junit", "pattern": "{evidence}/junit.xml"}], "timeout_s": 30,
        "activity": "test-execution-local", "environment": "local", "scope": "full", "category": "security",
        "allow_empty": True, "attempt_of": None}


def test_command_json_records_the_effective_timeout(trusted, actor, py):
    r = _run(trusted, actor, py, "pass")
    assert json.loads((_dir(trusted, r) / "command.json").read_text())["timeout_s"] == 900


def test_shell_mode_records_the_string_as_one_argv_element(trusted, actor):
    r = execution.execute(trusted, actor, execution.RunRequest(command="echo {evidence}", shell=True))
    e = _record(trusted, r)
    assert e["command"] == {"argv": ["echo {evidence}"], "shell": True, "cwd": "."}
    document = json.loads((_dir(trusted, r) / "command.json").read_text())
    assert (document["argv"], document["shell"]) == (["echo {evidence}"], True)


def test_manifest_lists_every_stored_file_except_itself(trusted, actor, py):
    r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))
    manifest = _manifest(trusted, r)
    assert set(manifest) == {"command.json", "stdout.log", "stderr.log", "reports/junit.xml"}
    assert {manifest[n]["media_type"] for n in ("stdout.log", "stderr.log")} == {"text/plain"}
    assert manifest["command.json"]["media_type"] == "application/json"
    assert manifest["reports/junit.xml"]["media_type"] == "application/xml"
    for name, entry in manifest.items():
        path = _dir(trusted, r) / name
        assert (entry["sha256"], entry["size"]) == (canonical.sha256_file(path), path.stat().st_size)
        assert set(entry) == {"sha256", "size", "media_type", "redactions"}


@pytest.mark.parametrize("fmt, body, media_type", [("ctrf", CTRF, "application/json"), ("sarif", SARIF_CLEAN, "application/sarif+json")])
def test_report_media_types(trusted, actor, py, fmt, body, media_type):
    r = _run(trusted, actor, py, WRITE_FILES, body, "{evidence}/out.txt", reports=((fmt, "{evidence}/out.txt"),))
    assert _manifest(trusted, r)["reports/out.txt"]["media_type"] == media_type


def test_evidence_manifest_names_the_files_and_their_ev_ids(trusted, actor, py):
    r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))
    manifest = _manifest(trusted, r)
    record = _record(trusted, r)["evidence_manifest"]
    assert record["sha256"] == canonical.sha256_file(_dir(trusted, r) / "manifest.json")
    assert record["files"] == sorted(manifest)
    assert record["ids"] == {name: ids.ev_id(manifest[name]["sha256"]) for name in manifest}


def test_alert_report_shape(trusted, actor, py):
    r = _run(trusted, actor, py, WRITE_FILES, SARIF_ONE, "{evidence}/a.sarif", reports=(("sarif", "{evidence}/a.sarif"),))
    assert _record(trusted, r)["report"] == {"format": "sarif", "kind": "alerts", "alerts": 1, "runs": 1}
    assert r["tests"] == {"total": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0} and r["status"] == "failed"
    assert _data(trusted, "result.recorded") == []


# --------------------------------------------------------------------------- T14-R11: the execution record

def test_execution_record_has_exactly_the_ruled_keys(trusted, actor, py):
    r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))
    doc = schema.load_schema("events/execution.recorded.schema.json")
    assert doc["additionalProperties"] is False and set(doc["required"]) == set(doc["properties"]) - {"container", "measurements", "suite_script", "attachments"}  # only a container run has the first, only a run that parsed a measurement the second, only `qa script run` the third, only a run with --attach the fourth
    assert set(_data(trusted, "execution.recorded")[0]) == set(doc["required"])
    assert set(_record(trusted, r)) == set(doc["required"]) | {"ingested"}


def test_execution_record_carries_the_run_facts(trusted, actor, py):
    r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "fail", timeout_s=30, scope="full",
                                              category="security"))
    e = _record(trusted, r)
    assert (e["status"], e["reason"], e["strength"], e["classification"]) == ("failed", "assertion", "structured", "deterministic")
    assert (e["exit_code"], e["signal"], e["timed_out"], e["isolation"]) == (1, None, False, "host")
    assert (e["scope"], e["category"], e["activity"], e["attempt_of"]) == ("full", "security", "test-execution-local", None)
    assert (e["environment_id"], e["authorization"], e["independence"]) == ("local", "trusted:local", "I1")
    assert e["actor"] == {"role": "verifier", "skill": "qa-test-execution", "session": actor.session}
    assert e["config_hash"] == config.current_hash(trusted) and e["duration_ms"] >= 0
    assert e["kernel"] == {"version": qa.KERNEL_VERSION, "manifest": None}
    assert e["report"] == {"format": "junit", "kind": "tests", "tests": 1, "failures": 1, "errors": 0, "skipped": 0}
    assert e["env_names"] == sorted(os.environ) and "ingested" in e and e["ingested"] == []


def test_signal_is_recorded(trusted, actor, py):
    r = _run(trusted, actor, py, "import os, signal; os.kill(os.getpid(), signal.SIGTERM)")
    e = _record(trusted, r)
    assert (e["exit_code"], e["signal"]) == (None, 15) and r["reason"] == "nonzero_exit"


@needs_git
def test_truncation_and_git_limitations(trusted, actor, py):
    config.set_value(trusted, actor, "defaults.max_log_mb", 1, APPROVAL)
    code = "import sys; sys.stdout.write('x' * (2**20 + 10)); sys.stderr.write('y' * (2**20 + 10))"
    limitations = _record(trusted, _run(trusted, actor, py, code))["limitations"]
    assert {"not_a_git_repo", "stdout_truncated", "stderr_truncated"} <= set(limitations)


def test_kernel_modified_is_a_limitation(trusted, actor, py, monkeypatch):
    report = {"status": "modified", "source_checkout": False, "manifest_sha256": "sha256:" + "a" * 64,
              "modified": ["qa/x.py"], "missing": [], "extra": []}
    monkeypatch.setattr(integrity, "kernel_integrity", lambda kernel_dir=None: report)
    e = _record(trusted, _run(trusted, actor, py, "pass"))
    assert "kernel_modified" in e["limitations"] and e["kernel"] == {"version": qa.KERNEL_VERSION, "manifest": "sha256:" + "a" * 64}


def test_an_intact_kernel_adds_no_limitation(trusted, actor, py):
    assert "kernel_modified" not in _record(trusted, _run(trusted, actor, py, "pass"))["limitations"]


@needs_git
def test_git_facts_are_read_before_the_run(repo, actor, py):
    r = _run(repo, actor, py, "import pathlib; pathlib.Path('a.txt').write_text('changed')")
    git = _record(repo, r)["git"]
    assert git["dirty"] is False and git["branch"] == "main" and git["commit"]
    assert (repo.root / "a.txt").read_text() == "changed"


def test_blocked_records_also_validate_and_fold(trusted, actor):
    execution.execute(trusted, actor, execution.RunRequest(command=["git", "push"], reports=(("junit", "x.xml"),)))
    assert state.load(trusted)["violations"] == []


# --------------------------------------------------------------------------- T14-R12: the other events

JUNIT_THREE = ('<testsuite>'
               '<testcase classname="c" name="a" time="0.5"/>'
               '<testcase classname="c" name="b"><error message="boom"/></testcase>'
               '<testcase classname="c" name="d"><skipped message="later"/></testcase>'
               '</testsuite>')


def test_one_result_event_per_case_as_parsed(trusted, actor, py):
    r = _run(trusted, actor, py, WRITE_FILES, JUNIT_THREE, "{evidence}/j.xml", reports=(("junit", "{evidence}/j.xml"),))
    data = _data(trusted, "result.recorded")
    assert [(d["test_id"], d["status"], d["failure_kind"], d["skip_reason"], d["flaky"], d["duration_ms"]) for d in data] == [
        ("c::a", "passed", None, None, False, 500), ("c::b", "failed", "error", None, False, None),
        ("c::d", "not_run", None, "later", False, None)]
    assert all(d["execution"] == r["execution"] and d["id"].startswith("RES-") for d in data)
    assert r["tests"] == {"total": 3, "passed": 1, "failed": 0, "errors": 1, "skipped": 1}


def test_results_follow_the_execution_event(trusted, actor, py):
    execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))
    order = [e["type"] for e in ledger.iter_all_events(trusted)]
    assert order.index("execution.recorded") < order.index("result.recorded")


@pytest.mark.parametrize("name", ["execution.recorded", "result.recorded", "result.reclassified", "command.blocked", "report.ingested"])
def test_event_schemas_are_closed(name):
    doc = schema.load_schema("events/%s.schema.json" % name)
    optional = ({"container", "measurements", "suite_script", "attachments"} if name == "execution.recorded"
                else {"totals", "anomalies", "report", "limitations"} if name == "report.ingested" else set())
    assert doc["additionalProperties"] is False and set(doc["required"]) == set(doc["properties"]) - optional


# --------------------------------------------------------------------------- T14-R13: state

def test_execution_and_result_get_their_folded_lists():
    st = _fold(_exe(EXE_A), _res(RES_A, EXE_A))
    assert st["executions"][EXE_A]["ingested"] == [] and st["results"][RES_A]["reclassifications"] == []
    assert st["violations"] == [] and set(st) == set(state.empty_state())


def test_reclassification_folded_before_its_result_still_applies(ws, actor, frozen_now):
    frozen_now.set(T0 + timedelta(seconds=10))
    ledger.append(ws, actor, "execution.recorded", _execution_data(EXE_A))
    ledger.append(ws, actor, "result.recorded", _result_data(RES_A, EXE_A))
    write_event_at(ws, actor, T0, "result.reclassified", _reclassified(RES_A, "blocked"))
    assert ledger.iter_all_events(ws)[0]["type"] == "result.reclassified"
    st = state.load(ws)
    assert st["violations"] == [] and st["results"][RES_A]["status"] == "blocked"


def test_ingest_folded_before_its_execution_still_applies(ws, actor, frozen_now):
    frozen_now.set(T0 + timedelta(seconds=10))
    ledger.append(ws, actor, "execution.recorded", _execution_data(EXE_A))
    event = write_event_at(ws, actor, T0, "report.ingested", _ingested(EXE_A))
    assert ledger.iter_all_events(ws)[0]["type"] == "report.ingested"
    st = state.load(ws)
    assert st["violations"] == [] and st["executions"][EXE_A]["ingested"] == [dict(_ingested(EXE_A), event=event["id"])]


def test_an_ingest_past_the_load_limits_turns_a_recorded_pass_inconclusive():
    # Milestone 4b: the status rule for load_limit_exceeded, applied when a k6 summary ingested later shows it.
    over = dict(_ingested(EXE_A), format="k6", anomalies=["load_limit_exceeded"],
                limitations=["load_limit_exceeded: vus_max.max 12 > max_vus 10 of AUTH-001"])
    st = _fold(("report.ingested", over), _exe(EXE_A), _exe(EXE_B, status="failed", reason="nonzero_exit"),
               _exe(EXE_C), ("report.ingested", dict(over, execution=EXE_B)), ("report.ingested", _ingested(EXE_C)))
    a, b, c = (st["executions"][e] for e in (EXE_A, EXE_B, EXE_C))
    assert (a["status"], a["reason"], a["anomalies"]) == ("inconclusive", "load_limit_exceeded", ["load_limit_exceeded"])
    assert (b["status"], b["reason"], b["anomalies"]) == ("failed", "nonzero_exit", ["load_limit_exceeded"])
    assert (c["status"], c["reason"], c["anomalies"]) == ("passed", None, [])   # an ingest without the anomaly changes nothing
    assert st["violations"] == [] and a["ingested"][0]["limitations"] == over["limitations"]


def test_result_folded_before_its_execution_is_kept_and_counted(ws, actor, frozen_now):
    frozen_now.set(T0 + timedelta(seconds=10))
    ledger.append(ws, actor, "execution.recorded", _execution_data(EXE_A))
    write_event_at(ws, actor, T0, "result.recorded", _result_data(RES_A, EXE_A))
    assert ledger.iter_all_events(ws)[0]["type"] == "result.recorded"
    st = state.load(ws)
    assert st["violations"] == [] and st["tests"]["c::t"][EXE_A]["attempts"] == 1


def test_reclassification_records_from_to_reason_and_evidence():
    st = _fold(_exe(EXE_A), _res(RES_A, EXE_A), ("result.reclassified", _reclassified(RES_A, "blocked")))
    event_id = "EVT-%026d" % 3
    assert st["results"][RES_A]["status"] == "blocked"
    assert st["results"][RES_A]["reclassifications"] == [
        {"event": event_id, "from": "failed", "to": "blocked", "reason": "why", "evidence": [EXE_A]}]


def test_reclassification_decides_on_the_current_status():
    st = _fold(_exe(EXE_A), _res(RES_A, EXE_A),
               ("result.reclassified", _reclassified(RES_A, "blocked")),
               ("result.reclassified", _reclassified(RES_A, "inconclusive")),
               ("result.reclassified", _reclassified(RES_A, "passed")))
    assert st["results"][RES_A]["status"] == "inconclusive"
    assert [(c["from"], c["to"]) for c in st["results"][RES_A]["reclassifications"]] == [("failed", "blocked"), ("blocked", "inconclusive")]
    assert st["violations"] == [{"event": "EVT-%026d" % 5, "kind": "reclassify_not_allowed"}]


@pytest.mark.parametrize("old, new, allowed", [("passed", "inconclusive", True), ("passed", "failed", False), ("failed", "passed", False), ("not_run", "blocked", True)])
def test_reclassification_limits_hold_in_the_fold(old, new, allowed):
    st = _fold(_exe(EXE_A), _res(RES_A, EXE_A, old), ("result.reclassified", _reclassified(RES_A, new)))
    assert st["results"][RES_A]["status"] == (new if allowed else old)
    assert bool(st["violations"]) is not allowed


def test_violation_kinds():
    st = _fold(_exe(EXE_A, status="failed"), _exe(EXE_A, status="passed"),
               _res(RES_A, EXE_A), _res(RES_A, EXE_A, "passed"),
               _res(RES_B, EXE_B),
               ("report.ingested", _ingested(EXE_B)),
               ("result.reclassified", _reclassified(RES_C, "blocked")))
    assert st["violations"] == [
        {"event": "EVT-%026d" % 2, "kind": "duplicate_id"}, {"event": "EVT-%026d" % 4, "kind": "duplicate_id"},
        {"event": "EVT-%026d" % 5, "kind": "unknown_execution"}, {"event": "EVT-%026d" % 6, "kind": "unknown_execution"},
        {"event": "EVT-%026d" % 7, "kind": "unknown_result"}]
    assert st["executions"][EXE_A]["status"] == "failed" and st["results"][RES_A]["status"] == "failed"
    assert RES_B in st["results"]


def test_blocked_command_entries_carry_their_event():
    data = {"execution": EXE_A, "activity": "test-execution-local", "rule_id": "git-write", "reason": "no",
            "command": {"argv": ["git"], "shell": False, "cwd": "."}}
    assert _fold(("command.blocked", data))["blocked_commands"] == [dict(data, event="EVT-%026d" % 1)]


# --------------------------------------------------------------------------- T14-R14: per-test chain views

def test_tests_entry_has_the_ruled_keys():
    entry = _fold(_exe(EXE_A), _res(RES_A, EXE_A))["tests"]["c::t"][EXE_A]
    assert entry == {"result": RES_A, "execution": EXE_A, "attempts": 1, "passes": 0, "ratio": 0.0, "flaky": False,
                     "status": "failed", "reproducible": False}


def test_repeated_test_id_with_fail_then_pass_reads_failed():
    st = _fold(_exe(EXE_A), _res(RES_A, EXE_A, "failed"), _res(RES_B, EXE_A, "passed"))
    entry = st["tests"]["c::t"][EXE_A]
    assert (entry["attempts"], entry["passes"], entry["status"], entry["flaky"]) == (1, 0, "failed", False)
    assert entry["result"] == RES_B   # the chain's latest result in fold order


def test_repeated_test_id_with_pass_then_not_run_reads_passed():
    entry = _fold(_exe(EXE_A), _res(RES_A, EXE_A, "passed"), _res(RES_B, EXE_A, "not_run"))["tests"]["c::t"][EXE_A]
    assert (entry["attempts"], entry["passes"], entry["status"]) == (1, 1, "passed")


def test_flaky_case_in_a_single_attempt_reads_flaky_and_failed():
    entry = _fold(_exe(EXE_A), _res(RES_A, EXE_A, "passed", flaky=True))["tests"]["c::t"][EXE_A]
    assert (entry["attempts"], entry["passes"], entry["ratio"], entry["flaky"], entry["status"]) == (1, 1, 1.0, True, "failed")


def test_all_not_run_has_no_attempts_and_a_null_ratio():
    entry = _fold(_exe(EXE_A), _res(RES_A, EXE_A, "not_run"))["tests"]["c::t"][EXE_A]
    assert (entry["attempts"], entry["ratio"], entry["status"], entry["reproducible"]) == (0, None, "not_run", False)


def test_a_reclassified_result_counts_as_its_new_status():
    st = _fold(_exe(EXE_A), _res(RES_A, EXE_A, "failed"), ("result.reclassified", _reclassified(RES_A, "blocked")))
    entry = st["tests"]["c::t"][EXE_A]
    assert (entry["attempts"], entry["status"]) == (0, "blocked")


def test_results_are_grouped_by_chain_root():
    st = _fold(_exe(EXE_A), _exe(EXE_B, attempt_of=EXE_A), _exe(EXE_C),
               _res(RES_A, EXE_A), _res(RES_B, EXE_B, "passed"), _res(RES_C, EXE_C, "passed"))
    assert set(st["tests"]["c::t"]) == {EXE_A, EXE_C}
    chain = st["tests"]["c::t"][EXE_A]
    assert (chain["attempts"], chain["passes"], chain["ratio"], chain["flaky"], chain["status"]) == (2, 1, 0.5, True, "failed")
    assert (chain["result"], chain["execution"]) == (RES_B, EXE_B)


def test_two_failing_attempts_are_reproducible():
    st = _fold(_exe(EXE_A), _exe(EXE_B, attempt_of=EXE_A), _res(RES_A, EXE_A), _res(RES_B, EXE_B))
    assert st["tests"]["c::t"][EXE_A]["reproducible"] is True


def test_all_attempts_passing_read_passed():
    st = _fold(_exe(EXE_A), _exe(EXE_B, attempt_of=EXE_A), _res(RES_A, EXE_A, "passed"), _res(RES_B, EXE_B, "passed"))
    entry = st["tests"]["c::t"][EXE_A]
    assert (entry["status"], entry["flaky"], entry["ratio"]) == ("passed", False, 1.0)


def test_result_of_an_unknown_execution_stays_out_of_tests():
    st = _fold(_res(RES_A, EXE_B))
    assert RES_A in st["results"] and st["tests"] == {}


def test_flaky_view_has_the_six_keys_for_any_member_of_the_chain():
    st = _fold(_exe(EXE_A), _exe(EXE_B, attempt_of=EXE_A), _res(RES_A, EXE_A), _res(RES_B, EXE_B, "passed"))
    view = execution.flaky_view(st, EXE_B)
    assert view == execution.flaky_view(st, EXE_A)
    assert set(view["c::t"]) == {"attempts", "passes", "ratio", "flaky", "status", "reproducible"}


# --------------------------------------------------------------------------- T14-R15: reclassify

@pytest.fixture
def failed_result(trusted, actor, py):
    r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "fail"))
    return r, next(iter(state.load(trusted)["results"]))


def test_reclassify_returns_event_id_and_status(trusted, actor, failed_result):
    r, result_id = failed_result
    out = execution.reclassify(trusted, actor, result_id, "blocked", "the service was down", [r["execution"]])
    assert set(out) == {"event", "id", "status"} and out["event"].startswith("EVT-")
    assert (out["id"], out["status"]) == (result_id, "blocked")
    assert state.load(trusted)["results"][result_id]["status"] == "blocked"


def test_reclassify_accepts_an_ev_reference(trusted, actor, failed_result):
    r, result_id = failed_result
    ev = _record(trusted, r)["evidence_manifest"]["ids"]["stdout.log"]
    assert execution.reclassify(trusted, actor, result_id, "inconclusive", "bad oracle", [ev])["status"] == "inconclusive"


def test_reclassify_accepts_an_ingested_copys_ev_id(trusted, actor, tmp_path, failed_result):
    r, result_id = failed_result
    other = tmp_path / "x.xml"
    other.write_text(PASS_XML)
    execution.ingest_file(trusted, actor, "junit", other, from_execution=r["execution"])
    ev = _record(trusted, r)["ingested"][0]["ev_id"]
    assert execution.reclassify(trusted, actor, result_id, "not_run", "skipped by hand", [ev])["status"] == "not_run"


@pytest.mark.parametrize("change, why", [
    ({"result_id": "RES-" + "9" * 26}, "unknown_result"),
    ({"new_status": "passed"}, "not_allowed"),
    ({"reason": "   "}, "blank_reason"),
    ({"evidence": []}, "no_evidence"),
    ({"evidence": ["REQ-001"]}, "unknown_reference"),
    ({"evidence": ["EXE-" + "9" * 26]}, "unknown_reference"),
    ({"evidence": ["EV-" + "0" * 12]}, "unknown_reference"),
], ids=["unknown_result", "upgrade", "blank_reason", "no_evidence", "bad_prefix", "unknown_exe", "unknown_ev"])
def test_reclassify_refusals(trusted, actor, failed_result, change, why):
    r, result_id = failed_result
    args = dict({"result_id": result_id, "new_status": "blocked", "reason": "why", "evidence": [r["execution"]]}, **change)
    with pytest.raises(QaError) as e:
        execution.reclassify(trusted, actor, **args)
    assert (e.value.code, e.value.details["why"]) == ("reclassify_refused", why)
    assert state.load(trusted)["results"][result_id]["status"] == "failed"


# --------------------------------------------------------------------------- T14-R16: ingest_file

@pytest.fixture
def base_run(trusted, actor, py):
    return execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))


def test_ingest_unknown_execution_is_refused(trusted, actor, tmp_path):
    with pytest.raises(QaError) as e:
        execution.ingest_file(trusted, actor, "junit", tmp_path / "x.xml", from_execution="EXE-" + "9" * 26)
    assert e.value.code == "unknown_execution"


def test_ingest_bad_file_stores_nothing(trusted, actor, tmp_path, base_run):
    bad = tmp_path / "x.xml"
    bad.write_text("not xml")
    with pytest.raises(ingest.ReportInvalid):
        execution.ingest_file(trusted, actor, "junit", bad, from_execution=base_run["execution"])
    assert not (_dir(trusted, base_run) / "ingested").exists() and _record(trusted, base_run)["ingested"] == []


def test_ingest_applies_the_size_cap(trusted, actor, tmp_path, base_run):
    config.set_value(trusted, actor, "defaults.max_log_mb", 1, APPROVAL)
    big = tmp_path / "big.xml"
    big.write_bytes(b" " * (2**20 + 1))
    with pytest.raises(ingest.ReportInvalid) as e:
        execution.ingest_file(trusted, actor, "junit", big, from_execution=base_run["execution"])
    assert e.value.details["detail"] == "too_large"


def test_ingest_invalid_category_is_refused(trusted, actor, tmp_path, base_run):
    with pytest.raises(QaError) as e:
        execution.ingest_file(trusted, actor, "junit", tmp_path / "x.xml", from_execution=base_run["execution"], category="nope")
    assert e.value.code == "invalid_category"


def test_ingest_returns_the_ruled_keys_and_folds(trusted, actor, tmp_path, base_run):
    other = tmp_path / "x.xml"
    other.write_text(PASS_XML)
    out = execution.ingest_file(trusted, actor, "junit", other, from_execution=base_run["execution"], category="functional")
    assert set(out) == {"event", "execution", "strength", "kind", "total", "findings"}
    assert (out["execution"], out["strength"], out["kind"], out["total"]) == (base_run["execution"], "attested", "tests", 1)
    entry = _record(trusted, base_run)["ingested"][0]
    copy = _dir(trusted, base_run) / "ingested" / "x.xml"
    assert entry["event"] == out["event"] and entry["file"] == "ingested/x.xml" and entry["category"] == "functional"
    assert entry["sha256"] == canonical.sha256_file(copy) and entry["ev_id"] == ids.ev_id(entry["sha256"])
    assert stat.S_IMODE(copy.parent.stat().st_mode) == 0o700


def test_ingest_alert_report_counts_alerts(trusted, actor, tmp_path, base_run):
    other = tmp_path / "x.sarif"
    other.write_text(SARIF_ONE)
    out = execution.ingest_file(trusted, actor, "sarif", other, from_execution=base_run["execution"])
    assert (out["kind"], out["total"]) == ("alerts", 1)


def test_ingesting_a_sarif_report_raises_its_findings(trusted, actor, tmp_path, base_run):  # I6, §8.2
    other = tmp_path / "x.sarif"
    other.write_text(SARIF_ONE)
    out = execution.ingest_file(trusted, actor, "sarif", other, from_execution=base_run["execution"])
    assert out["findings"] == {"opened": 1, "updated": 0}
    found = list(state.load(trusted)["findings"].values())
    assert [(f["category"], f["verification_status"], f["state"]) for f in found] == [("security", "suspected", "open")]
    assert found[0]["evidence"] == [base_run["execution"]]


def test_ingesting_the_same_alert_again_updates_its_finding(trusted, actor, tmp_path, base_run):  # I6
    other = tmp_path / "x.sarif"
    other.write_text(SARIF_ONE)
    execution.ingest_file(trusted, actor, "sarif", other, from_execution=base_run["execution"])
    out = execution.ingest_file(trusted, actor, "sarif", other, from_execution=base_run["execution"])
    assert out["findings"] == {"opened": 0, "updated": 1} and len(state.load(trusted)["findings"]) == 1


def test_an_ingested_alert_takes_the_category_given(trusted, actor, tmp_path, base_run):  # I6
    other = tmp_path / "x.sarif"
    other.write_text(SARIF_ONE)
    execution.ingest_file(trusted, actor, "sarif", other, from_execution=base_run["execution"], category="functional")
    assert [f["category"] for f in state.load(trusted)["findings"].values()] == ["functional"]


def test_an_ingested_alert_is_redacted_before_its_finding_is_recorded(trusted, actor, tmp_path, base_run):  # I6
    secret = "AKIA" + "ABCDEFGHIJKLMNOP"
    other = tmp_path / "x.sarif"
    other.write_text(SARIF_ONE.replace('"text": "m"', '"text": "found %s here"' % secret))
    execution.ingest_file(trusted, actor, "sarif", other, from_execution=base_run["execution"])
    assert not any(secret in entry.read_text() for entry in trusted.path("ledger").iterdir())


def test_ingesting_a_test_report_raises_no_findings(trusted, actor, tmp_path, base_run):  # I6
    other = tmp_path / "x.xml"
    other.write_text(PASS_XML)
    out = execution.ingest_file(trusted, actor, "junit", other, from_execution=base_run["execution"])
    assert out["findings"] == {"opened": 0, "updated": 0} and state.load(trusted)["findings"] == {}


def test_ingest_stores_the_bytes_it_parsed(trusted, actor, tmp_path, base_run, monkeypatch):  # I9: one read, not two
    other = tmp_path / "x.xml"
    other.write_text(PASS_XML)
    original = ingest.read_report

    def read_then_swap(path, limit):
        data = original(path, limit)
        other.write_text('<testsuite><testcase classname="c" name="other"/></testsuite>')
        return data

    monkeypatch.setattr(ingest, "read_report", read_then_swap)
    execution.ingest_file(trusted, actor, "junit", other, from_execution=base_run["execution"])
    assert (_dir(trusted, base_run) / "ingested" / "x.xml").read_text() == PASS_XML


def test_ingest_repeated_basename_gets_a_suffix(trusted, actor, tmp_path, base_run):
    other = tmp_path / "x.xml"
    other.write_text(PASS_XML)
    for _ in range(2):
        execution.ingest_file(trusted, actor, "junit", other, from_execution=base_run["execution"])
    assert [e["file"] for e in _record(trusted, base_run)["ingested"]] == ["ingested/x.xml", "ingested/x-2.xml"]


def test_ingested_copy_is_redacted(trusted, actor, tmp_path, base_run):
    other = tmp_path / "x.xml"
    other.write_text('<testsuite><testcase classname="c" name="t"><system-out>%s</system-out></testcase></testsuite>' % TOKEN)
    execution.ingest_file(trusted, actor, "junit", other, from_execution=base_run["execution"])
    assert TOKEN not in (_dir(trusted, base_run) / "ingested" / "x.xml").read_text()


def test_tampered_manifest_reads_attested(trusted, actor, base_run):
    stored = _dir(trusted, base_run) / "reports" / "junit.xml"
    with open(_dir(trusted, base_run) / "manifest.json", "ab") as handle:
        handle.write(b" ")
    assert execution.ingest_file(trusted, actor, "junit", stored, from_execution=base_run["execution"])["strength"] == "attested"


@pytest.mark.parametrize("how", WHOLE_READ_SAFE)
def test_a_manifest_that_is_not_a_regular_file_reads_attested(trusted, actor, tmp_path, base_run, how):
    stored = _dir(trusted, base_run) / "reports" / "junit.xml"
    replace_file(_dir(trusted, base_run) / "manifest.json", how, tmp_path)
    out = finishes(lambda: execution.ingest_file(trusted, actor, "junit", stored, from_execution=base_run["execution"]))
    assert out["strength"] == "attested"


def test_missing_manifest_reads_attested(trusted, actor, base_run):
    stored = _dir(trusted, base_run) / "reports" / "junit.xml"
    (_dir(trusted, base_run) / "manifest.json").unlink()
    assert execution.ingest_file(trusted, actor, "junit", stored, from_execution=base_run["execution"])["strength"] == "attested"


def test_ingest_into_a_blocked_execution_is_attested_and_verifiable(trusted, actor, tmp_path):
    r = execution.execute(trusted, actor, execution.RunRequest(command=["git", "push"]))
    other = tmp_path / "x.xml"
    other.write_text(PASS_XML)
    assert execution.ingest_file(trusted, actor, "junit", other, from_execution=r["execution"])["strength"] == "attested"
    assert stat.S_IMODE(_dir(trusted, r).stat().st_mode) == 0o700
    assert integrity.verify_evidence(trusted, state.load(trusted)) == []


# --------------------------------------------------------------------------- T14-R19: undeclared files

STORED = {"command.json", "stdout.log", "stderr.log", "manifest.json"}
WRITE_UNDER = "import pathlib, sys; [pathlib.Path(sys.argv[1], name).write_text('x') for name in sys.argv[2:]]"
modes_bind = pytest.mark.skipif(getattr(os, "geteuid", lambda: 0)() == 0, reason="directory modes do not bind this user")


def _undeclared(result):
    return [text for text in result["limitations"] if "undeclared" in text]


def _left(ws, result):
    """Everything in the run's evidence directory, as relative paths."""
    root = _dir(ws, result)
    return {p.relative_to(root).as_posix() for p in root.rglob("*")}


def test_an_undeclared_file_is_removed_with_one_limitation(trusted, actor, py):
    r = _run(trusted, actor, py, WRITE_UNDER, "{evidence}", "a.txt", "b.log")
    assert _left(trusted, r) == STORED
    notes = _undeclared(r)
    assert len(notes) == 1 and notes[0].startswith("2 ") and "report pattern" in notes[0]
    assert _record(trusted, r)["limitations"] == r["limitations"]
    assert integrity.verify_evidence(trusted, state.load(trusted)) == []


def test_a_run_that_leaves_nothing_undeclared_adds_no_limitation(trusted, actor, py):
    assert _undeclared(_run(trusted, actor, py, "pass")) == []


def test_a_raw_report_is_removed_and_not_counted(trusted, actor, py):
    r = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))
    assert _left(trusted, r) == STORED | {"reports", "reports/junit.xml"} and _undeclared(r) == []
    assert not any("could not remove" in text for text in r["limitations"])


def test_only_the_undeclared_files_are_counted(trusted, actor, py):
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "{evidence}/j.xml", "{evidence}/other.txt", reports=(("junit", "{evidence}/j.xml"),))
    assert _left(trusted, r) == STORED | {"reports", "reports/j.xml"}
    assert len(_undeclared(r)) == 1 and _undeclared(r)[0].startswith("1 ")


def test_a_declared_report_too_large_to_store_is_removed_and_not_counted(trusted, actor, py):
    config.set_value(trusted, actor, "defaults.max_log_mb", 1, APPROVAL)
    code = "import sys; open(sys.argv[1], 'wb').write(b' ' * (2**20 + 1))"
    r = _run(trusted, actor, py, code, "{evidence}/big.xml", reports=(("junit", "{evidence}/big.xml"),))
    assert r["reason"] == "report_invalid" and _left(trusted, r) == STORED and _undeclared(r) == []


def test_undeclared_symlinks_are_removed_without_being_followed(trusted, actor, py, tmp_path):
    outside = tmp_path / "outside"
    (outside / "inner").mkdir(parents=True)
    (outside / "kept.txt").write_text("kept")
    (outside / "inner" / "kept.txt").write_text("kept")
    code = ("import os, sys; os.symlink(sys.argv[2], sys.argv[1] + '/to_file'); os.symlink(sys.argv[3], sys.argv[1] + '/to_dir'); "
            "os.symlink(sys.argv[2] + '.gone', sys.argv[1] + '/dangling')")
    r = _run(trusted, actor, py, code, "{evidence}", str(outside / "kept.txt"), str(outside / "inner"))
    assert _left(trusted, r) == STORED and _undeclared(r)[0].startswith("3 ")
    assert (outside / "kept.txt").read_text() == "kept" and (outside / "inner" / "kept.txt").read_text() == "kept"


def test_nested_undeclared_directories_are_removed(trusted, actor, py):
    code = ("import os, pathlib, sys; os.makedirs(sys.argv[1] + '/a/b/c'); pathlib.Path(sys.argv[1], 'a/b/c/deep.txt').write_text('x'); "
            "pathlib.Path(sys.argv[1], 'a/top.txt').write_text('x')")
    r = _run(trusted, actor, py, code, "{evidence}")
    assert _left(trusted, r) == STORED and _undeclared(r)[0].startswith("2 ")


def test_an_empty_undeclared_directory_is_removed_without_a_limitation(trusted, actor, py):
    r = _run(trusted, actor, py, "import os, sys; os.makedirs(sys.argv[1] + '/a/b')", "{evidence}")
    assert _left(trusted, r) == STORED and _undeclared(r) == []


def test_an_undeclared_file_under_reports_goes_and_the_stored_copy_stays(trusted, actor, py):
    code = ("import os, pathlib, sys; os.mkdir(sys.argv[1] + '/reports'); pathlib.Path(sys.argv[1], 'reports/stray.txt').write_text('x'); "
            "pathlib.Path(sys.argv[1], 'j.xml').write_text(sys.argv[2])")
    r = _run(trusted, actor, py, code, "{evidence}", PASS_XML, reports=(("junit", "{evidence}/j.xml"),))
    assert _left(trusted, r) == STORED | {"reports", "reports/j.xml"} and _undeclared(r)[0].startswith("1 ")


def test_a_timed_out_run_is_cleared_too(trusted, actor, tmp_path):
    tool = _stub(tmp_path, "slow-tool", ': > "$1/stray.txt"\nexec sleep 30')
    r = execution.execute(trusted, actor, execution.RunRequest(command=[tool, "{evidence}"], timeout_s=10), grace_s=0.5)
    assert r["reason"] == "timeout" and _left(trusted, r) == STORED and _undeclared(r)[0].startswith("1 ")


@modes_bind
def test_a_file_that_cannot_be_removed_is_named(trusted, actor, py, request):
    code = "import os, pathlib, sys; d = pathlib.Path(sys.argv[1], 'locked'); d.mkdir(); (d / 'stuck.txt').write_text('x'); os.chmod(str(d), 0o500)"
    r = _run(trusted, actor, py, code, "{evidence}")
    locked = _dir(trusted, r) / "locked"
    request.addfinalizer(lambda: locked.chmod(0o700))
    assert any("locked/stuck.txt" in text and "could not remove" in text for text in r["limitations"])
    assert (locked / "stuck.txt").exists() and _undeclared(r) == [] and r["status"] == "passed"


@modes_bind
def test_a_directory_that_cannot_be_removed_is_named(trusted, actor, py, request):
    code = "import os, pathlib, sys; d = pathlib.Path(sys.argv[1], 'closed'); d.mkdir(); (d / 'inside.txt').write_text('x'); os.chmod(str(d), 0)"
    r = _run(trusted, actor, py, code, "{evidence}")
    closed = _dir(trusted, r) / "closed"
    request.addfinalizer(lambda: closed.chmod(0o700))
    assert any("closed" in text and "could not remove" in text for text in r["limitations"]) and r["status"] == "passed"


@pytest.fixture
def case_insensitive(tmp_path):
    """Skips where the filesystem tells names apart by case."""
    (tmp_path / "Probe").touch()
    if not (tmp_path / "probe").exists():
        pytest.skip("this filesystem tells names apart by case")


def test_a_reports_directory_spelled_in_another_case_keeps_the_stored_copy(trusted, actor, py):
    code = "import os, pathlib, sys; os.mkdir(sys.argv[1] + '/Reports'); pathlib.Path(sys.argv[1], 'j.xml').write_text(sys.argv[2])"
    r = _run(trusted, actor, py, code, "{evidence}", PASS_XML, reports=(("junit", "{evidence}/j.xml"),))
    assert (r["status"], r["strength"]) == ("passed", "structured") and _undeclared(r) == []
    assert integrity.verify_evidence(trusted, state.load(trusted)) == []


def test_a_report_matched_in_another_case_is_not_counted(trusted, actor, py, case_insensitive):
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "{evidence}/J.xml", reports=(("junit", "{evidence}/j.xml"),))
    assert (r["status"], r["strength"]) == ("passed", "structured") and _undeclared(r) == []


# --------------------------------------------------------------------------- T14-R20: a damaged evidence directory

DESTROY_EVIDENCE = {
    "deleted": "import shutil, sys; shutil.rmtree(sys.argv[1])",
    "replaced_by_a_file": "import shutil, sys; shutil.rmtree(sys.argv[1]); open(sys.argv[1], 'w').write('x')",
    "replaced_by_a_symlink": "import os, shutil, sys; shutil.rmtree(sys.argv[1]); os.symlink(sys.argv[2], sys.argv[1])",
}


def _repaired(result):
    return [text for text in result["limitations"] if "repaired" in text]


def _is_private_directory(path):
    mode = os.lstat(path).st_mode
    return stat.S_ISDIR(mode) and stat.S_IMODE(mode) == 0o700


def _refuse_unlink(monkeypatch, refused):
    """``os.unlink`` raises for the paths ``refused(path)`` picks."""
    real = os.unlink

    def unlink(path, *args, **kwargs):
        if refused(os.fspath(path)):
            raise PermissionError(13, "refused", os.fspath(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)


@pytest.mark.parametrize("how", sorted(DESTROY_EVIDENCE))
def test_a_destroyed_evidence_directory_is_rebuilt_and_the_run_recorded(trusted, actor, py, tmp_path, how):
    outside = tmp_path / "outside"
    outside.mkdir()
    r = _run(trusted, actor, py, DESTROY_EVIDENCE[how], "{evidence}", str(outside), reports=(("junit", "{evidence}/j.xml"),))
    assert (r["status"], r["reason"]) == ("inconclusive", "report_missing")
    assert _is_private_directory(_dir(trusted, r)) and _left(trusted, r) == STORED
    assert len(_repaired(r)) == 1 and _record(trusted, r)["limitations"] == r["limitations"]
    assert _record(trusted, r)["reports"][0]["error"] == "report_missing"
    assert list(outside.iterdir()) == [] and integrity.verify_evidence(trusted, state.load(trusted)) == []


def test_a_symlink_planted_as_reports_is_removed_and_never_written_through(trusted, actor, py, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    code = "import os, pathlib, sys; os.symlink(sys.argv[2], sys.argv[1] + '/reports'); pathlib.Path(sys.argv[1], 'j.xml').write_text(sys.argv[3])"
    r = _run(trusted, actor, py, code, "{evidence}", str(outside), PASS_XML, reports=(("junit", "{evidence}/j.xml"),))
    assert (r["status"], r["strength"]) == ("passed", "structured")
    assert _is_private_directory(_dir(trusted, r) / "reports") and (_dir(trusted, r) / "reports" / "j.xml").read_text() == PASS_XML
    assert list(outside.iterdir()) == [] and len(_repaired(r)) == 1


def test_a_report_behind_a_planted_reports_symlink_reads_missing(trusted, actor, py, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    code = "import os, pathlib, sys; os.symlink(sys.argv[2], sys.argv[1] + '/reports'); pathlib.Path(sys.argv[1], 'reports', 'j.xml').write_text(sys.argv[3])"
    r = _run(trusted, actor, py, code, "{evidence}", str(outside), PASS_XML, reports=(("junit", "{evidence}/reports/j.xml"),))
    assert (r["status"], r["reason"]) == ("inconclusive", "report_missing")
    assert (outside / "j.xml").read_text() == PASS_XML and _left(trusted, r) == STORED


def test_a_file_planted_as_reports_reads_missing(trusted, actor, py):
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "{evidence}/reports", reports=(("junit", "{evidence}/reports"),))
    assert (r["status"], r["reason"]) == ("inconclusive", "report_missing")
    assert len(_repaired(r)) == 1 and _left(trusted, r) == STORED


@pytest.mark.parametrize("mode", [0o755, 0o500, 0])
def test_a_changed_evidence_directory_mode_is_set_back(trusted, actor, py, mode):
    code = "import os, pathlib, sys; pathlib.Path(sys.argv[1], 'j.xml').write_text(sys.argv[2]); os.chmod(sys.argv[1], int(sys.argv[3]))"
    r = _run(trusted, actor, py, code, "{evidence}", PASS_XML, str(mode), reports=(("junit", "{evidence}/j.xml"),))
    assert (r["status"], r["strength"]) == ("passed", "structured")
    assert _is_private_directory(_dir(trusted, r)) and len(_repaired(r)) == 1


def test_an_untouched_evidence_directory_is_not_reported_as_repaired(trusted, actor, py):
    assert _repaired(execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))) == []


@pytest.mark.parametrize("name", sorted(STORED))
def test_a_directory_occupying_a_stored_name_is_removed_and_the_file_written(trusted, actor, py, name):
    code = "import os, pathlib, sys; os.makedirs(sys.argv[1] + '/' + sys.argv[2] + '/inner'); pathlib.Path(sys.argv[1], sys.argv[2], 'inner', 'x').write_text('x')"
    r = _run(trusted, actor, py, code, "{evidence}", name)
    assert stat.S_ISREG(os.lstat(_dir(trusted, r) / name).st_mode) and _left(trusted, r) == STORED
    assert _undeclared(r)[0].startswith("1 ") and r["status"] == "passed"
    assert integrity.verify_evidence(trusted, state.load(trusted)) == []


@pytest.mark.parametrize("name", sorted(STORED))
def test_a_symlink_occupying_a_stored_name_is_replaced_and_never_written_through(trusted, actor, py, tmp_path, name):
    target = tmp_path / "target.txt"
    target.write_text("kept")
    r = _run(trusted, actor, py, "import os, sys; os.symlink(sys.argv[3], sys.argv[1] + '/' + sys.argv[2])", "{evidence}", name, str(target))
    assert stat.S_ISREG(os.lstat(_dir(trusted, r) / name).st_mode) and target.read_text() == "kept"
    assert integrity.verify_evidence(trusted, state.load(trusted)) == []


@modes_bind
@pytest.mark.parametrize("name", ["stdout.log", "manifest.json"])
def test_an_unremovable_directory_on_a_stored_name_still_records_the_run(trusted, actor, py, request, name):
    code = "import os, pathlib, sys; d = pathlib.Path(sys.argv[1], sys.argv[2]); d.mkdir(); (d / 'x').write_text('x'); os.chmod(str(d), 0o500)"
    r = _run(trusted, actor, py, code, "{evidence}", name)
    occupied = _dir(trusted, r) / name
    request.addfinalizer(lambda: occupied.chmod(0o700))
    assert _record(trusted, r)["status"] == "passed"
    assert any(name + "/x" in text and "could not remove" in text for text in r["limitations"])
    assert any(text.startswith(name) and "could not be stored" in text for text in r["limitations"])


def test_a_symlink_that_cannot_be_removed_is_never_written_through(trusted, actor, py, tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious.txt").write_text("kept")
    evidence_root = str(trusted.path("evidence"))
    _refuse_unlink(monkeypatch, lambda path: os.path.dirname(path) == evidence_root)
    code = DESTROY_EVIDENCE["replaced_by_a_symlink"] + "; open(sys.argv[1] + '/j.xml', 'w').write(sys.argv[3])"
    r = _run(trusted, actor, py, code, "{evidence}", str(outside), PASS_XML, reports=(("junit", "{evidence}/j.xml"),))
    assert sorted(p.name for p in outside.iterdir()) == ["j.xml", "precious.txt"] and (outside / "precious.txt").read_text() == "kept"
    assert any("could not be repaired" in text for text in r["limitations"]) and r["reason"] == "report_invalid"
    assert _record(trusted, r)["reports"][0]["files"] == []
    assert any(p.kind == "missing" for p in integrity.verify_evidence(trusted, state.load(trusted)))


def test_a_reports_symlink_that_cannot_be_removed_is_never_written_through(trusted, actor, py, tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    outside.mkdir()
    _refuse_unlink(monkeypatch, lambda path: os.path.basename(path) == "reports")
    code = "import os, pathlib, sys; os.symlink(sys.argv[2], sys.argv[1] + '/reports'); pathlib.Path(sys.argv[1], 'j.xml').write_text(sys.argv[3])"
    r = _run(trusted, actor, py, code, "{evidence}", str(outside), PASS_XML, reports=(("junit", "{evidence}/j.xml"),))
    assert (r["status"], r["reason"]) == ("inconclusive", "report_invalid") and list(outside.iterdir()) == []
    assert any("reports" in text and "could not remove" in text for text in r["limitations"])


def test_a_tree_too_deep_for_the_interpreter_still_records_the_run(trusted, actor, py):
    code = "import os, sys; os.makedirs(sys.argv[1] + '/a' * int(sys.argv[2]))"
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(len(inspect.stack()) + 200)
    try:
        r = _run(trusted, actor, py, code, "{evidence}", "300", reports=(("junit", "{evidence}/**/*.xml"),))
    finally:
        sys.setrecursionlimit(limit)
    assert (r["status"], r["reason"]) == ("inconclusive", "report_missing") and _left(trusted, r) == STORED


# --------------------------------------------------------------------------- T14-R21: text UTF-8 cannot encode

ODD = "a\udcffb"
ODD_RECORDED = "a\\udcffb"


@pytest.fixture
def byte_names(tmp_path):
    """Skips where the filesystem refuses a file name that is not UTF-8, as APFS does."""
    probe = os.fsencode(tmp_path) + b"/probe\xff"
    try:
        os.close(os.open(probe, os.O_CREAT | os.O_WRONLY, 0o600))
    except OSError:
        pytest.skip("this filesystem refuses file names that are not UTF-8")
    os.unlink(probe)


def _basename_is_odd(monkeypatch, name=ODD + ".xml"):
    """``os.path.basename`` answers as the OS would for a file whose name is not UTF-8."""
    real = os.path.basename
    monkeypatch.setattr(os.path, "basename", lambda p: name if str(p).endswith("raw.xml") else real(p))


@pytest.mark.parametrize("field, code", [("argv", "invalid_command"), ("shell", "invalid_command"), ("pattern", "invalid_command"),
                                         ("attempt_of", "invalid_command"), ("cwd", "invalid_cwd")])
def test_request_text_utf8_cannot_encode_is_refused_before_anything_runs(trusted, actor, py, tmp_path, field, code):
    marker = tmp_path / "ran"
    command = py.argv(_touch(marker))
    changes = {
        "argv": {"command": command + [ODD]},
        "shell": {"command": shlex.join(command + [ODD]), "shell": True},
        "pattern": {"command": command, "reports": (("junit", ODD + ".xml"),)},
        "attempt_of": {"command": command, "attempt_of": ODD},
        "cwd": {"command": command, "cwd": ODD},
    }[field]
    before = len(ledger.iter_all_events(trusted))
    assert _refusal(trusted, actor, **changes).code == code and not marker.exists()
    assert len(ledger.iter_all_events(trusted)) == before


def test_a_cwd_utf8_cannot_encode_is_refused_on_a_filesystem_that_allows_it(trusted, actor, py, byte_names):
    os.mkdir(os.fsencode(trusted.root) + b"/a\xffb")
    assert _refusal(trusted, actor, command=py.argv("pass"), cwd=ODD).code == "invalid_cwd"


def test_a_cwd_utf8_cannot_encode_is_refused_even_when_the_directory_exists(trusted, actor, py, monkeypatch):
    real = os.path.isdir
    monkeypatch.setattr(os.path, "isdir", lambda path: str(path).endswith(ODD) or real(path))
    refusal = _refusal(trusted, actor, command=py.argv("pass"), cwd=ODD)
    assert refusal.code == "invalid_cwd" and refusal.details["cwd"] == ODD_RECORDED


def test_env_names_are_recorded_with_backslashreplace(trusted, actor, py):
    r = _run(trusted, actor, py, "pass", environ={**os.environ, "QA_" + ODD: "x"})
    names = _record(trusted, r)["env_names"]
    assert "QA_" + ODD_RECORDED in names and names == sorted(names)


def test_env_values_are_recorded_with_backslashreplace(trusted, actor, py):
    r = _run(trusted, actor, py, "pass", environ={**os.environ, "CI": ODD, "NODE_ENV": ODD})
    assert _record(trusted, r)["env_values"] == {"CI": ODD_RECORDED, "NODE_ENV": ODD_RECORDED}


def test_the_recorded_cwd_is_escaped_when_a_symlink_leads_to_such_a_name(trusted, actor, py, byte_names):
    os.mkdir(os.fsencode(trusted.root) + b"/a\xffb")
    (trusted.root / "link").symlink_to(os.fsdecode(b"a\xffb"))
    assert _record(trusted, _run(trusted, actor, py, "pass", cwd="link"))["command"]["cwd"] == ODD_RECORDED


def test_the_recorded_cwd_is_escaped_when_the_os_answers_with_such_a_name(trusted, actor, py, monkeypatch):
    real = os.path.relpath
    monkeypatch.setattr(os.path, "relpath", lambda path, start=None: ODD if path == start else real(path, start))
    assert _record(trusted, _run(trusted, actor, py, "pass"))["command"]["cwd"] == ODD_RECORDED


def test_a_stored_report_name_is_escaped_on_a_filesystem_that_allows_it(trusted, actor, py, byte_names):
    code = "import os, sys; fd = os.open(os.fsencode(sys.argv[1]) + b'/a\\xffb.xml', os.O_CREAT | os.O_WRONLY); os.write(fd, sys.argv[2].encode()); os.close(fd)"
    r = _run(trusted, actor, py, code, "{evidence}", PASS_XML, reports=(("junit", "{evidence}/*.xml"),))
    name = ODD_RECORDED + ".xml"
    assert (r["status"], r["strength"]) == ("passed", "structured") and "reports/" + name in _manifest(trusted, r)
    assert (_dir(trusted, r) / "reports" / name).exists() and integrity.verify_evidence(trusted, state.load(trusted)) == []


def test_a_stored_report_name_is_escaped_when_the_os_answers_with_such_a_name(trusted, actor, py, monkeypatch):
    _basename_is_odd(monkeypatch)
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "{evidence}/raw.xml", reports=(("junit", "{evidence}/raw.xml"),))
    name = ODD_RECORDED + ".xml"
    assert (r["status"], r["strength"]) == ("passed", "structured") and "reports/" + name in _manifest(trusted, r)
    assert (_dir(trusted, r) / "reports" / name).exists() and _record(trusted, r)["reports"][0]["files"] == ["reports/" + name]
    assert integrity.verify_evidence(trusted, state.load(trusted)) == []


def test_a_secret_holding_such_text_is_redacted_from_a_stored_report_name(trusted, actor, py, monkeypatch):
    secret = "hunter22" + "\udcff"
    _basename_is_odd(monkeypatch, secret + ".xml")
    r = _run(trusted, actor, py, WRITE_FILES, PASS_XML, "{evidence}/raw.xml", reports=(("junit", "{evidence}/raw.xml"),),
             environ={**os.environ, "API_TOKEN": secret})
    assert (r["status"], r["strength"]) == ("passed", "structured")
    assert not any("hunter22" in name for name in _manifest(trusted, r))


def test_a_limitation_naming_such_a_report_is_escaped_too(trusted, actor, py, monkeypatch):
    config.set_value(trusted, actor, "defaults.max_log_mb", 1, APPROVAL)
    _basename_is_odd(monkeypatch)
    code = "import sys; open(sys.argv[1], 'wb').write(b' ' * (2**20 + 1))"
    r = _run(trusted, actor, py, code, "{evidence}/raw.xml", reports=(("junit", "{evidence}/raw.xml"),))
    assert r["reason"] == "report_invalid" and any(ODD_RECORDED in text for text in _record(trusted, r)["limitations"])


def test_a_secret_holding_such_text_is_redacted_from_a_limitation_naming_the_report(trusted, actor, py, monkeypatch):
    config.set_value(trusted, actor, "defaults.max_log_mb", 1, APPROVAL)
    secret = "hunter22" + "\udcff"
    _basename_is_odd(monkeypatch, secret + ".xml")
    code = "import sys; open(sys.argv[1], 'wb').write(b' ' * (2**20 + 1))"
    r = _run(trusted, actor, py, code, "{evidence}/raw.xml", reports=(("junit", "{evidence}/raw.xml"),),
             environ={**os.environ, "API_TOKEN": secret})
    assert r["reason"] == "report_invalid" and any("over the defaults.max_log_mb" in text for text in r["limitations"])
    assert not any("hunter22" in text for text in _record(trusted, r)["limitations"])


def test_an_ingested_report_name_is_escaped_on_a_filesystem_that_allows_it(trusted, actor, tmp_path, base_run, byte_names):
    raw = os.fsencode(tmp_path) + b"/a\xffb.xml"
    with open(raw, "w") as handle:
        handle.write(PASS_XML)
    execution.ingest_file(trusted, actor, "junit", os.fsdecode(raw), from_execution=base_run["execution"])
    assert _record(trusted, base_run)["ingested"][0]["file"] == "ingested/" + ODD_RECORDED + ".xml"


def test_an_ingested_report_name_is_escaped_when_the_os_answers_with_such_a_name(trusted, actor, tmp_path, base_run, monkeypatch):
    other = tmp_path / "raw.xml"
    other.write_text(PASS_XML)
    _basename_is_odd(monkeypatch)
    execution.ingest_file(trusted, actor, "junit", other, from_execution=base_run["execution"])
    assert _record(trusted, base_run)["ingested"][0]["file"] == "ingested/" + ODD_RECORDED + ".xml"


# --------------------------------------------------------------------------- reports that may be one file on disk

FAIL_XML = '<testsuite><testcase classname="c" name="a"><failure/></testcase></testsuite>'
NFC_NAME, NFD_NAME = "résultat.xml", "résultat.xml"
# Each pair is one file on a filesystem that ignores normalization and folds case in full, as APFS does.
ONE_FILE_ON_SOME_FILESYSTEMS = [(NFC_NAME, NFD_NAME), ("J.xml", "j.xml"), ("straße.xml", "strasse.xml"),
                                ("ﬁle.xml", "file.xml"), ("ſ.xml", "s.xml"), ("ς.xml", "σ.xml")]
WRITE_TWO_REPORTS = ("import os, pathlib, sys; evidence, first, second, failing, passing = sys.argv[1:6]; "
                     "os.mkdir(evidence + '/a'); os.mkdir(evidence + '/b'); "
                     "pathlib.Path(evidence, 'a', first).write_text(failing); pathlib.Path(evidence, 'b', second).write_text(passing)")


def _two_reports(ws, actor, py, first, second):
    """A failing report in a/ and a passing one in b/, both matched by one pattern."""
    return _run(ws, actor, py, WRITE_TWO_REPORTS, "{evidence}", first, second, FAIL_XML, PASS_XML,
                reports=(("junit", "{evidence}/*/*.xml"),))


def _suffixed(name):
    stem, extension = os.path.splitext(name)
    return "%s-2%s" % (stem, extension)


@pytest.fixture
def normalization_insensitive(tmp_path):
    """Skips where the filesystem tells the NFC and NFD spellings of a name apart."""
    (tmp_path / NFC_NAME).touch()
    if not (tmp_path / NFD_NAME).exists():
        pytest.skip("this filesystem tells normalization forms apart")


def test_a_failing_report_is_not_lost_to_a_name_differing_only_by_normalization(trusted, actor, py, normalization_insensitive):
    r = _two_reports(trusted, actor, py, NFC_NAME, NFD_NAME)
    assert (r["status"], r["tests"]["total"], r["tests"]["failed"]) == ("failed", 2, 1)
    assert {(item["test_id"], item["status"]) for item in state.load(trusted)["results"].values()} == {("c::a", "failed"), ("c::t", "passed")}
    assert integrity.verify_evidence(trusted, state.load(trusted)) == []


@pytest.mark.parametrize("first, second", ONE_FILE_ON_SOME_FILESYSTEMS)
def test_reports_that_may_be_one_file_are_stored_apart(trusted, actor, py, first, second):
    r = _two_reports(trusted, actor, py, first, second)
    assert _record(trusted, r)["reports"][0]["files"] == ["reports/" + first, "reports/" + _suffixed(second)]
    assert (r["status"], r["tests"]["total"], r["tests"]["failed"]) == ("failed", 2, 1)
    assert integrity.verify_evidence(trusted, state.load(trusted)) == []


@pytest.mark.parametrize("first, second", ONE_FILE_ON_SOME_FILESYSTEMS)
def test_ingested_reports_that_may_be_one_file_are_kept_apart(trusted, actor, tmp_path, base_run, first, second):
    for folder, name in (("a", first), ("b", second)):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / name).write_text(PASS_XML)
        execution.ingest_file(trusted, actor, "junit", tmp_path / folder / name, from_execution=base_run["execution"])
    assert [item["file"] for item in _record(trusted, base_run)["ingested"]] == ["ingested/" + first, "ingested/" + _suffixed(second)]


# --------------------------------------------------------------------------- CPU count and memory (T14-R22)

def _host_facts(environment):
    return {key: environment[key] for key in ("cpu_count", "memory_bytes")}


def test_a_run_records_the_cpu_count_and_memory(trusted, actor, py):
    r = _run(trusted, actor, py, "pass")
    assert _host_facts(_record(trusted, r)["environment"]) == _host_facts(envinfo.host_facts())


def test_a_blocked_run_records_the_cpu_count_and_memory(trusted, actor):
    r = execution.execute(trusted, actor, execution.RunRequest(command=["git", "push"]))
    assert r["status"] == "blocked" and _host_facts(_record(trusted, r)["environment"]) == _host_facts(envinfo.host_facts())


# --------------------------------------------------------------------------- final review: I1, I7

def _ledger_text(ws):
    return b"".join(p.read_bytes() for p in ws.path("ledger").iterdir()).decode("utf-8")


@pytest.mark.parametrize("command,shell", [
    (["tool", "--password", "s3cr3t-word-1"], False),
    (["tool", "--api-key", "s3cr3t-word-1"], False),
    (["tool", "--token=s3cr3t-word-1"], False),
    (["sh", "-c", "tool --secret s3cr3t-word-1"], False),
    ("tool --password s3cr3t-word-1", True),
    ("tool --token 's3cr3t-word-1' | cat", True),
    ('tool --secret="s3cr3t-word-1"', True),
])
def test_a_secret_the_guard_detected_never_reaches_the_ledger(trusted, actor, command, shell):
    r = execution.execute(trusted, actor, execution.RunRequest(command=command, shell=shell))
    assert (r["status"], r["reason"]) == ("blocked", "policy_denied")
    assert "s3cr3t-word-1" not in _ledger_text(trusted)
    assert "[REDACTED:secret_flag:" in " ".join(state.load(trusted)["executions"][r["execution"]]["command"]["argv"])


def test_masking_leaves_the_rest_of_the_command_alone(trusted, actor):
    r = execution.execute(trusted, actor, execution.RunRequest(command=["tool", "--token", "s3cr3t-word-1", "--verbose", "x"]))
    argv = state.load(trusted)["executions"][r["execution"]]["command"]["argv"]
    assert (argv[0], argv[1], argv[3:]) == ("tool", "--token", ["--verbose", "x"])


def test_a_flag_before_another_flag_masks_nothing(trusted, actor, py):
    r = execution.execute(trusted, actor, execution.RunRequest(command=py.argv("pass", "--token", "--verbose")))
    assert state.load(trusted)["executions"][r["execution"]]["command"]["argv"][-2:] == ["--token", "--verbose"]


def _db_write_grant(ws, actor, environment="local"):
    return authz.grant(ws, actor, environment_id=environment, targets=[], activities=["db-write"],
                       limits={"db-write": {"backup_statement": "snapshot taken"}}, approval="ok",
                       expires_at=ids.now_utc() + timedelta(days=1))


def test_a_grant_on_local_does_not_reach_an_undeclared_dsn(trusted, actor):
    _db_write_grant(trusted, actor)
    r = execution.execute(trusted, actor, execution.RunRequest(command=["alembic", "-x", "url=postgres://db.prod.example/app", "upgrade", "head"]))
    assert (r["status"], r["reason"]) == ("blocked", "policy_denied")


def test_a_declared_dsn_host_is_authorized_on_its_own_environment(trusted, actor, tmp_path):
    cfg = config.load_config(trusted)
    cfg["environments"].append({"id": "stg", "class": "staging", "base_urls": ["postgres://db.stg.example"]})
    config.write_config(trusted, cfg)
    config.accept(trusted, actor, "ok")
    _db_write_grant(trusted, actor)   # covers local only
    r = execution.execute(trusted, actor, execution.RunRequest(command=["alembic", "-x", "url=postgres://db.stg.example/app", "upgrade", "head"]))
    assert (r["status"], r["reason"]) == ("blocked", "not_authorized")


def test_a_dsn_variable_resolves_to_its_environment(trusted, actor):
    cfg = config.load_config(trusted)
    cfg["environments"].append({"id": "prod", "class": "production", "base_urls": [], "dsn_env": "PROD_DSN"})
    config.write_config(trusted, cfg)
    config.accept(trusted, actor, "ok")
    _db_write_grant(trusted, actor)
    r = execution.execute(trusted, actor, execution.RunRequest(command='psql "$PROD_DSN" -c "UPDATE t SET a = 1 WHERE b = 2"', shell=True))
    assert (r["status"], r["reason"]) == ("blocked", "policy_denied")


def test_unlisted_static_analysis_needs_trust(ws, actor, py, tmp_path):
    config.record_initialized(ws, actor)
    marker = tmp_path / "ran"
    r = execution.execute(ws, actor, execution.RunRequest(command=py.argv("open(%r, 'w')" % str(marker)), activity="static-analysis"))
    assert (r["status"], r["reason"]) == ("blocked", "not_authorized") and not marker.exists()


def test_unlisted_static_analysis_is_checked_for_drift(trusted, actor, py):
    _drift(trusted)
    r = execution.execute(trusted, actor, execution.RunRequest(command=py.argv("pass"), activity="static-analysis"))
    assert r["reason"] == "config_drift"


# --------------------------------------------------------------------------- final review: M7

SPACED = "/tmp/My Skills/ev"


@pytest.mark.parametrize("template,expected", [
    ("cat {evidence}/r", "cat '/tmp/My Skills/ev'/r"),
    ('cat "{evidence}/r"', 'cat "/tmp/My Skills/ev/r"'),
    ("cat '{evidence}/r'", "cat '/tmp/My Skills/ev/r'"),
    ("cat \"a\" {evidence}/r", "cat \"a\" '/tmp/My Skills/ev'/r"),
    ("echo \"it's\" '{evidence}'", "echo \"it's\" '/tmp/My Skills/ev'"),
    ("echo \\\" {evidence}", "echo \\\" '/tmp/My Skills/ev'"),
], ids=["bare", "double", "single", "after_a_closed_quote", "apostrophe_inside_quotes", "escaped_quote"])
def test_the_evidence_path_is_quoted_for_where_it_stands(template, expected):
    assert execution._concrete_command(execution.RunRequest(command=template, shell=True), SPACED) == expected


@pytest.mark.parametrize("directory,word", [('/x/a"b', '"/x/a\\"b"'), ("/x/a$b", '"/x/a\\$b"'), ("/x/a`b", '"/x/a\\`b"'), ("/x/a\\b", '"/x/a\\\\b"')],
                         ids=["quote", "dollar", "backtick", "backslash"])
def test_double_quotes_escape_what_the_shell_would_read(directory, word):
    assert execution._concrete_command(execution.RunRequest(command='cat "{evidence}"', shell=True), directory) == "cat " + word


def test_an_apostrophe_is_spliced_inside_single_quotes():
    assert execution._concrete_command(execution.RunRequest(command="cat '{evidence}'", shell=True), "/x/it's") == "cat '/x/it'\\''s'"


def test_a_double_quoted_evidence_path_reaches_the_report(trusted, actor, py):  # the workspace path has a space in it
    command = " ".join(shlex.quote(word) for word in py.argv(WRITE_JUNIT)) + ' "{evidence}/junit.xml" pass'
    r = execution.execute(trusted, actor, execution.RunRequest(command=command, shell=True, reports=(("junit", "{evidence}/junit.xml"),)))
    assert r["status"] == "passed" and r["tests"]["total"] == 1


# --------------------------------------------------------------------------- a run's own service and db-ephemeral (5b)

FIXTURE_PG = {"id": "fixture-pg", "class": "ephemeral", "ephemeral_basis": "user-declared", "dsn_env": "QA_FIXTURE_DSN",
              "base_urls": ["http://192.0.2.7"]}
CREATE_TABLE = 'psql "$QA_FIXTURE_DSN" -X -q -v ON_ERROR_STOP=1 -c "CREATE TABLE probe (id int)"'
SUITE_CREATED_ENTRY = {"activity": "db-ephemeral", "environment": "fixture-pg", "authorization": "standing:fixture-pg",
                       "basis": "suite-created"}


def _fixture_pg_config(ws, actor, extra=()):
    """``ws`` initialised, with fixture-pg declared and a standing authorization for its tests and db-ephemeral (and
    ``extra`` activities)."""
    config.record_initialized(ws, actor)
    cfg = config.load_config(ws)
    cfg["environments"].append(dict(FIXTURE_PG))
    cfg["standing_authorizations"].append({"environment": "fixture-pg",
                                           "activities": ["test-execution-local", "db-ephemeral", *extra]})
    config.write_config(ws, cfg)
    config.accept(ws, actor, "ok")
    return ws


def _db_run(ws, actor, **over):
    import test_run_container as daemon

    fields = dict(command=CREATE_TABLE, shell=True, activity="db-ephemeral", environment="fixture-pg", container=daemon.IMAGE,
                  service=daemon.SERVICE, service_run=daemon.SERVE)
    fields.update(over)
    result = execution.execute(ws, actor, execution.RunRequest(**fields))
    return result, state.load(ws)["executions"][result["execution"]]


def _db_entries(record):
    return [entry for entry in record["authorizations"] if entry["activity"] == "db-ephemeral"]


def test_service_run_records_the_suite_created_basis_on_its_db_ephemeral_authorization(ws, actor, fake_engine, tmp_path):
    """Supersedes deviation 79: a run that starts its own service, in a container, naming loopback hosts only, records its
    db-ephemeral authorization as suite-created, with the service's ID and its removal; a CI-pinned workspace allows
    db-ephemeral on that basis only."""
    import test_run_container as daemon

    daemon.answer_with_a_service(daemon.answer_as_a_daemon(fake_engine))
    _fixture_pg_config(ws, actor)
    result, record = _db_run(ws, actor)
    assert (result["status"], result["reason"]) == ("passed", None), result
    assert _db_entries(record) == [SUITE_CREATED_ENTRY]
    assert all("basis" not in entry for entry in record["authorizations"] if entry["activity"] != "db-ephemeral")
    service = record["container"]["service"]
    assert (service["container_id"], service["removed"]) == (daemon.SVC_ID, True)
    assert not any(text.startswith("service_not_removed") for text in record["limitations"])
    # Without its own service, or naming a host past loopback, the run is authorized on the declared basis alone.
    declared = {k: v for k, v in SUITE_CREATED_ENTRY.items() if k != "basis"}
    _result, record = _db_run(ws, actor, service=None, service_run=None)
    assert record["status"] != "blocked" and _db_entries(record) == [declared], record["limitations"]
    _result, record = _db_run(ws, actor, service_run="echo http://192.0.2.7/ready; " + daemon.SERVE)
    assert record["status"] != "blocked" and _db_entries(record) == [declared], record["limitations"]
    # A CI-pinned workspace on the same configuration: the service run is allowed on its basis, the bare run is not.
    root = tmp_path / "pinned"
    (root / ".qa").mkdir(parents=True)
    (root / ".qa" / "config.json").write_bytes(ws.path("config.json").read_bytes())
    from qa import ci

    assert ci.begin(root, actor, config_hash=config.current_hash(ws), environ={})["matched"] is True
    pinned = workspace.init_workspace(root)[0]
    result, record = _db_run(pinned, actor)
    assert (result["status"], _db_entries(record)) == ("passed", [SUITE_CREATED_ENTRY]), result
    result, _record = _db_run(pinned, actor, service=None, service_run=None)
    assert (result["status"], result["reason"]) == ("blocked", "policy_denied")
    assert any("db-ephemeral" in text and "the suite created" in text for text in result["limitations"])


def test_a_service_left_on_the_engine_is_a_limitation(ws, actor, fake_engine):
    import test_run_container as daemon

    daemon.answer_with_a_service(daemon.answer_as_a_daemon(fake_engine))
    fake_engine.when(lambda args: args[:2] == ["rm", "-f"] and args[-1].endswith("-svc"), exit_code=1,
                     stderr=b"Error response from daemon: removal of the container is already in progress\n")
    _fixture_pg_config(ws, actor)
    result, record = _db_run(ws, actor)
    assert record["container"]["service"]["removed"] is False
    assert any(text.startswith("service_not_removed") for text in result["limitations"])
    assert any(text.startswith("container_cleanup_failed") for text in result["limitations"])


def test_install_step_activities_never_take_the_suite_created_basis(ws, actor, fake_engine, tmp_path):
    """Rule: the suite-created basis covers the tests and the run's own service, which share the service's network
    namespace (§12.2, "containers the suite creates"); the install step runs before them, in its own container, with a
    network. Input class: a service run on an ephemeral environment whose install script carries database work the guard
    classifies as db-ephemeral, naming the server in no form the guard reports as a host. That activity is judged on the
    environment as declared: allowed on the declared basis with no basis recorded, and refused in a CI-pinned workspace.
    The test command's own db-ephemeral, in the same run, still takes the basis."""
    import test_run_container as daemon

    daemon.answer_with_a_service(daemon.answer_as_a_daemon(fake_engine))
    _fixture_pg_config(ws, actor, extra=("install-dependencies",))
    declared = {k: v for k, v in SUITE_CREATED_ENTRY.items() if k != "basis"}
    result, record = _db_run(ws, actor, command="echo ready", activity="test-execution-local", install=CREATE_TABLE)
    assert (result["status"], result["reason"]) == ("passed", None), result
    assert _db_entries(record) == [declared]
    assert all("basis" not in entry for entry in record["authorizations"])
    # The test command's db-ephemeral is judged through the widened view, the install step's on the declared one.
    result, record = _db_run(ws, actor, install=CREATE_TABLE)
    assert (result["status"], result["reason"]) == ("passed", None), result
    assert _db_entries(record) == [SUITE_CREATED_ENTRY, declared]
    # A CI-pinned workspace on the same configuration: only the suite-created basis confines db-ephemeral there.
    root = tmp_path / "pinned"
    (root / ".qa").mkdir(parents=True)
    (root / ".qa" / "config.json").write_bytes(ws.path("config.json").read_bytes())
    from qa import ci

    assert ci.begin(root, actor, config_hash=config.current_hash(ws), environ={})["matched"] is True
    pinned = workspace.init_workspace(root)[0]
    # A blocked record lists the checks that passed: the test command's own, on its basis, and never the install step's.
    for over, passed in ((dict(command="echo ready", activity="test-execution-local", install=CREATE_TABLE), []),
                         (dict(install=CREATE_TABLE), [SUITE_CREATED_ENTRY])):
        result, record = _db_run(pinned, actor, **over)
        assert (result["status"], result["reason"]) == ("blocked", "policy_denied"), (over, result)
        assert any("db-ephemeral" in text and "the suite created" in text for text in result["limitations"]), result
        assert _db_entries(record) == passed, (over, record["authorizations"])
    result, record = _db_run(pinned, actor)  # no install step: the run's own service still gives the basis
    assert (result["status"], _db_entries(record)) == ("passed", [SUITE_CREATED_ENTRY]), result


# --------------------------------------------------------------------------- container attachments (milestone 5b, Task 9)

def _is_attach_copy(args):
    """The file step that copies the attachment directory out: a ``run`` of the helper named ``qa-<exe>-att``."""
    return args[:1] == ["run"] and any(arg.startswith("--name=qa-") and arg.endswith("-att") for arg in args)


def _attach_run(ws, actor, fake_engine, archive, attach="shots", **reply):
    """One container run through the fake engine whose attachment step answers with ``archive``."""
    import test_run_container as daemon

    daemon.answer_as_a_daemon(fake_engine)
    fake_engine.when(_is_attach_copy, stdout=archive, **reply)
    result = execution.execute(ws, actor, execution.RunRequest(command=["pytest"], container=daemon.IMAGE, reports=daemon.REPORT,
                                                               attach=attach))
    return result, state.load(ws)["executions"][result["execution"]]


def _limitation(result, prefix):
    found = [text for text in result["limitations"] if text.startswith(prefix)]
    assert len(found) == 1, (prefix, result["limitations"])
    return found[0]


def _corrupt_ihdr():
    from helpers import png_bytes

    data = bytearray(png_bytes(2, 2, 7))
    data[29] ^= 0xFF  # the IHDR's CRC
    return bytes(data)


def test_attach_refuses_links_and_non_png_and_caps_size_and_count(ws, actor, fake_engine, tmp_path, monkeypatch):
    """Review Focus 4. Rule: what the container leaves in the attachment directory is untrusted input. Only regular files
    directly in it, named *.png, whose first bytes are a PNG signature and a well-formed IHDR, within the per-file, count and
    total caps, are stored, in name order, under names the kernel chooses inside the execution's evidence; the caps are
    decided from the headers before any data is held, and the copied archive itself is capped. Input classes: a symbolic
    link, a hard link, a FIFO and a device under .png names; bytes that are not PNG, and a corrupt IHDR, under .png names; a
    PNG under another name; a subdirectory, a PNG inside it, and member names that climb out or are absolute; a file over
    the per-file cap; more files than the count cap; files past the total cap; the directory itself replaced by a link; an
    archive cut at the stream cap. Each refusal is a limitation with its counts, and nothing lands outside the
    execution's own attachments/ directory."""
    from helpers import png_bytes, tar_of
    from qa import doctor

    assert (execution.ATTACH_MAX_FILES, execution.ATTACH_MAX_BYTES, execution.ATTACH_MAX_TOTAL) == (50, 5 * 1024 * 1024,
                                                                                                    64 * 1024 * 1024)
    config.record_initialized(ws, actor)
    good = {"b-%02d.png" % n: png_bytes(3, 2, n) for n in range(execution.ATTACH_MAX_FILES + 1)}  # one past the count cap
    members = [("shots", "dir", None)] + [("shots/" + name, "file", good[name]) for name in sorted(good, reverse=True)]
    members += [
        ("shots/link.png", "symlink", "/etc/passwd"),
        ("shots/hard.png", "hardlink", "shots/b-00.png"),
        ("shots/pipe.png", "fifo", None),
        ("shots/tty.png", "chardev", None),
        ("shots/text.png", "file", b"this is not a PNG\n"),
        ("shots/crc.png", "file", _corrupt_ihdr()),
        ("shots/real.txt", "file", png_bytes(1, 1, 200)),
        ("shots/sub", "dir", None),
        ("shots/sub/deep.png", "file", png_bytes(1, 1, 201)),
        ("shots/../escape.png", "file", png_bytes(1, 1, 202)),
        ("/abs.png", "file", png_bytes(1, 1, 203)),
        ("shots/big.png", "file", png_bytes(1, 1, 204) + b"\0" * execution.ATTACH_MAX_BYTES),  # over the cap by its header
    ]
    result, record = _attach_run(ws, actor, fake_engine, tar_of(members))
    assert (result["status"], result["reason"]) == ("passed", None), result
    kept = sorted(good)[:execution.ATTACH_MAX_FILES]  # name order, not the archive's order
    assert [(a["id"], a["source"]) for a in record["attachments"]] == [("A%03d" % n, name) for n, name in enumerate(kept, 1)]
    assert result["attachments"] == record["attachments"]
    evidence = ws.path("evidence", result["execution"])
    for entry in record["attachments"]:
        stored = evidence / "attachments" / (entry["id"] + ".png")
        assert stat.S_ISREG(os.lstat(str(stored)).st_mode) and stored.read_bytes() == good[entry["source"]]
        assert (entry["sha256"], entry["bytes"], entry["width"], entry["height"]) == (
            canonical.sha256_bytes(good[entry["source"]]), len(good[entry["source"]]), 3, 2)
        name = "attachments/%s.png" % entry["id"]
        assert name in record["evidence_manifest"]["files"] and record["evidence_manifest"]["ids"][name].startswith("EV-")
    assert sorted(p.relative_to(evidence).as_posix() for p in evidence.rglob("*") if not p.is_dir()) == sorted(
        ["command.json", "manifest.json", "stdout.log", "stderr.log", "reports/junit.xml"]
        + ["attachments/A%03d.png" % n for n in range(1, len(kept) + 1)])
    for planted in ("escape.png", "abs.png", "deep.png", "link.png", "hard.png", "pipe.png", "tty.png", "text.png", "crc.png",
                    "real.txt", "big.png"):
        assert not [p for p in tmp_path.rglob(planted)], planted
    assert not os.path.lexists("/abs.png")
    refused = _limitation(result, "attachment_refused: 11 member(s) of shots not stored: ")
    for count in ("5 not a regular file", "3 not directly in shots", "1 not named *.png", "2 not PNG content"):
        assert count in refused, refused
    capped = _limitation(result, "attachments_capped: 2 PNG file(s) of shots not stored: ")
    assert "1 over 5242880 bytes" in capped and "1 past 50 files" in capped, capped
    assert doctor.ledger_problems(ws) == []
    command = canonical.loads((evidence / "command.json").read_bytes())
    assert command["attach"] == "shots"
    # The copy is a file step of its own: the working copy read-only, root with one capability, no network, by exact name.
    exe = result["execution"].lower()
    assert [call for call in fake_engine.calls if _is_attach_copy(call)] == [[
        "run", "--rm", "--pull=never", "--network=none", "--entrypoint=tar", "--label=qa.execution=" + result["execution"],
        "--name=qa-%s-att" % exe, "--cap-drop=ALL", "--security-opt=no-new-privileges", "--cap-add=DAC_READ_SEARCH", "--user=0",
        "--volume=qa-%s-work:/work:ro" % exe, record["container"]["image"], "-c", "-C", "/work", "shots"]]
    assert ["rm", "-f", "qa-%s-att" % exe] in fake_engine.calls

    # The total cap: in name order, a file that would pass it is not stored.
    with monkeypatch.context() as patch:  # undone alone: the fake engine's own patches stay
        patch.setattr(execution, "ATTACH_MAX_TOTAL", sum(len(good[name]) for name in ("b-46.png", "b-47.png", "b-48.png")))
        result, record = _attach_run(ws, actor, fake_engine, tar_of(members[:6]))
        assert [a["source"] for a in record["attachments"]] == ["b-46.png", "b-47.png", "b-48.png"]
        capped = _limitation(result, "attachments_capped: 2 PNG file(s) of shots not stored: ")
        assert "2 past %d bytes in all" % execution.ATTACH_MAX_TOTAL in capped, capped

    # The directory itself replaced by a link is never followed: nothing is stored.
    result, record = _attach_run(ws, actor, fake_engine, tar_of([("shots", "symlink", "/etc")]))
    assert (result["status"], record["attachments"]) == ("passed", [])
    assert _limitation(result, "attachment_refused: 1 member(s) of shots not stored: ").endswith("1 shots itself not a directory")
    assert not ws.path("evidence", result["execution"], "attachments").exists()

    # An archive cut at the stream cap keeps only the members read whole before the cut, and says so.
    archive = tar_of(members[:4])  # the directory, then b-50, b-49 and b-48
    cut = archive.index(good["b-49.png"]) + 10  # inside b-49's data
    result, record = _attach_run(ws, actor, fake_engine, archive[:cut], stdout_dropped=len(archive) - cut)
    assert [a["source"] for a in record["attachments"]] == ["b-50.png"]
    assert "stopped at the %d-byte cap" % execution.ATTACH_STREAM_MAX_BYTES in _limitation(result, "attachments_capped: ")

    # A copy that failed stores nothing and says so; the tests' own result stands.
    result, record = _attach_run(ws, actor, fake_engine, b"", exit_code=2, stderr=b"tar: shots: Cannot stat\n")
    assert (result["status"], record["attachments"]) == ("passed", [])
    assert _limitation(result, "attachments_not_copied: ")


ATTACH_REFUSED = ("../shots", "/work/shots", "a//b", "-shots", ".", "a/..", "", "a b", "x;y", "_x", "a/./b", "shots/")


def test_attach_on_a_host_run_is_refused(ws, actor, fake_engine, qa_cli):
    """``--attach`` goes only with ``--container``, and only as a plain relative path under the working directory."""
    import test_run_container as daemon

    config.record_initialized(ws, actor)
    with pytest.raises(QaError) as refused:
        execution.execute(ws, actor, execution.RunRequest(command=["pytest"], attach="shots"))
    assert refused.value.code == "attach_needs_container"
    for attach in ATTACH_REFUSED:
        with pytest.raises(QaError) as refused:
            execution.execute(ws, actor, execution.RunRequest(command=["pytest"], container=daemon.IMAGE, attach=attach))
        assert refused.value.code == "invalid_attach", attach
    assert fake_engine.calls == [] and not state.load(ws)["executions"]
    code, out = qa_cli("run", "--attach", "shots", "--", "true")
    assert (code, out["error"]["code"]) == (2, "attach_needs_container")
    code, out = qa_cli("run", "--help")
    assert "--attach" in out["help"]


def test_attachments_reach_no_rendered_report_and_a_bundle_says_it_carries_them(ws, actor, fake_engine, tmp_path):
    """Deviation 112: attachments are stored as they came, not redacted. No report format embeds their bytes (each lists
    evidence by name at most); a bundle, which carries the evidence directory whole, says how many it carries."""
    import base64

    from helpers import png_bytes, tar_of
    from qa import bundle, report

    config.record_initialized(ws, actor)
    shots = {"home.png": png_bytes(5, 4, 30), "about.png": png_bytes(5, 4, 40)}
    result, record = _attach_run(ws, actor, fake_engine, tar_of([("shots", "dir", None)] + [
        ("shots/" + name, "file", data) for name, data in shots.items()]))
    assert [a["source"] for a in record["attachments"]] == ["about.png", "home.png"]
    rendered = report.render(ws, actor, formats=("md", "json", "sarif", "executive", "html"))
    folder = ws.path("reports", rendered["data"]["id"])
    assert sorted(p.name for p in folder.iterdir()) == sorted(rendered["data"]["files"]) and len(rendered["data"]["files"]) == 5
    for path in folder.iterdir():
        text = path.read_bytes()
        for data in shots.values():
            assert data not in text and base64.b64encode(data) not in text and data[:16] not in text, path.name
        assert b"iVBORw0KGgo" not in text and b"\x89PNG" not in text, path.name  # a PNG's signature, raw or in base64
    out = bundle.create(ws, actor, tmp_path / "evidence.tar.gz")
    assert out["attachments_unredacted"] == 2


# --------------------------------------------------------------------------- milestone 6b (Task 8)

def test_host_run_report_patterns_stay_inside_the_project(trusted, actor, py, tmp_path):
    """FND-058: on the host a report pattern names files inside the project, as a container run's names files under
    {evidence}/ (input class: a pattern that is absolute outside the project, or that climbs out of it)."""
    outside = tmp_path / "elsewhere"; outside.mkdir()
    (outside / "junit.xml").write_text('<testsuite><testcase classname="c" name="t"/></testsuite>')
    for pattern in (str(outside / "junit.xml"), "../elsewhere/junit.xml", "{evidence}/../../../../elsewhere/*.xml",
                    os.path.relpath(str(outside / "junit.xml"), str(trusted.root))):
        before = trusted.path("ledger").stat().st_mtime_ns, sorted(p.name for p in trusted.path("evidence").iterdir())
        with pytest.raises(QaError) as caught:
            execution.execute(trusted, actor, execution.RunRequest(command=py.argv("pass"), reports=(("junit", pattern),)))
        assert caught.value.code == "report_outside_project", pattern
        assert sorted(p.name for p in trusted.path("evidence").iterdir()) == before[1]  # refused before anything ran
    # A directory inside the project that leads outside it is not followed to a report there.
    (trusted.root / "out").symlink_to(outside, target_is_directory=True)
    (outside / "junit.xml").unlink()
    r = execution.execute(trusted, actor, execution.RunRequest(command=py.argv(WRITE_JUNIT, "out/junit.xml", "pass"),
                                                               reports=(("junit", "out/junit.xml"),)))
    assert (outside / "junit.xml").is_file()  # the run wrote it, through the link
    assert (r["status"], r["reason"]) == ("inconclusive", "report_missing")
    inside = execution.execute(trusted, actor, req(py, WRITE_JUNIT, "{evidence}/junit.xml", "pass"))
    assert inside["status"] == "passed"


def test_a_static_scanner_script_run_with_results_is_not_recorded_passed(ws, qa_cli):
    """FND-038: a host `script run` of a scanner records the script's own category, and with the SARIF it writes declared
    as its report, results make the run `failed`, as the container leg over the same files records it (input class: a
    host scan that finds results; the scanners exit 0 either way)."""
    import test_scripts
    test_scripts.frontend_page(ws)
    out_file = test_scripts.OUT
    code, out = qa_cli(*test_scripts.FRONTEND, "script", "run", "--report", "sarif:" + out_file, test_scripts.SCAN, "--",
                       "--root", "site", "--out", out_file)
    assert (code, out["status"], out["reason"]) == (1, "failed", "assertion"), out
    record = state.load(ws)["executions"][out["execution"]]
    assert record["category"] == test_scripts.policy_entry("qa-frontend", test_scripts.SCAN)["category"] == "accessibility"
    assert record["strength"] != "exit_code" and out["findings"]["opened"] == 1
    clean = ws.root / "site" / "index.html"
    clean.write_text('<html lang="en"><head><title>t</title></head><body><img src="a.png" alt="a"></body></html>\n')
    code, out = qa_cli(*test_scripts.FRONTEND, "script", "run", "--report", "sarif:" + out_file, test_scripts.SCAN, "--",
                       "--root", "site", "--out", out_file)
    assert (code, out["status"]) == (0, "passed"), out


# --------------------------------------------------------------------------- milestone 6b (Task 8, fix round R26)

def test_a_status_only_alert_report_decides_status_and_opens_no_finding(trusted, actor, py, ws, qa_cli):
    """R26: a status-only alert report decides the run's status as a plain one does (results give failed by assertion,
    whatever the tool's exit code), and the kernel ingests none of its alerts, so the agent's record-first finding stays the
    record. The run says so in its limitations."""
    from helpers import WRITE_SARIF
    quiet = WRITE_SARIF.replace("sys.exit(1)", "sys.exit(0)")          # a scanner that exits 0 whatever it finds
    request = execution.RunRequest(command=py.argv(quiet, "{evidence}/r.sarif"), reports=(("sarif", "{evidence}/r.sarif"),),
                                   activity="static-analysis", category="security", status_only=True)
    out = execution.execute(trusted, actor, request)
    assert (out["status"], out["reason"], out["findings"]) == ("failed", "assertion", {"opened": 0, "updated": 0}), out
    assert state.load(trusted)["findings"] == {}
    assert any(text.startswith("alerts_not_ingested") for text in out["limitations"]), out["limitations"]
    plain = execution.execute(trusted, actor, dataclasses_replace(request, status_only=False))
    assert (plain["status"], plain["reason"], plain["findings"]["opened"]) == ("failed", "assertion", 1)

    import test_scripts                                                 # the host leg of a skill's own scanner
    test_scripts.frontend_page(ws)
    code, out = qa_cli(*test_scripts.FRONTEND, "script", "run", "--status-only", "--report", "sarif:" + test_scripts.OUT,
                       test_scripts.SCAN, "--", "--root", "site", "--out", test_scripts.OUT)
    assert (code, out["status"], out["reason"], out["findings"]["opened"]) == (1, "failed", "assertion", 0), out
    assert list(state.load(ws)["findings"]) == ["FND-001"]                # only the plain run's


def dataclasses_replace(request, **changes):
    import dataclasses
    return dataclasses.replace(request, **changes)


@pytest.mark.parametrize("reports", [(), (("junit", "{evidence}/junit.xml"),), (("lcov", "{evidence}/lcov.info"),)])
def test_status_only_without_an_alert_report_is_refused(trusted, actor, py, qa_cli, reports):
    """R26: status-only names what to do with an alert report; a request without one is malformed input, refused before
    anything runs or is recorded, and the CLI exits 2."""
    before = state.load(trusted)["executions"]
    with pytest.raises(QaError) as caught:
        execution.execute(trusted, actor, execution.RunRequest(command=py.argv("pass"), reports=reports, status_only=True))
    assert caught.value.code == "status_only_without_alerts"
    assert state.load(trusted)["executions"] == before
    args = [a for fmt, pattern in reports for a in ("--report", "%s:%s" % (fmt, pattern))]
    code, out = qa_cli("run", "--status-only", *args, "--", sys.executable, "-c", "pass", workspace=trusted.root)
    assert (code, out["error"]["code"]) == (2, "status_only_without_alerts"), out
