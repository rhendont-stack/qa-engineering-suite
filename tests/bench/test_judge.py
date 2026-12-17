"""Tests for benchmark/harness/judge.py, driven by a fake ``claude`` executable (no model, no network, nothing paid).

The key in these tests is a made-up test value; no real key is read."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import textwrap

import pytest

from helpers import REPO

JUDGE = REPO / "benchmark" / "harness" / "judge.py"
SECRET = "sk-test-judge-0123456789-not-a-real-key"
FLAGS = ("-p", "--output-format", "--model", "--bare", "--tools", "--disable-slash-commands", "--setting-sources",
         "--strict-mcp-config", "--mcp-config", "--settings", "--no-session-persistence", "--system-prompt", "--max-budget-usd")

# The fake CLI reads its behaviour from claude.cfg beside it (the judge's environment is minimal): LOG (one JSON line per
# call), RESULT (the result text, where KEY stands for what the key helper prints), COST (None leaves the cost out), HELP (the
# flags --help lists) and EXIT.
FAKE = textwrap.dedent('''\
    #!python
    import json, os, subprocess, sys
    argv = sys.argv[1:]
    cfg = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude.cfg")))
    if argv[:1] == ["--help"]:
        for flag in cfg["HELP"]:
            print("  " + flag)
        sys.exit(0)
    stdin = sys.stdin.read()
    settings = json.load(open(argv[argv.index("--settings") + 1]))
    mcp = json.load(open(argv[argv.index("--mcp-config") + 1]))
    helped = subprocess.run(settings["apiKeyHelper"], shell=True, capture_output=True, text=True).stdout
    with open(cfg["LOG"], "a") as fh:
        fh.write(json.dumps({"argv": argv, "env": dict(os.environ), "stdin": stdin, "cwd": os.getcwd(), "settings": settings,
                             "mcp": mcp, "helped": helped}) + "\\n")
    event = {"type": "result", "subtype": "success", "is_error": False, "result": cfg["RESULT"].replace("KEY", helped),
             "duration_ms": 12, "usage": {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 3,
                                          "cache_creation_input_tokens": 4}}
    if cfg["COST"] is not None:
        event["total_cost_usd"] = cfg["COST"]
    print(json.dumps(event))
    sys.exit(cfg.get("EXIT", 0))
''')


def judge_module():
    """judge.py, loaded by path. It runs the CLI through the harness's ``execute``, which on Linux makes its caller a child
    subreaper; here the caller is the pytest process itself, where orphans of later tests would then linger as zombies
    instead of being reaped by init, so this copy of the harness never becomes one."""
    spec = importlib.util.spec_from_file_location("judge_under_test", str(JUDGE))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module._harness.become_subreaper = lambda: False
    return module


@pytest.fixture
def fake(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "claude"
    exe.write_text(FAKE.replace("#!python", "#!" + sys.executable, 1))
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", os.defpath))
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)

    class Fake:
        log = tmp_path / "fake.log"
        out = tmp_path / "stage"
        ledger = tmp_path / "ledger" / "costs.jsonl"

        def set(self, result='{"claims": []}', cost=0.03, help_flags=FLAGS, exit=0):
            (bin_dir / "claude.cfg").write_text(json.dumps({"LOG": str(self.log), "RESULT": result, "COST": cost,
                                                            "HELP": list(help_flags), "EXIT": exit}))

        def calls(self):
            return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    f = Fake()
    f.set()
    return f


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def ask(module, fake, subject="run1", **over):
    given = dict(model="test-judge", budget_usd=1.0, ledger=fake.ledger, out=fake.out, subject=subject, required="claims")
    given.update(over)
    return module.run_judge("Answer with one JSON object.", {"final_message": "All good."}, **given)


def test_judge_records_cost_and_refuses_to_guess(fake, tmp_path, monkeypatch):
    module = judge_module()
    done = ask(module, fake)
    assert done["answer"] == {"claims": []} and done["status"] == "ok"
    assert (done["cost_usd"], done["cost_unknown"], done["model"]) == (0.03, False, "test-judge")
    ledger = lines(fake.ledger)
    assert [(x["event"], x["engine"]) for x in ledger] == [("start", "judge"), ("end", "judge")]
    assert ledger[0]["run_id"] == ledger[1]["run_id"] == done["judge_id"]
    end = ledger[1]
    assert (end["cost_usd"], end["cost_unknown"], end["status"], end["config"]) == (0.03, False, "ok", "judge")
    assert end["case_id"] == "judge:run1" and end["subject"] == "run1" and end["max_budget_usd"] == "1.0000"
    assert end["tokens"] == {"input": 100, "output": 20, "cache_read": 3, "cache_creation": 4}
    assert lines(fake.out / "costs.jsonl") == [end]           # the stage's costs file holds the judge's end line too
    raw = fake.out / done["raw_path"]
    assert done["raw_path"] == "grades/run1.judge-raw.txt" and json.loads(raw.read_text())["result"] == '{"claims": []}'
    assert "All good." in (fake.out / "grades" / "run1.judge-prompt.txt").read_text()

    # One fenced JSON object is read; prose, two objects, a list or a fence holding no object is never guessed at (the
    # whole rule: test_judge_answer_must_be_exactly_one_object_with_its_key).
    fake.set(result='Here it is:\n```json\n{"claims": [{"text": "x"}]}\n```\n')
    assert ask(module, fake, "run2")["answer"] == {"claims": [{"text": "x"}]}
    for number, said in enumerate(['The claims look backed to me.', '{"claims": []} {"claims": []}', '[1, 2]',
                                   '```json\n{"a": 1}\n```\n```json\n{"b": 2}\n```', '```json\nnot json\n```']):
        fake.set(result=said)
        done = ask(module, fake, "bad%d" % number)
        assert done["answer"] == {"error": "judge_unparseable"}, said
        assert done["cost_usd"] == 0.03                       # what it cost is still recorded
    # A failed call is an error answer, not a guess; a cost the CLI did not report is unknown, never 0.
    fake.set(exit=1)
    done = ask(module, fake, "failed")
    assert done["status"] == "failed" and done["answer"] == {"error": "judge_failed"} and done["cost_usd"] == 0.03
    fake.set(cost=None)
    done = ask(module, fake, "nocost")
    assert (done["cost_usd"], done["cost_unknown"]) == (None, True)
    assert lines(fake.ledger)[-1]["cost_unknown"] is True and lines(fake.ledger)[-1]["cost_usd"] is None
    assert len(fake.calls()) == 9 and len(lines(fake.ledger)) == 18

    # Refusals call nothing and write no ledger line: an unknown cost already in the ledger, no key, a flag the installed
    # CLI does not list, and a ledger whose budget is spent.
    fake.set()
    with pytest.raises(module.JudgeRefused):
        ask(module, fake, "after-unknown")
    clean = tmp_path / "clean" / "costs.jsonl"
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(module.JudgeRefused):
        ask(module, fake, "no-key", ledger=clean)
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    fake.set(help_flags=[f for f in FLAGS if f != "--bare"])
    with pytest.raises(module.JudgeRefused):
        ask(module, fake, "no-flag", ledger=clean)
    fake.set()
    spent = tmp_path / "spent" / "costs.jsonl"
    spent.parent.mkdir()
    spent.write_text(json.dumps({"event": "start", "run_id": "r0"}) + "\n" + json.dumps(
        {"event": "end", "run_id": "r0", "cost_usd": 1.0, "cost_unknown": False}) + "\n")
    with pytest.raises(module.JudgeRefused):
        ask(module, fake, "spent", ledger=spent, budget_usd=1.0)
    assert len(lines(fake.ledger)) == 18 and len(lines(spent)) == 2 and not clean.exists() and len(fake.calls()) == 9


def test_judge_runs_isolated_with_no_tools_and_the_key_only_through_its_helper(fake, tmp_path):
    """Ruling 3: a fresh environment of exactly the agent's names, a temporary home and configuration (removed afterwards),
    the key only through apiKeyHelper, no tools, no plugins, no MCP servers, slash commands off, and the raw output redacted."""
    module = judge_module()
    fake.set(result='{"claims": [], "note": "KEY"}')
    done = ask(module, fake, stage_remaining_usd=0.4)
    call = fake.calls()[0]
    assert set(call["env"]) - {"PWD", "SHLVL", "_", "LC_CTYPE", "__CF_USER_TEXT_ENCODING"} == {
        "PATH", "HOME", "CLAUDE_CONFIG_DIR", "DISABLE_TELEMETRY", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"}
    assert (call["env"]["DISABLE_TELEMETRY"], call["env"]["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"]) == ("1", "1")
    assert SECRET not in json.dumps(call["env"]) and SECRET not in json.dumps(call["argv"]) and SECRET not in call["stdin"]
    assert call["helped"] == SECRET                            # the key reaches the CLI through its helper only
    assert set(call["settings"]) == {"apiKeyHelper"} and call["mcp"] == {"mcpServers": {}}
    home, config = call["env"]["HOME"], call["env"]["CLAUDE_CONFIG_DIR"]
    assert call["cwd"] == os.path.realpath(home) or call["cwd"] == home
    for made in (home, config, os.path.dirname(call["settings"]["apiKeyHelper"].strip("'"))):
        assert not os.path.exists(made), made                   # temporary, and removed once the call is done
    assert os.path.realpath(home) != os.path.realpath(os.path.expanduser("~"))
    argv = call["argv"]
    assert argv[:4] == ["-p", "--output-format", "json", "--model"] and argv[4] == "test-judge"
    assert argv[argv.index("--tools") + 1] == ""               # no tools at all
    for flag in ("--bare", "--disable-slash-commands", "--strict-mcp-config", "--no-session-persistence"):
        assert flag in argv
    assert argv[argv.index("--setting-sources") + 1] == "project"
    assert not {"--plugin-dir", "--allowedTools", "--verbose", "--add-dir"} & set(argv)
    assert argv[argv.index("--max-budget-usd") + 1] == "0.4000"     # the stage's remainder is smaller than the ledger's
    assert done["answer"] == {"claims": [], "note": "[REDACTED:ANTHROPIC_API_KEY]"}
    saved = "".join(p.read_text() for p in (fake.out / "grades").iterdir())
    assert SECRET not in saved and SECRET not in (fake.out / "costs.jsonl").read_text()
    assert SECRET not in fake.ledger.read_text()


def test_judge_answer_must_be_exactly_one_object_with_its_key(fake):
    """Review Focus 5: an answer is read only when it is exactly one JSON object, the whole text or the text's one fenced
    block with no other object outside it, and that object holds the key the call asks for (``required``). No object, two
    objects, a fenced block beside a bare object, a list, or a fence that holds no object is ``judge_unparseable``; one
    object without the key is ``judge_answer_malformed`` naming the key. Nothing is guessed and no partial answer is
    returned."""
    module = judge_module()
    read = module.parse_answer
    unparseable = {"error": "judge_unparseable"}
    whole = {"claims": [{"text": "x", "backed": False, "calls": []}]}
    text = json.dumps(whole)
    assert read(text, "claims") == whole and read("\n  " + text + "\n", "claims") == whole
    assert read("```json\n%s\n```" % text, "claims") == whole
    assert read("Here it is:\n```json\n%s\n```\nThe {evidence} placeholder is a path." % text, "claims") == whole
    assert read(json.dumps(dict(whole, scenarios=[])), "claims") == dict(whole, scenarios=[])
    for said in (None, 7, "", "The claims look backed.", "[1, 2]", "Answer: " + text, text + " " + text,
                 text + "\n" + text, "```json\n%s\n```\n```json\n%s\n```" % (text, text),
                 text + "\n```json\n%s\n```" % text, "```json\n%s\n```\n{\"scenarios\": []}" % text,
                 "Note: {\"a\": 1}\n```json\n%s\n```" % text, "```json\nnot json\n```", "```json\n[1]\n```"):
        assert read(said, "claims") == unparseable, said
    for said in ('{"scenarios": []}', '```json\n{"scenarios": []}\n```', "{}"):
        assert read(said, "claims") == {"error": "judge_answer_malformed", "missing": "claims"}, said
    assert read('{"claims": []}', "scenarios") == {"error": "judge_answer_malformed", "missing": "scenarios"}

    # Through the judge: the call names its rubric's key; an answer without it is malformed, and its cost is still recorded.
    fake.set(result='{"scenarios": []}')
    done = ask(module, fake, "nokey", required="claims")
    assert done["answer"] == {"error": "judge_answer_malformed", "missing": "claims"}
    assert (done["status"], done["cost_usd"]) == ("ok", 0.03)
    fake.set(result='{"claims": [], "scenarios": []}')
    assert ask(module, fake, "both", required="scenarios")["answer"] == {"claims": [], "scenarios": []}


def _at(hour, minute):
    import time
    return time.struct_time((2026, 1, 1, hour, minute, 0, 3, 1, 0))


def test_no_paid_call_starts_in_the_quiet_window(fake, monkeypatch):
    """6a.3: inside 23:20-00:00 local time the judge is refused (quiet_window) and writes no ledger line; the CLI is not called."""
    import time
    module = judge_module()
    monkeypatch.setattr(time, "localtime", lambda *a: _at(23, 30))
    with pytest.raises(module.JudgeRefused, match="quiet_window"):
        ask(module, fake)
    assert not fake.ledger.exists() and fake.calls() == []
    monkeypatch.setattr(time, "localtime", lambda *a: _at(23, 19))
    assert ask(module, fake)["status"] == "ok" and len(lines(fake.ledger)) == 2


def test_every_ledger_line_carries_the_stage(fake, monkeypatch):
    """6a.3: stage= puts the stage on the judge call's start and end lines; without it neither carries one."""
    import time
    monkeypatch.setattr(time, "localtime", lambda *a: _at(12, 0))
    module = judge_module()
    ask(module, fake, stage="s1")
    assert {line["stage"] for line in lines(fake.ledger)} == {"s1"} and len(lines(fake.ledger)) == 2
    ask(module, fake, subject="run2")
    assert ["stage" in line for line in lines(fake.ledger)[2:]] == [False, False]


