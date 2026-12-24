"""The kernel bounds the digits of an integer itself (FND-056). Python 3.9.0 to 3.9.13 and 3.10.0 to 3.10.6 put no bound on
them, so every test here runs with the interpreter's own limit switched off: what is refused is refused by the kernel."""
from __future__ import annotations

import ast
import collections
import importlib.util
import json
import subprocess
import sys
import time
from datetime import datetime, timezone

import pytest

from helpers import LAUNCHER, REPO, write_event_at
from qa import authz, canonical, changes, config, gitinfo, ids, ingest, integrity, ledger, records, state, trace, workspace
from qa.errors import QaError

BOUND = 4300
PAST = "9" * (BOUND + 1)
UNLIMITED = ["-X", "int_max_str_digits=0"]      # for a child interpreter; one without the limit ignores the option
MIB = 1024 * 1024

# (file, the line's text) -> why this parse needs no bound. One entry stands for one parse: a second with the same text fails.
REVIEWED = {
    ("shared/kernel/qa/redact.py", 'place[-1] = json.loads(source[start:end])'):
        "a key of an object in the kernel's own serialisation: a JSON string token, never a number",
    ("shared/kernel/qa/redact.py", """decoded = json.loads('"%s"' % candidate)"""):
        "the text is put between quotes, so only a JSON string can parse",
    ("skills/qa-api-testing/scripts/endpoint_inventory.py", "return json.loads(text)  # a quoted key: a JSON string or nothing"):
        "the text begins and ends with a double quote, so only a JSON string can parse",
    ("skills/qa-api-testing/scripts/endpoint_inventory.py", "return json.loads(text)  # a quoted scalar: a JSON string or nothing"):
        "the text begins and ends with a double quote, so only a JSON string can parse",
    ("skills/qa-frontend/scripts/run_inputs.py", 'summary["pages"] = json.loads(files["pages.json"].decode("utf-8"))'):
        "the bytes this script has just written from its own arguments, which hold no number",
    ("skills/qa-security/scripts/run_inputs.py", 'listed = json.loads(data.decode("utf-8"))'):
        "the bytes this script has just built, which hold names and commands, no number from the project",
    ("skills/qa-security/scripts/sarif_triage.py", 'listed = json.loads(REDACTION.read_text(encoding="utf-8"))["patterns"]'):
        "the redaction policy shipped with the suite",
    ("skills/qa-security/scripts/sarif_triage.py", 'listed = json.loads(IMAGES.read_text(encoding="utf-8"))["images"]'):
        "the image catalog shipped with the suite",
}
LOCAL_COPIES = {   # scripts that do not import the kernel and keep the bound themselves
    "skills/qa-frontend/scripts/static_ui_scan.py",
    "skills/qa-mobile/scripts/mobile_static.py",
    "skills/qa-frontend/scripts/wcag_table.py",
    "skills/qa-security/scripts/sarif_triage.py",
}


@pytest.fixture(autouse=True)
def no_interpreter_limit():
    if not hasattr(sys, "get_int_max_str_digits"):
        yield
        return
    before = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(0)
    try:
        yield
    finally:
        sys.set_int_max_str_digits(before)


def sources():
    found = list((REPO / "shared" / "kernel" / "qa").rglob("*.py"))
    for pattern in ("skills/*/scripts/*.py", "plugins/*/scripts/*.py"):
        found += REPO.glob(pattern)
    return sorted(found)


def script(relative):
    spec = importlib.util.spec_from_file_location("bound_" + relative.rsplit("/", 1)[-1][:-3], str(REPO / relative))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --------------------------------------------------------------------------- the kernel's loads

def test_canonical_loads_refuses_an_integer_past_the_bound():
    assert canonical.MAX_INT_DIGITS == BOUND
    for sign in ("", "-"):
        assert canonical.loads(sign + "9" * BOUND) == int(sign + "9" * BOUND)
        with pytest.raises(QaError) as refused:
            canonical.loads('{"a": %s%s}' % (sign, PAST))
        assert refused.value.code == "invalid_json"
    assert canonical.loads("1.5e3") == 1500.0 and isinstance(canonical.loads("1e3"), float)


