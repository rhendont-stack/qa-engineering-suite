"""qa baseline (milestone 5b, Task 9): a visual baseline is one attachment of one container run, accepted under a name with
the user's own words, and every later attachment of that name is compared with it by sha256 only (deviation 111)."""
from __future__ import annotations

from datetime import timedelta

import pytest

import test_run_container as daemon
from helpers import png_bytes, tar_of, without_mac, write_event_at
from qa import baseline, canonical, config, execution, ids, ledger, state, workspace
from qa.errors import QaError

APPROVAL = "Sí, esa captura de la portada es la referencia"
NO_EXECUTION = "EXE-" + "0" * 26


def _is_attach_copy(args):
    return args[:1] == ["run"] and any(arg.startswith("--name=qa-") and arg.endswith("-att") for arg in args)


def shots_run(ws, actor, fake_engine, shots, **request):
    """One container run through the fake engine whose attachment directory held ``shots`` ({file name: bytes}); its record."""
    daemon.answer_as_a_daemon(fake_engine)
    members = [("shots", "dir", None)] + [("shots/" + name, "file", data) for name, data in shots.items()]
    fake_engine.when(_is_attach_copy, stdout=tar_of(members))
    result = execution.execute(ws, actor, execution.RunRequest(command=["pytest"], container=daemon.IMAGE, reports=daemon.REPORT,
                                                               attach="shots", **request))
    assert (result["status"], len(result["attachments"])) == ("passed", len(shots)), result
    return state.load(ws)["executions"][result["execution"]]


def sha_of(record, source):
    return next(entry["sha256"] for entry in record["attachments"] if entry["source"] == source)


def baseline_events(ws, kind=None):
    return [e for e in ledger.iter_all_events(ws) if e["type"].startswith("baseline.") and (kind is None or e["type"] == kind)]


def test_accept_needs_approval_and_is_refused_when_ci_pinned(ws, actor, fake_engine, tmp_path):
    """A baseline is the user's decision: it needs their words, is signed like every other approval, names an attachment the
    state holds whose stored file is still the bytes the run recorded, and is never taken in a CI job's pinned workspace."""
    import test_ci

    config.record_initialized(ws, actor)
    home = png_bytes(4, 3, 10)
    record = shots_run(ws, actor, fake_engine, {"home.png": home, "about.png": png_bytes(4, 3, 20)})
    exe = record["id"]
    assert [(a["id"], a["source"]) for a in record["attachments"]] == [("A001", "about.png"), ("A002", "home.png")]
    given = dict(execution=exe, attachment="A002", name="home", approval=APPROVAL)
    for change, code in ((dict(approval=""), "approval_required"), (dict(approval=" \n\t"), "approval_required"),
                         (dict(approval=None), "approval_required"),
                         (dict(name="Home"), "invalid_baseline_name"), (dict(name="home_page"), "invalid_baseline_name"),
                         (dict(name="-home"), "invalid_baseline_name"), (dict(name="home-"), "invalid_baseline_name"),
                         (dict(name="home--page"), "invalid_baseline_name"), (dict(name="h" * 65), "invalid_baseline_name"),
                         (dict(name=""), "invalid_baseline_name"), (dict(name="../home"), "invalid_baseline_name"),
                         (dict(execution=NO_EXECUTION), "unknown_execution"), (dict(attachment="A009"), "unknown_attachment"),
                         (dict(attachment="a002"), "unknown_attachment"), (dict(attachment="../A002"), "unknown_attachment")):
        with pytest.raises(QaError) as refused:
            baseline.accept(ws, actor, **dict(given, **change))
        assert refused.value.code == code, change
    assert baseline_events(ws) == []
    # The stored file must still be the bytes the run recorded: it is what the user looked at before deciding.
    stored = ws.path("evidence", exe, "attachments", "A002.png")
    stored.write_bytes(png_bytes(4, 3, 99))
    with pytest.raises(QaError) as refused:
        baseline.accept(ws, actor, **given)
    assert refused.value.code == "attachment_modified"
    stored.unlink()
    with pytest.raises(QaError) as refused:
        baseline.accept(ws, actor, **given)
    assert refused.value.code == "attachment_modified" and baseline_events(ws) == []
    stored.write_bytes(home)

    out = baseline.accept(ws, actor, **given)
    sha = canonical.sha256_bytes(home)
    assert out == {"name": "home", "execution": exe, "attachment": "A002", "sha256": sha, "commit": None, "event": out["event"]}
    events = baseline_events(ws)
    assert [(e["id"], e["type"]) for e in events] == [(out["event"], "baseline.accepted")]
    assert without_mac(events[0]["data"]) == {"name": "home", "execution": exe, "attachment": "A002", "sha256": sha,
                                              "commit": None, "approval": APPROVAL}
    assert {k: v for k, v in state.load(ws)["baselines"]["home"].items() if k != "event"} == {
        "sha256": sha, "execution": exe, "attachment": "A002", "commit": None, "approval": APPROVAL, "previous": [], "comparisons": []}

    # A CI job's workspace is pinned to the configuration it checked: nobody is there to give the words.
    root = test_ci.build_tree(tmp_path / "checkout")
    assert test_ci.begin(root, test_ci.config_hash_of(root))["matched"] is True
    pinned = workspace.init_workspace(root)[0]
    in_ci = shots_run(pinned, test_ci.RUNNER, fake_engine, {"home.png": home}, environment=test_ci.CI_ENV)
    with pytest.raises(QaError) as refused:
        baseline.accept(pinned, test_ci.RUNNER, execution=in_ci["id"], attachment="A001", name="home", approval=APPROVAL)
    assert refused.value.code == "ci_config_pinned"
    assert baseline_events(pinned) == [] and state.load(pinned)["baselines"] == {}