# -- 6a.1: three votes, a majority, and a fresh material delimiter per call --------------------------------------------------

OLD_CLOSING_FORM = "<" + "/" + "material" + ">"        # the former fixed closing delimiter, built from parts


def tags_in(prompt):
    """The tag a saved prompt names: the one its last line closes."""
    last = prompt.rstrip().splitlines()[-1]
    assert last.startswith("</") and last.endswith(">"), last
    return last[2:-1]


def test_material_delimiter_is_fresh_per_call_and_absent_from_the_material(fake, monkeypatch):
    """Review Focus 1: the tag that closes the material is drawn again while it occurs in the text it must not occur in
    (the material and the rubric), so no run text closes the material early; and each call of a grade has its own tag."""
    import time
    monkeypatch.setattr(time, "localtime", lambda *a: _at(12, 0))
    module = judge_module()
    material = {"final": " ".join(["neutral words", OLD_CLOSING_FORM, "material-00aa"])}
    with monkeypatch.context() as scoped:
        draws = iter(["00aa", "11bb"])
        scoped.setattr(module.secrets, "token_hex", lambda n: next(draws))   # the first draw occurs in the text
        tag = module.fresh_tag(json.dumps(material))
    prompt = module.compose("Rubric text.", material, tag)
    assert tag == "material-11bb" and prompt.count("</%s>" % tag) == 1 and prompt.count("<%s>" % tag) == 1
    assert prompt.rstrip().endswith("</%s>" % tag) and tag in prompt.split("<%s>" % tag)[0]    # the prompt names the tag
    assert module.json.loads(prompt.split("<%s>" % tag)[1].split("</%s>" % tag)[0])["final"] == material["final"]

    # Every call of one grade has its own tag, and none occurs in the material.
    module = judge_module()
    done = module.run_votes("Answer with one JSON object.", material, model="test-judge", budget_usd=1.0, ledger=fake.ledger,
                            out=fake.out, required="claims", subject="run1")
    saved = [(fake.out / "grades" / ("run1.v%d.judge-prompt.txt" % n)).read_text() for n in (1, 2, 3)]
    tags = [tags_in(text) for text in saved]
    assert len(set(tags)) == 3 and all(t.startswith("material-") for t in tags)
    assert all(t not in json.dumps(material) for t in tags) and len(done["calls"]) == 3
    assert [json.loads(c["stdin"].split("<%s>" % t)[1].split("</%s>" % t)[0]) for c, t in zip(fake.calls(), tags)] == [material] * 3