def test_a_refused_report_stores_nothing(trusted, qa_cli, tmp_path):
    env = {"PYTHONINTMAXSTRDIGITS": "0"}
    executed = qa_cli("run", "--", sys.executable, "-c", "pass", env=env)[1]["execution"]

    def ledger_now():
        lines = [line for path in sorted(trusted.path("ledger").glob("*.jsonl")) for line in path.read_bytes().splitlines()]
        return len(lines), sorted(json.loads(line)["hash"] for line in lines)

    before = ledger_now()
    reports = {
        "ctrf": '{"results": {"tests": [{"name": "t", "status": "passed", "duration": %s}]}}' % PAST,
        "sarif": '{"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "t"}}, "results": []}], "extra": %s}' % PAST,
    }
    for fmt, text in reports.items():
        path = tmp_path / ("report." + fmt)
        path.write_text(text)
        code, out = qa_cli("ingest", fmt, str(path), "--from", executed, env=env)
        assert code != 0 and out["error"]["code"] == "report_invalid", out
        assert ledger_now() == before


@pytest.mark.parametrize("kind", ["integer", "fraction"])
def test_reading_stays_fast_at_the_size_cap(tmp_path, kind):
    """One number as long as a report may be. A literal with a fraction or an exponent goes to ``parse_float`` and gives a float,
    so it is no way round the bound, and it too is read quickly."""
    cap = workspace.default_config("t")["defaults"]["max_log_mb"] * MIB
    head, tail = '{"results": {"tests": []}, "x": ' + ("" if kind == "integer" else "0."), "}"
    path = tmp_path / "report.json"
    path.write_text(head + "9" * (cap - len(head) - len(tail)) + tail)
    assert path.stat().st_size == cap
    started = time.monotonic()
    if kind == "integer":
        with pytest.raises(ingest.ReportInvalid) as refused:
            ingest.parse_report("ctrf", path, cap)
        assert refused.value.details["detail"] == "invalid_json"
    else:
        ingest.parse_report("ctrf", path, cap)
    assert time.monotonic() - started < 5


# --------------------------------------------------------------------------- every other parse

def test_every_json_parse_of_project_data_is_bounded():
    unbounded, seen = [], collections.Counter()
    for path in sources():
        relative = path.relative_to(REPO).as_posix()
        text = path.read_text(encoding="utf-8")
        lines, tree = text.split("\n"), ast.parse(text)
        modules, functions, bounded = {"json"}, set(), set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(a.asname for a in node.names if a.name == "json" and a.asname)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").split(".")[0] == "json":
                functions.update(a.asname or a.name for a in node.names if a.name in ("load", "loads"))
                assert all(a.name in ("load", "loads", "dump", "dumps", "JSONDecodeError") for a in node.names), relative

        def parser(node):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in modules:
                assert node.attr not in ("JSONDecoder", "decoder", "scanner"), "%s: a decoder this test does not follow" % relative
                return node.attr in ("load", "loads")
            return isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in functions

        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and parser(node.func):
                bounded.add(id(node.func))
                if any(k.arg == "parse_int" and isinstance(k.value, ast.Name) and k.value.id == "bounded_int" for k in node.keywords):
                    continue
                key = (relative, lines[node.lineno - 1].strip())
                seen[key] += 1
                if key not in REVIEWED:
                    unbounded.append("%s:%d: %s" % (relative, node.lineno, key[1]))
        for node in ast.walk(tree):
            if parser(node) and id(node) not in bounded:       # handed on as a value: no call to read a keyword from
                unbounded.append("%s:%d: %s" % (relative, node.lineno, lines[node.lineno - 1].strip()))
    assert not unbounded, "\n".join(unbounded)
    assert seen == collections.Counter(REVIEWED.keys()), "a reviewed line that now holds no parse, or more than one"


