from __future__ import annotations

import json
from pathlib import Path

from helpers import base
from qa import config, ledger, state, workspace

INIT = {"kernel_version": "0.1.0-dev", "schema_version": "1", "config_hash": "sha256:" + "0" * 64}


def test_skeleton():
    assert set(state.fold([])) == {"executions", "results", "tests", "findings", "authorizations", "config",
                                   "blocked_commands", "gates", "reports", "plans", "bundles", "violations", "heads", "worktrees",
                                   "requirements", "criteria", "assumptions", "risks", "testcases", "links", "fixes", "revalidations", "files",
                                   "baselines"}


def test_unknown_type_is_violation():
    s = state.fold([{"id": "EVT-X", "type": "made.up", "data": {}}])
    assert s["violations"] == [{"event": "EVT-X", "kind": "unknown_type"}]


def test_invalid_data_is_violation_and_not_reduced():
    s = state.fold([{"id": "EVT-Y", "type": "workspace.initialized", "data": {"x": 1}}])
    assert s["violations"] == [{"event": "EVT-Y", "kind": "invalid_data"}]
    assert s["config"] == {"accepted_hash": None, "accepted_basis": "user", "history": [], "drift": []}


def test_accepted_basis_counts_in_the_state_hash_only_when_ci_pinned():
    plain = state.empty_state()
    before_the_key = dict(plain, config={k: v for k, v in plain["config"].items() if k != "accepted_basis"})
    assert state.state_hash(plain) == state.state_hash(before_the_key)  # a ledger recorded before the key keeps its hash
    pinned = dict(plain, config=dict(plain["config"], accepted_basis="ci-pin"))
    assert state.state_hash(pinned) != state.state_hash(plain)


def test_initialized_sets_accepted_hash(ws, actor):
    ledger.append(ws, actor, "workspace.initialized", INIT)
    s = state.load(ws)
    assert s["config"]["accepted_hash"] == INIT["config_hash"]
    assert s["config"]["history"][0]["kind"] == "initialized"
    assert s["heads"][actor.session]["seq"] == 1


def test_rebuild_is_byte_identical(ws, actor):
    ledger.append(ws, actor, "workspace.initialized", INIT)
    state.rebuild(ws)
    first = {p.name: p.read_bytes() for p in ws.path("state").iterdir()}
    state.rebuild(ws)
    assert first == {p.name: p.read_bytes() for p in ws.path("state").iterdir()}


def test_rebuild_writes_each_key_and_summary(ws, actor):
    ledger.append(ws, actor, "workspace.initialized", INIT)
    state.rebuild(ws)
    names = {p.name for p in ws.path("state").iterdir()}
    assert names == {k + ".json" for k in state.empty_state()} | {"summary.json"}
    summary = json.loads(ws.path("state", "summary.json").read_text(encoding="utf-8"))
    assert summary["config"] == 1 and summary["heads"] == 1 and summary["executions"] == 0


def test_state_hash_ignores_gates_reports_heads():
    a, b = state.empty_state(), state.empty_state()
    b["gates"]["GATE-001"] = {}
    b["reports"]["RPT-001"] = {}
    b["heads"]["S-x"] = {}
    assert state.state_hash(a) == state.state_hash(b)
    b["findings"]["F-1"] = {}
    assert state.state_hash(a) != state.state_hash(b)


def test_every_reducer_has_an_event_schema():
    from qa import resource_dir

    for type_ in state.REDUCERS:
        assert (resource_dir("schemas") / "events" / (type_ + ".schema.json")).is_file(), type_


def test_fold_reraises_non_schema_errors(monkeypatch):
    import pytest
    from qa.errors import QaError

    def boom(*a, **k):
        raise QaError("resource_missing", "x")

    monkeypatch.setattr(state.schema, "validate", boom)
    with pytest.raises(QaError) as e:
        state.fold([{"id": "EVT-Z", "type": "workspace.initialized", "data": INIT}])
    assert e.value.code == "resource_missing"


# The hash of tests/unit/milestone2-events.json as the milestone 2 kernel (a8460cc) computed it: that kernel folded the ledger and
# hashed the state without the worktrees key. The file is a milestone 2 ledger (one passing run), so no event is new.
MILESTONE_2_HASH = "sha256:fda6837b1cb743887acd09ec943d29273b3a5cb89ce754739526daf45f452dd4"


def test_state_hash_of_a_milestone_2_ledger_is_unchanged():
    events = json.loads((Path(__file__).parent / "milestone2-events.json").read_text(encoding="utf-8"))
    folded = state.fold(events)
    assert folded["violations"] == [] and len(folded["executions"]) == 1 and folded["worktrees"] == {}
    assert state.state_hash(folded) == MILESTONE_2_HASH


# A second frozen ledger: two findings, a dedupe of one into the other, then a later `finding update` of the kept finding. The
# hash is what the milestone 2 kernel (a8460cc) computed for it. Events settle in the order they were recorded, so the dedupe
# links are replaced by the later update, not added to it twice.
MILESTONE_2_DEDUPE_HASH = "sha256:c797354b801a0f494cd6e4a0a0fe5349979152a08527a836cc9280ef887e3d99"


def test_state_hash_of_a_milestone_2_ledger_with_a_dedupe_then_an_update_is_unchanged():
    events = json.loads((Path(__file__).parent / "milestone2-dedupe-events.json").read_text(encoding="utf-8"))
    assert [e["type"] for e in events] == ["finding.opened", "finding.opened", "finding.deduplicated", "finding.updated"]
    folded = state.fold(events)
    assert folded["violations"] == [] and folded["findings"]["FND-001"]["links"]["duplicates"] == ["FND-002"]
    assert state.state_hash(folded) == MILESTONE_2_DEDUPE_HASH