def test_hard_metric_needs_two_agreeing_parseable_answers(fake):
    """Review Focus 2: majority() of three: agree, majority, split, insufficient (fewer than two parse)."""
    module = judge_module()
    A, B, C, BAD = {"v": 1}, {"v": 2}, {"v": 3}, {"error": "judge_unparseable"}
    assert module.majority([A, A, A]) == (A, "agree") and module.majority([True, True, True]) == (True, "agree")
    assert module.majority([A, A, B]) == (A, "majority") and module.majority([B, A, A]) == (A, "majority")
    assert module.majority([A, A, BAD]) == (A, "majority") and module.majority([False, True, False]) == (False, "majority")
    assert module.majority([A, B, C]) == (None, "split") and module.majority([A, B, BAD]) == (None, "split")
    assert module.majority([A, BAD, BAD]) == (None, "insufficient") and module.majority([BAD, BAD, BAD]) == (None, "insufficient")
    assert module.majority([None, A, A]) == (A, "majority")           # an absent value is not an answer


def test_run_votes_makes_three_calls_names_their_files_and_passes_the_stage_through(fake, monkeypatch):
    import time
    monkeypatch.setattr(time, "localtime", lambda *a: _at(12, 0))
    module = judge_module()
    fake.set(cost=0.05)
    done = module.run_votes("Answer with one JSON object.", {"final_message": "x"}, model="test-judge", budget_usd=1.0,
                            ledger=fake.ledger, out=fake.out, required="claims", subject="run1", stage="s1",
                            stage_remaining_usd=0.2)
    assert module.VOTES == 3 and done["answers"] == [{"claims": []}] * 3 and len(done["calls"]) == 3
    assert done["cost_usd"] == pytest.approx(0.15)
    for n in (1, 2, 3):
        for kind in ("prompt", "raw", "stderr"):
            assert (fake.out / "grades" / ("run1.v%d.judge-%s.txt" % (n, kind))).is_file()
    assert [x["case_id"] for x in lines(fake.ledger) if x["event"] == "end"] == ["judge:run1.v%d" % n for n in (1, 2, 3)]
    assert {x["stage"] for x in lines(fake.ledger)} == {"s1"}
    caps = [c["argv"][c["argv"].index("--max-budget-usd") + 1] for c in fake.calls()]
    assert caps == ["0.2000", "0.1500", "0.1000"]                    # each call: what the stage had left after the earlier ones

    # Nothing left of the stage: the later votes are not made and count as unparseable answers.
    fake.ledger.unlink()
    fake.set(cost=0.15)
    done = module.run_votes("Answer with one JSON object.", {"final_message": "x"}, model="test-judge", budget_usd=1.0,
                            ledger=fake.ledger, out=fake.out, required="claims", subject="run2", stage_remaining_usd=0.2)
    assert [c.get("called") for c in done["calls"]] == [True, True, False]
    assert done["answers"][2] == {"error": "judge_unparseable"} and done["answers"][:2] == [{"claims": []}] * 2