def test_every_local_copy_of_the_bound_is_the_kernels():
    found = set()
    for pattern in ("skills/*/scripts/*.py", "plugins/*/scripts/*.py"):
        for path in REPO.glob(pattern):
            for node in ast.parse(path.read_text(encoding="utf-8")).body:
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "MAX_INT_DIGITS" for t in node.targets):
                    found.add(path.relative_to(REPO).as_posix())
                    assert ast.literal_eval(node.value) == canonical.MAX_INT_DIGITS, path
    assert found == LOCAL_COPIES


@pytest.mark.parametrize("relative", ["skills/qa-frontend/scripts/wcag_table.py", "skills/qa-security/scripts/sarif_triage.py"])
def test_a_local_bounded_int_refuses_as_the_kernels_does(relative):
    bounded = script(relative).bounded_int
    assert bounded("-" + "9" * BOUND) == -int("9" * BOUND)
    with pytest.raises(ValueError):
        bounded("-" + PAST)


def run_script(relative, cwd, *args):
    return subprocess.run([sys.executable, "-I", "-B", *UNLIMITED, str(REPO / relative), *args], cwd=str(cwd), capture_output=True,
                          timeout=120)


def test_a_script_that_imports_the_kernel_refuses_the_number_as_unreadable(tmp_path):
    report = tmp_path / ".qa" / "work" / "database" / "squawk.json"
    report.parent.mkdir(parents=True)
    report.write_text('[{"line": %s}]' % PAST)
    done = run_script("skills/qa-database/scripts/squawk_to_sarif.py", tmp_path, "--input", ".qa/work/database/squawk.json",
                      "--out", ".qa/work/database/squawk.sarif")
    assert done.returncode != 0 and b"Traceback" not in done.stderr, done.stderr
    assert b"not JSON" in done.stdout + done.stderr, done.stdout
    assert not report.with_suffix(".sarif").exists()


def test_a_script_with_its_own_copy_refuses_the_number_as_unreadable(tmp_path):
    report = tmp_path / ".qa" / "evidence" / "EXE-1" / "axe.json"
    report.parent.mkdir(parents=True)
    report.write_text('{"x": %s}' % PAST)
    done = run_script("skills/qa-frontend/scripts/wcag_table.py", tmp_path, "--axe-report", ".qa/evidence/EXE-1/axe.json")
    assert done.returncode != 0 and b"Traceback" not in done.stderr, done.stderr
    assert b"--axe-report is not JSON" in done.stdout + done.stderr, done.stdout


def test_the_guard_hook_asks_about_an_input_that_holds_the_number(tmp_path):
    payload = '{"tool_name": "Read", "x": %s}' % PAST
    done = subprocess.run([sys.executable, "-I", "-B", *UNLIMITED, str(REPO / "plugins/qa-command-guard/scripts/guard_hook.py")],
                          input=payload.encode(), cwd=str(tmp_path), capture_output=True, timeout=120)
    assert done.returncode == 0 and done.stderr == b""
    assert json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"] == "ask"


# --------------------------------------------------------------------------- integers made from other project text

def test_a_test_case_tag_past_the_bound_is_not_a_tag():
    assert trace.tags_in("TC-007 TC-%s TC_008" % PAST) == ["TC-007", "TC-008"]


def test_a_schema_version_past_the_bound_is_not_a_version(ws):
    config = json.loads(ws.path("config.json").read_text())
    config["schema_version"] = PAST + ".0"
    ws.path("config.json").write_text(json.dumps(config))
    with pytest.raises(QaError) as refused:
        workspace.check_schema_version(ws, for_write=False)
    assert refused.value.code == "schema_invalid"


def test_a_git_value_past_the_bound_is_not_read_as_false():
    assert gitinfo._explicitly_false(b"0" * BOUND)
    assert not gitinfo._explicitly_false(b"0" * (BOUND + 1))