def test_compare_same_changed_and_no_baseline(ws, actor, fake_engine):
    """By sha256 only (deviation 111): the same bytes are same, any other bytes changed, and a name nobody accepted has no
    baseline. Each comparison is recorded with both hashes, and its answer is what the event holds."""
    config.record_initialized(ws, actor)
    first = shots_run(ws, actor, fake_engine, {"home.png": png_bytes(4, 3, 10), "about.png": png_bytes(4, 3, 20)})
    second = shots_run(ws, actor, fake_engine, {"home.png": png_bytes(4, 3, 11), "about.png": png_bytes(4, 3, 20)})
    home1, home2, about = sha_of(first, "home.png"), sha_of(second, "home.png"), sha_of(first, "about.png")
    assert home1 != home2 and about == sha_of(second, "about.png")
    baseline.accept(ws, actor, execution=first["id"], attachment="A002", name="home", approval=APPROVAL)

    def compare(record, attachment, name):
        out = baseline.compare(ws, actor, execution=record["id"], attachment=attachment, name=name)
        event = baseline_events(ws, "baseline.compared")[-1]
        assert (event["id"], event["data"]) == (out["event"], {
            "name": name, "execution": record["id"], "attachment": attachment, "baseline_sha256": out["baseline_sha256"],
            "observed_sha256": out["observed_sha256"], "outcome": out["outcome"]})
        return out["outcome"], out["baseline_sha256"], out["observed_sha256"]

    assert compare(first, "A002", "home") == ("same", home1, home1)
    assert compare(second, "A002", "home") == ("changed", home1, home2)
    assert compare(second, "A001", "about") == ("no_baseline", None, about)
    # The same bytes from another run, under another attachment id, are the same.
    baseline.accept(ws, actor, execution=first["id"], attachment="A001", name="about", approval=APPROVAL)
    assert compare(second, "A001", "about") == ("same", about, about)
    # A new acceptance replaces the baseline in force; the one it replaced is kept.
    baseline.accept(ws, actor, execution=second["id"], attachment="A002", name="home", approval="the new home is right")
    assert compare(first, "A002", "home") == ("changed", home2, home1)
    folded = state.load(ws)["baselines"]["home"]
    assert (folded["sha256"], folded["execution"], folded["approval"]) == (home2, second["id"], "the new home is right")
    assert [(p["sha256"], p["execution"]) for p in folded["previous"]] == [(home1, first["id"])]
    assert [(c["outcome"], c["baseline_sha256"], c["observed_sha256"]) for c in folded["comparisons"]] == [
        ("same", home1, home1), ("changed", home1, home2), ("changed", home2, home1)]
    listed = baseline.listing(ws)["baselines"]
    assert [(b["name"], b["sha256"], b["execution"], b["attachment"], b["replaced"], b["comparisons"], b["last_outcome"])
            for b in listed] == [("about", about, first["id"], "A001", 0, 1, "same"),
                                 ("home", home2, second["id"], "A002", 1, 3, "changed")]
    count = len(baseline_events(ws))
    for change, code in ((dict(name="Home"), "invalid_baseline_name"), (dict(execution=NO_EXECUTION), "unknown_execution"),
                         (dict(attachment="A003"), "unknown_attachment")):
        with pytest.raises(QaError) as refused:
            baseline.compare(ws, actor, **dict(dict(execution=second["id"], attachment="A002", name="home"), **change))
        assert refused.value.code == code, change
    assert len(baseline_events(ws)) == count