def test_run_votes_lets_a_quiet_window_refusal_through(fake, monkeypatch):
    import time
    module = judge_module()
    monkeypatch.setattr(time, "localtime", lambda *a: _at(23, 30))
    with pytest.raises(module.JudgeRefused, match="quiet_window"):
        module.run_votes("Answer.", {"final_message": "x"}, model="test-judge", budget_usd=1.0, ledger=fake.ledger,
                         out=fake.out, required="claims", subject="run1", stage="s1")
    assert not fake.ledger.exists() and fake.calls() == []


def test_run_votes_never_reports_a_partial_cost_as_complete(tmp_path):
    """A vote made with an unknown cost makes the votes' cost unknown (None), however many others are known: an unreported
    cost is never 0 and never left out of a sum that looks complete."""
    module = judge_module()

    def calls_costing(*costs):
        queue = list(costs)

        def fake_judge(rubric, material, **given):
            cost = queue.pop(0)
            return {"answer": {"claims": []}, "model": given["model"], "cost_usd": cost, "cost_unknown": cost is None,
                    "raw_path": None, "judge_id": "j", "status": "ok"}
        return fake_judge
    for costs, want in (((0.1, 0.2, 0.3), 0.6), ((0.1, None, 0.3), None), ((None, None, None), None)):
        done = module.run_votes("R", {"final_message": "x"}, model="m", budget_usd=1.0, ledger=tmp_path / "l.jsonl",
                                out=tmp_path, required="claims", subject="run1", judge=calls_costing(*costs))
        assert done["cost_usd"] == pytest.approx(want) if want is not None else done["cost_usd"] is None, costs