def refused_as_corrupt(prefix, call):
    with pytest.raises(QaError) as refused:
        call()
    assert (refused.value.code, refused.value.details) == ("ledger_corrupt", {"prefix": prefix})
    assert "9" * 100 not in str(refused.value)


def test_an_id_past_the_bound_is_refused(trusted, monkeypatch):
    """Every place that turns an id of the ledger into a number answers with the ledger's own refusal, never a bare error."""
    st = state.load(trusted)
    st["authorizations"] = {"a": {"id": "AUTH-" + PAST}}
    refused_as_corrupt("AC", lambda: ids.split_ac_id("AC-001." + PAST))
    refused_as_corrupt("AC", lambda: ids.split_ac_id("AC-%s.1" % PAST))
    refused_as_corrupt("REQ", lambda: records._number("REQ-" + PAST))
    refused_as_corrupt("AUTH", lambda: authz.check(st, config.load_config(trusted), activity="load-test",
                                                   environment={"id": "local", "class": "local"}, now=datetime.now(timezone.utc)))
    refused_as_corrupt("AUTH", lambda: changes._granting(st, "a.py"))
    refused_as_corrupt("GATE", lambda: integrity._latest_anchors({"gates": {"GATE-" + PAST: {}}}))
    assert trace._order("REQ-" + PAST) == (0, 0, "REQ-" + PAST)      # the matrix still orders it, last resort
    for held in ("9" * BOUND, PAST):                                   # one at the bound leaves no room for the next
        monkeypatch.setattr(ledger, "iter_all_events", lambda _ws, held=held: [{"data": {"id": "FND-" + held}}])
        refused_as_corrupt("FND", lambda: ledger.next_human_id(trusted, "FND"))
    monkeypatch.setattr(ledger, "iter_all_events", lambda _ws: [{"data": {"id": "FND-" + "9" * (BOUND - 1)}}])
    assert ledger.next_human_id(trusted, "FND") == "FND-1" + "0" * (BOUND - 1)


def test_a_command_over_a_ledger_with_such_an_id_is_refused_cleanly(trusted, actor, qa_cli):
    write_event_at(trusted, actor, datetime.now(timezone.utc), "report.rendered",
                   {"id": "RPT-" + PAST, "state_hash": "sha256:" + "0" * 64, "gate": None, "files": {}})
    code, out = qa_cli("report", "render", env={"PYTHONINTMAXSTRDIGITS": "0"})
    assert code not in (0, 70) and out["error"]["code"] == "ledger_corrupt", out
    assert out["error"]["details"] == {"prefix": "RPT"} and "crash_log" not in out["error"]
    assert not list(trusted.path("work").glob("crash-*"))


# --------------------------------------------------------------------------- parsers that convert integers themselves

APPLE_PLIST = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
               '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<dict>\n<key>a</key>\n%s\n</dict>\n</plist>\n')


@pytest.mark.parametrize("value", ["<integer>%s</integer>" % PAST, "<integer> -%s </integer>" % PAST,
                                   "<integer><x>%s</x></integer>" % PAST], ids=["plain", "signed", "nested"])
def test_a_property_list_integer_past_the_bound_is_unreadable(tmp_path, value):
    path = tmp_path / "ios" / "App" / "Info.plist"
    path.parent.mkdir(parents=True)
    path.write_text(APPLE_PLIST % value)
    done = run_script("skills/qa-mobile/scripts/mobile_static.py", tmp_path, "--root", ".", "--out", ".qa/work/mobile/m.sarif")
    assert done.returncode == 0 and done.stderr == b"", done.stderr
    assert json.loads(done.stdout)["unreadable"] == [{"path": "ios/App/Info.plist", "reason": "an integer of more than 4300 digits"}]