def test_a_new_key_counts_once_it_holds_something():
    base = state.fold([])
    held = dict(base, worktrees={".qa/work/wt-0": {"commit": "0" * 40, "event": "EVT-1", "removed": None}})
    assert state.state_hash(held) != state.state_hash(base)


def test_new_record_keys_are_left_out_of_the_hash_while_empty():
    base = state.fold([])
    for key in ("requirements", "criteria", "assumptions", "risks", "testcases", "links"):
        assert key in base and not base[key]
    stripped = {k: v for k, v in base.items() if k not in ("requirements", "criteria", "assumptions", "risks", "testcases", "links")}
    assert state.state_hash(base) == state.state_hash(stripped)
    held = dict(base, links=[{"source": "AC-001.1", "relation": "verified_by", "target": "TC-001", "event": "EVT-1"}])
    assert state.state_hash(held) != state.state_hash(base)


# --------------------------------------------------------------------------- workspace.initialized after ci.begun (milestone 5b)

def _event(number, event_type, data):
    return {"id": "EVT-%026d" % number, "type": event_type, "data": data}


def test_initialized_after_ci_begun_keeps_the_pinned_hash():
    """Rule: in a CI-pinned workspace only ci.begun sets the accepted configuration. Location: the workspace.initialized
    reducer. Input class: an initialization folded after the pin, matched or not. The entry stays in the history, marked
    ignored, and settling a gate.policy_accepted whose proposal never appears does not bring its hash back."""
    pinned, default = "sha256:" + "1" * 64, "sha256:" + "2" * 64
    begun = _event(1, "ci.begun", {"expected": pinned, "found": pinned, "matched": True, "runner": {}})
    accepted = _event(2, "config.accepted", {"hash": pinned, "approval": "ci-pin " + pinned, "basis": "ci-pin"})
    initialized = _event(3, "workspace.initialized", dict(INIT, config_hash=default))
    orphan = _event(4, "gate.policy_accepted", {"proposal": "EVT-" + "9" * 26, "approval": "yes", "config_hash": default})
    st = state.fold([begun, accepted, initialized])
    assert (st["config"]["accepted_hash"], st["config"]["accepted_basis"]) == (pinned, "ci-pin")
    assert st["config"]["history"][-1] == {"event": initialized["id"], "kind": "initialized", "hash": default,
                                           "ignored": "ci_pinned"}
    assert state.fold([begun, accepted, initialized, orphan])["config"]["accepted_hash"] == pinned
    unmatched = dict(begun, data=dict(begun["data"], found=default, matched=False))
    for events in ([unmatched, initialized], [unmatched, initialized, orphan]):
        st = state.fold(events)
        assert st["config"]["accepted_hash"] is None and st["config"]["history"][1]["ignored"] == "ci_pinned"
    plain = state.fold([initialized])  # no pin: initialization accepts the file as before
    assert plain["config"]["accepted_hash"] == default and "ignored" not in plain["config"]["history"][0]


# --------------------------------------------------------------------------- a workspace of the previous kernel (milestone 6c)

def test_a_workspace_of_the_previous_kernel_still_opens(tmp_path, qa_cli):
    """``workspace-0.1.0-dev.json`` holds the files of a workspace that the kernel of d216f88 (``0.1.0-dev``) made through a
    skill's launcher: trust, one passing run, a finding and a gate verdict, with the state hash that kernel computed. Its two
    keys were 32 zero bytes, so no key file is stored, and what it signed still counts here."""
    saved = json.loads((Path(__file__).parent / "workspace-0.1.0-dev.json").read_text(encoding="utf-8"))
    ws = workspace.Workspace(root=tmp_path, qa_dir=tmp_path / ".qa")
    for name in workspace.SUBDIRS:
        ws.path(name).mkdir(parents=True)
    for name, text in saved["files"].items():
        ws.path(name).parent.mkdir(parents=True, exist_ok=True)
        ws.path(name).write_bytes(text.encode("utf-8"))
    for name in ("authority.key", "redaction.key"):
        ws.path(name).write_bytes(bytes(32))
    before = list(ledger.iter_all_events(ws))
    assert before[0]["data"]["kernel_version"] == saved["kernel_version"] == "0.1.0-dev"

    code, out = qa_cli("ledger", "verify", workspace=tmp_path)
    assert (code, out["problems"]) == (0, [])
    st = state.load(ws)
    assert state.state_hash(st) == saved["state_hash"] and st["violations"] == []
    assert st["config"]["accepted_hash"] == config.current_hash(ws)      # the approval the old kernel signed still counts
    assert (len(st["executions"]), list(st["findings"]), list(st["gates"])) == (1, ["FND-001"], ["GATE-001"])

    (tmp_path / "f.json").write_text(json.dumps(base(refs=dict(base()["refs"], location="app/other.py"))))
    code, out = qa_cli("finding", "add", "--json", tmp_path / "f.json", workspace=tmp_path)
    assert (code, out["ok"]) == (0, True)
    assert qa_cli("config", "set", "defaults.flaky_reruns", "2", "--approval", "two are enough", workspace=tmp_path)[0] == 0      # signed
    after = list(ledger.iter_all_events(ws))
    assert after[:len(before)] == before and [e["type"] for e in after[len(before):]] == ["finding.opened", "config.changed"]
    assert after[len(before)]["prev"] == before[-1]["hash"]
    code, out = qa_cli("ledger", "verify", workspace=tmp_path)
    assert (code, out["problems"]) == (0, [])