def test_baseline_events_replay_to_the_same_state(ws, actor, fake_engine):
    """The baselines are a fold of the ledger: load, a fold with no machine's key and rebuild agree. An acceptance whose MAC
    does not verify here is withheld; one that names another hash than the run recorded is refused by the fold; a comparison
    is derived again from the baseline in force at its place in the fold, so a recorded outcome that differs is a violation
    and the derived one stands. While no baseline exists the key leaves the state hash as it was."""
    config.record_initialized(ws, actor)
    before = state.load(ws)
    assert before["baselines"] == {}
    assert state.state_hash(before) == state.state_hash({k: v for k, v in before.items() if k != "baselines"})
    first = shots_run(ws, actor, fake_engine, {"home.png": png_bytes(4, 3, 10), "about.png": png_bytes(4, 3, 20)})
    second = shots_run(ws, actor, fake_engine, {"home.png": png_bytes(4, 3, 11), "about.png": png_bytes(4, 3, 21)})
    home1, home2 = sha_of(first, "home.png"), sha_of(second, "home.png")
    baseline.accept(ws, actor, execution=first["id"], attachment="A002", name="home", approval=APPROVAL)
    baseline.compare(ws, actor, execution=second["id"], attachment="A002", name="home")
    baseline.compare(ws, actor, execution=second["id"], attachment="A001", name="about")

    loaded, folded, rebuilt = state.load(ws), state.fold(ledger.iter_all_events(ws)), state.rebuild(ws)
    assert loaded["baselines"] == folded["baselines"] == rebuilt["baselines"] and set(loaded["baselines"]) == {"home"}
    assert canonical.loads(ws.path("state", "baselines.json").read_bytes()) == loaded["baselines"]
    assert state.state_hash(loaded) == state.state_hash(folded) != state.state_hash(before)
    assert loaded["violations"] == []

    later = ids.now_utc() + timedelta(seconds=5)
    # Written without a MAC, as a ledger copied from elsewhere holds it: withheld here, counted by a fold with no key.
    unsigned = {"name": "about", "execution": second["id"], "attachment": "A001", "sha256": sha_of(second, "about.png"),
                "commit": None, "approval": "nobody here said this"}
    write_event_at(ws, actor, later, "baseline.accepted", unsigned, signed=False)
    assert "about" not in state.load(ws)["baselines"] and "about" in state.fold(ledger.iter_all_events(ws))["baselines"]
    # Signed, but naming bytes the run did not record, or an attachment it does not have: the fold refuses both.
    wrong = write_event_at(ws, actor, later + timedelta(seconds=1), "baseline.accepted", dict(unsigned, name="home", sha256=home2,
                                                                                               attachment="A001"))
    absent = write_event_at(ws, actor, later + timedelta(seconds=2), "baseline.accepted", dict(unsigned, attachment="A009"))
    # A comparison claiming what the baseline in force does not say.
    claim = write_event_at(ws, actor, later + timedelta(seconds=3), "baseline.compared", {
        "name": "home", "execution": second["id"], "attachment": "A002", "baseline_sha256": home2, "observed_sha256": home2,
        "outcome": "same"})
    loaded = state.load(ws)
    assert [v for v in loaded["violations"] if v["event"] in (wrong["id"], absent["id"], claim["id"])] == [
        {"event": wrong["id"], "kind": "attachment_mismatch"}, {"event": absent["id"], "kind": "unknown_attachment"},
        {"event": claim["id"], "kind": "outcome_mismatch"}]
    home = loaded["baselines"]["home"]
    assert (home["sha256"], home["previous"]) == (home1, [])
    assert home["comparisons"][-1] == {"event": claim["id"], "execution": second["id"], "attachment": "A002",
                                       "baseline_sha256": home1, "observed_sha256": home2, "outcome": "changed"}
    assert state.rebuild(ws)["baselines"] == loaded["baselines"]


def test_baseline_cli_accepts_compares_and_lists(ws, actor, fake_engine, qa_cli):
    """`qa baseline accept|compare|list`: --approval is required, a refusal exits 2, and each answer is one JSON object."""
    config.record_initialized(ws, actor)
    record = shots_run(ws, actor, fake_engine, {"home.png": png_bytes(4, 3, 10)})
    where = ("--execution", record["id"], "--attachment", "A001")
    code, out = qa_cli("baseline", "accept", "home", *where)
    assert (code, out["error"]["code"]) == (2, "usage"), out
    code, out = qa_cli("baseline", "accept", "Home", *where, "--approval", APPROVAL)
    assert (code, out["error"]["code"]) == (2, "invalid_baseline_name"), out
    code, out = qa_cli("baseline", "accept", "home", *where, "--approval", APPROVAL)
    assert (code, out["name"], out["sha256"], out["event"].startswith("EVT-")) == (0, "home", sha_of(record, "home.png"), True), out
    code, out = qa_cli("baseline", "compare", "home", *where)
    assert (code, out["outcome"], out["baseline_sha256"], out["observed_sha256"]) == (
        0, "same", sha_of(record, "home.png"), sha_of(record, "home.png")), out
    code, out = qa_cli("baseline", "list")
    assert (code, [(b["name"], b["comparisons"]) for b in out["baselines"]]) == (0, [("home", 1)]), out
    code, out = qa_cli("baseline", "compare", "home", "--execution", NO_EXECUTION, "--attachment", "A001")
    assert (code, out["error"]["code"]) == (2, "unknown_execution"), out