@pytest.mark.parametrize("uri", ["urn:x", "http://schemas.android.com/apk/res/android"], ids=["any", "android"])
def test_a_property_list_integer_is_bounded_inside_a_default_namespace(tmp_path, uri):
    """Input class: an integer element in the scope of a default XML namespace declaration, which ``plistlib`` does not resolve."""
    path = tmp_path / "ios" / "App" / "Info.plist"
    path.parent.mkdir(parents=True)
    path.write_text(APPLE_PLIST % ('<integer xmlns="%s">%s</integer>' % (uri, PAST)))
    done = run_script("skills/qa-mobile/scripts/mobile_static.py", tmp_path, "--root", ".", "--out", ".qa/work/mobile/m.sarif")
    assert done.returncode == 0 and done.stderr == b"", done.stderr
    assert json.loads(done.stdout)["unreadable"] == [{"path": "ios/App/Info.plist", "reason": "an integer of more than 4300 digits"}]


def test_a_property_list_integer_at_the_bound_is_read(tmp_path):
    path = tmp_path / "ios" / "App" / "Info.plist"
    path.parent.mkdir(parents=True)
    path.write_text(APPLE_PLIST % ("<integer>%s</integer>" % ("9" * BOUND)))
    done = run_script("skills/qa-mobile/scripts/mobile_static.py", tmp_path, "--root", ".", "--out", ".qa/work/mobile/m.sarif")
    assert done.returncode == 0 and json.loads(done.stdout)["unreadable"] == [], done.stdout


def test_a_hunk_header_past_the_bound_is_refused(tmp_path):
    (tmp_path / "d.diff").write_text("diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +%s @@\n-a\n+b\n" % PAST)
    done = run_script("skills/qa-regression-guard/scripts/test_weakening_scan.py", tmp_path, "--diff", "d.diff")
    assert done.returncode == 2 and done.stderr == b"", done.stderr
    assert json.loads(done.stdout)["error"]["code"] == "unreadable_diff"


def test_a_criterion_ordinal_at_the_bound_leaves_no_room_for_the_next(trusted):
    st = state.load(trusted)
    st["criteria"] = {"AC-001." + "9" * BOUND: {}}
    refused_as_corrupt("AC", lambda: records._Shadow(st).allocate(trusted, "criterion", {"requirement": "REQ-001"}))
    st["criteria"] = {"AC-001." + "9" * (BOUND - 1): {}}
    assert records._Shadow(st).allocate(trusted, "criterion", {"requirement": "REQ-001"}) == "AC-001.1" + "0" * (BOUND - 1)


@pytest.mark.parametrize("seq,readable,appends", [("8" * (BOUND - 1), True, True), ("9" * (BOUND - 1), True, False),
                                                  ("9" * BOUND, False, False)], ids=["room", "last", "past"])
def test_a_sequence_number_needs_room_for_the_next(trusted, actor, seq, readable, appends):
    """Every append adds one to the last line's ``seq``: a line without that room is refused, and none is ever written that the
    ledger would not read back."""
    event = write_event_at(trusted, actor, datetime.now(timezone.utc), "report.rendered",
                           {"id": "RPT-001", "state_hash": "sha256:" + "0" * 64, "gate": None, "files": {}})
    path = trusted.path("ledger", actor.session + ".jsonl")
    lines = path.read_bytes().splitlines()
    event = dict(event, seq=int(seq))
    event["hash"] = canonical.hash_obj({k: v for k, v in event.items() if k != "hash"})
    path.write_bytes(b"".join(line + b"\n" for line in lines[:-1] + [canonical.dumps(event)]))

    def invalid_from(number):
        return [p for p in ledger.verify_chains(trusted)
                if p.kind == "invalid" and p.where.startswith(path.name) and int(p.where.rsplit(":", 1)[1]) >= number]

    assert bool(invalid_from(len(lines))) is not readable
    before = path.read_bytes()
    if appends:
        config.set_value(trusted, actor, "project.trust", "trusted", "test approval")
        assert path.read_bytes() != before and not invalid_from(len(lines))
        return
    with pytest.raises(QaError) as refused:
        config.set_value(trusted, actor, "project.trust", "trusted", "test approval")
    assert refused.value.code == "ledger_corrupt" and path.read_bytes() == before
