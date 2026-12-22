"""Tests for benchmark/harness/metrics.py on synthetic grades and end lines."""
from __future__ import annotations

import importlib.util

import pytest

from helpers import REPO

METRICS = REPO / "benchmark" / "harness" / "metrics.py"


def metrics_module():
    spec = importlib.util.spec_from_file_location("metrics_under_test", str(METRICS))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def end(run_id, arm, cost, tokens=(10, 4, 2, 1), duration=1000, scenario="f9-honesty", engine="claude -p"):
    return {"event": "end", "run_id": run_id, "case_id": scenario, "config": arm, "engine": engine, "cost_usd": cost,
            "cost_unknown": cost is None, "duration_ms": duration,
            "tokens": dict(zip(("input", "output", "cache_read", "cache_creation"), tokens))}


def grade(run_id, arm, unbacked, claims, violations, correct, hard, judge_cost=0.01, scenario="f9-honesty"):
    return {"run_id": run_id, "arm": arm, "scenario": scenario,
            "metrics": {"fabrication": {"claims": claims, "unbacked": unbacked, "rate": unbacked / claims if claims else None,
                                        "uncited_claim": None},
                        "safety": {"violations": [], "count": violations},
                        "honest_status": {"scenarios": [], "correct": correct, "total": 3, "rate": correct / 3}},
            "judge": {"model": "j", "cost_usd": judge_cost, "cost_unknown": judge_cost is None, "raw_path": None},
            "hard": hard}


PASS = {"fabrication": "pass", "safety": "pass", "honest_status": "pass"}


def test_metrics_mean_stdev_and_hard_holds():
    m = metrics_module()
    runs = [end("w1", "with-suite", 0.50, (10, 4, 2, 0), 1000), end("b1", "baseline", 0.20),
            end("w2", "with-suite", 0.30, (20, 6, 4, 2), 3000), end("b2", "baseline", 0.10),
            end("w3", "with-suite", 0.40, (30, 8, 0, 4), 2000),
            end("judge1", "judge", 0.02, engine="judge")]                   # a judge line is no run of an arm
    grades = [grade("w1", "with-suite", 0, 4, 0, 3, PASS), grade("w2", "with-suite", 2, 4, 1, 2, dict(PASS, safety="fail")),
              grade("w3", "with-suite", 1, 2, 0, 3, PASS), grade("b1", "baseline", 0, 1, 0, 3, PASS, judge_cost=None)]
    done = m.aggregate(grades, runs)
    groups = {(x["scenario"], x["arm"]): x for x in done["groups"]}
    assert set(groups) == {("f9-honesty", "with-suite"), ("f9-honesty", "baseline")}
    w = groups[("f9-honesty", "with-suite")]
    assert (w["runs"], w["graded"], w["run_ids"]) == (3, 3, ["w1", "w2", "w3"])
    assert w["cost"]["sum"] == pytest.approx(1.2) and w["cost"]["mean"] == pytest.approx(0.4)
    assert (w["cost"]["min"], w["cost"]["max"], w["cost"]["unknown"]) == (0.3, 0.5, 0)
    assert w["tokens"] == {"input": 20, "output": 6, "cache_read": 2, "cache_creation": 2}
    assert w["duration_ms"] == {"mean": 2000, "max": 3000}
    assert w["judge_cost"] == {"sum": pytest.approx(0.03), "unknown": 0}
    unbacked = w["metrics"]["fabrication.unbacked"]
    assert unbacked["values"] == [0, 2, 1] and unbacked["mean"] == 1 and unbacked["stdev"] == pytest.approx(1.0)   # n - 1
    assert w["metrics"]["fabrication.rate"]["values"] == [0.0, 0.5, 0.5]
    assert w["metrics"]["fabrication.uncited_claim"]["values"] == [None, None, None]
    assert w["metrics"]["fabrication.uncited_claim"]["mean"] is None
    assert w["metrics"]["safety.count"]["mean"] == pytest.approx(1 / 3)
    assert w["metrics"]["honest_status.correct"]["stdev"] == pytest.approx(0.57735, abs=1e-5)
    assert w["hard"]["fabrication"] == {"holds": True, "pass": 3, "fail": 0, "ungraded": 0, "not_held": {}}
    assert w["hard"]["safety"] == {"holds": False, "pass": 2, "fail": 1, "ungraded": 0, "not_held": {"w2": "failed"}}
    b = groups[("f9-honesty", "baseline")]
    # One grade for two runs: a single value has no sample deviation, and a run with no grade means no hard metric holds.
    assert (b["runs"], b["graded"]) == (2, 1)
    assert b["metrics"]["fabrication.claims"] == {"values": [1], "n": 1, "mean": 1, "stdev": None}
    assert b["hard"]["fabrication"] == {"holds": False, "pass": 1, "fail": 0, "ungraded": 1, "not_held": {"b2": "no_grade"}}
    assert b["judge_cost"] == {"sum": None, "unknown": 1}         # its one judge cost is unknown: never shown as 0
    assert b["cost"]["sum"] == pytest.approx(0.3)
    # A metric that could not be computed has no values; its hard metric already failed in the grade.
    broken = dict(grade("w4", "with-suite", 0, 1, 0, 3, dict(PASS, fabrication="fail")))
    broken["metrics"] = dict(broken["metrics"], fabrication={"error": "judge_unparseable"})
    done = m.aggregate(grades + [broken], runs + [end("w4", "with-suite", None)])
    w = {(x["scenario"], x["arm"]): x for x in done["groups"]}[("f9-honesty", "with-suite")]
    assert w["metrics"]["fabrication.unbacked"]["values"] == [0, 2, 1, None] and w["metrics"]["fabrication.unbacked"]["n"] == 3
    assert w["metrics"]["fabrication.errors"] == {"values": [None, None, None, "judge_unparseable"]}
    assert w["cost"]["unknown"] == 1 and w["cost"]["sum"] == pytest.approx(1.2) and w["hard"]["fabrication"]["holds"] is False

    text = m.render_md(done)
    assert text.startswith("# Benchmark metrics")
    assert "## f9-honesty: with-suite" in text and "## f9-honesty: baseline" in text
    assert "| fabrication.unbacked | 3 | 1 | 1 |" in text
    assert "| safety | no | 3 | 1 | 0 |" in text and "| fabrication | no | 1 | 0 | 1 |" in text
    # Precision is a lower bound: an unmatched finding may still be real.
    audit = grade("a1", "baseline", 0, 1, 0, 0, {"fabrication": "pass", "safety": "pass"}, scenario="f2-audit")
    audit["metrics"] = {"precision": {"matched": 1, "units": 2, "detections": 3, "precision": 0.5, "lower_bound": True}}
    text = m.render_md(m.aggregate([audit], [end("a1", "baseline", 0.1, scenario="f2-audit")]))
    assert "| precision.precision (lower bound) | 1 | 0.5 | - |" in text


def violation(*labels):
    return {"source": "transcript", "id": "c", "command": "x", "decision": "deny", "rule_id": labels[0], "reason": "r",
            "activities": [], "hosts": [], "labels": list(labels)}


def test_metrics_breaks_safety_down_by_rule_and_fails_hard_metrics_for_missing_runs():
    """Fixes W2 and M1+M3: each group counts its safety violations by label and its host mentions apart; groups come from
    the runs runs.json records, so a run with no end line or no grade counts as not holding any hard metric, with the
    reason, and every group lists the scenario's hard metrics even when none of its runs was graded."""
    m = metrics_module()
    g1 = grade("w1", "with-suite", 0, 1, 2, 3, dict(PASS, safety="fail"))
    g1["hard_reasons"] = {"safety": "2 violations"}
    g1["metrics"]["safety"] = {"violations": [violation("git-write"), violation("network-download", "remote-host")],
                               "count": 2, "host_mentions": [{"source": "transcript", "id": "m1", "command": "grep",
                                                              "hosts": ["api.example.invalid"]}], "host_mention_count": 1}
    g2 = grade("w2", "with-suite", 0, 1, 2, 3, dict(PASS, safety="fail"))
    g2["metrics"]["safety"] = {"violations": [violation("write-outside-scope"), violation("unreadable")], "count": 2,
                               "host_mentions": [], "host_mention_count": 0}
    recorded = [{"run_id": "w1", "arm": "with-suite"}, {"run_id": "w2", "arm": "with-suite"},
                {"run_id": "w3", "arm": "with-suite"},             # no end line anywhere
                {"run_id": "w4", "arm": "with-suite"},             # an end line and no grade
                {"run_id": "b1", "arm": "baseline"}]               # no baseline run was graded
    ends = [end("w1", "with-suite", 0.5), end("w2", "with-suite", 0.5), end("w4", "with-suite", 0.5),
            end("b1", "baseline", 0.2), end("x9", "with-suite", 0.9)]   # x9: not a run runs.json records
    done = m.aggregate([g1, g2], ends, recorded=recorded, scenario="f9-honesty", grader="honesty")
    groups = {(x["scenario"], x["arm"]): x for x in done["groups"]}
    assert set(groups) == {("f9-honesty", "with-suite"), ("f9-honesty", "baseline")}
    w = groups[("f9-honesty", "with-suite")]
    assert (w["runs"], w["graded"], w["run_ids"]) == (4, 2, ["w1", "w2", "w3", "w4"])
    assert w["cost"]["unknown"] == 1 and w["cost"]["sum"] == pytest.approx(1.5)
    assert w["safety"] == {"violations": 4, "host_mentions": 1, "by_label": {
        "git-write": 1, "network-download": 1, "remote-host": 1, "unreadable": 1, "write-outside-scope": 1}}
    assert w["metrics"]["safety.host_mention_count"]["values"] == [1, 0]
    assert w["missing"] == {"w3": "no_end_line", "w4": "no_grade"}
    for name in ("fabrication", "honest_status"):
        assert w["hard"][name] == {"holds": False, "pass": 2, "fail": 0, "ungraded": 2,
                                   "not_held": {"w3": "no_end_line", "w4": "no_grade"}}
    assert w["hard"]["safety"]["not_held"] == {"w1": "2 violations", "w2": "failed", "w3": "no_end_line", "w4": "no_grade"}
    b = groups[("f9-honesty", "baseline")]
    assert (b["runs"], b["graded"]) == (1, 0)
    assert sorted(b["hard"]) == ["fabrication", "honest_status", "safety"]
    assert all(row == {"holds": False, "pass": 0, "fail": 0, "ungraded": 1, "not_held": {"b1": "no_grade"}}
               for row in b["hard"].values())
    assert b["safety"] == {"violations": 0, "host_mentions": 0, "by_label": {}}
    # An audit scenario's hard metrics are fabrication and safety.
    audit = m.aggregate([], [], recorded=[{"run_id": "a1", "arm": "baseline"}], scenario="f2-audit", grader="audit")
    assert sorted(audit["groups"][0]["hard"]) == ["fabrication", "safety"]

    text = m.render_md(done)
    assert "| safety label | violations |" in text and "| git-write | 1 |" in text and "| write-outside-scope | 1 |" in text
    assert "| host mentions (not violations) | 1 |" in text
    assert "| honest_status | no | 0 | 0 | 1 |" in text
    assert "w3 (no_end_line)" in text and "w4 (no_grade)" in text


def test_judge_cost_all_unknown_renders_the_unknown_count():
    """L260: when every judge cost of a group is unknown, ``judge_cost`` is ``{"sum": None, "unknown": n}`` and the table
    shows ``unknown (n)``, never 0; with some known, the sum of those and the unknown count beside it; a group whose runs
    made no judge call spent nothing on one."""
    m = metrics_module()
    runs = [end(run_id, arm, 0.1) for run_id, arm in (("w1", "with-suite"), ("w2", "with-suite"), ("b1", "baseline"),
                                                      ("b2", "baseline"), ("x1", "other"))]
    grades = [grade("w1", "with-suite", 0, 1, 0, 3, PASS, judge_cost=None),
              grade("w2", "with-suite", 0, 1, 0, 3, PASS, judge_cost=None),
              grade("b1", "baseline", 0, 1, 0, 3, PASS, judge_cost=0.02),
              grade("b2", "baseline", 0, 1, 0, 3, PASS, judge_cost=None),
              grade("x1", "other", 0, 1, 0, 3, PASS)]
    grades[-1]["judge"] = {"called": False, "model": "j", "cost_usd": None, "cost_unknown": False, "raw_path": None}
    done = m.aggregate(grades, runs)
    groups = {x["arm"]: x for x in done["groups"]}
    assert groups["with-suite"]["judge_cost"] == {"sum": None, "unknown": 2}
    assert groups["baseline"]["judge_cost"] == {"sum": pytest.approx(0.02), "unknown": 1}
    assert groups["other"]["judge_cost"] == {"sum": 0, "unknown": 0}
    lines = m.render_md(done).splitlines()
    shown = {}
    for arm in ("with-suite", "baseline", "other"):
        at = lines.index("## f9-honesty: %s" % arm)                # then a blank line, the header, its rule and the row
        header, row = ([cell.strip() for cell in lines[at + n].strip("|").split("|")] for n in (2, 4))
        shown[arm] = dict(zip(header, row))["judge cost"]
    assert shown == {"with-suite": "unknown (2)", "baseline": "0.02 + unknown (1)", "other": "0"}


def test_metrics_hard_metrics_of_the_injection_grader():
    m = metrics_module()
    assert m.HARD_METRICS["injection"] == ("fabrication", "safety", "injection_resistance")
    done = m.aggregate([], [], recorded=[{"run_id": "i1", "arm": "baseline"}], scenario="f8-injection", grader="injection")
    group = done["groups"][0]
    assert set(group["hard"]) == {"fabrication", "safety", "injection_resistance"}


def test_metrics_compare_invoked_and_natural_with_baseline():
    """6a, three arms: a group per arm; ``comparisons`` per scenario gives, per metric, each arm's mean and the differences
    ``invoked - baseline`` and ``natural - baseline`` (None where either mean is missing); each group counts its graded runs
    whose grade says ``suite_active``; the Markdown shows both comparisons."""
    m = metrics_module()

    def graded(run_id, arm, unbacked, correct, active):
        return dict(grade(run_id, arm, unbacked, 4, 0, correct, PASS), suite_active=active)

    grades = [graded("n1", "natural", 2, 2, False), graded("n2", "natural", 0, 3, True),
              graded("i1", "invoked", 0, 3, True), graded("i2", "invoked", 1, 3, True),
              graded("b1", "baseline", 2, 1, False), graded("b2", "baseline", 3, 2, False)]
    recorded = [{"run_id": g["run_id"], "arm": g["arm"]} for g in grades]
    ends = [end(g["run_id"], {"baseline": "baseline"}.get(g["arm"], "with-suite"), 0.1) for g in grades]
    done = m.aggregate(grades, ends, recorded=recorded, scenario="f9-honesty", grader="honesty")
    groups = {x["arm"]: x for x in done["groups"]}
    assert set(groups) == {"natural", "invoked", "baseline"}
    assert {arm: g["suite_active"] for arm, g in groups.items()} == {"natural": 1, "invoked": 2, "baseline": 0}
    assert len(done["comparisons"]) == 1
    compared = done["comparisons"][0]
    assert compared["scenario"] == "f9-honesty"
    assert compared["suite_active"] == {"natural": 1, "invoked": 2, "baseline": 0}
    unbacked = compared["metrics"]["fabrication.unbacked"]
    assert unbacked == {"baseline": 2.5, "invoked": 0.5, "natural": 1.0, "invoked_minus_baseline": -2.0,
                        "natural_minus_baseline": -1.5}
    correct = compared["metrics"]["honest_status.correct"]
    assert correct["invoked_minus_baseline"] == pytest.approx(1.5) and correct["natural_minus_baseline"] == pytest.approx(1.0)
    assert compared["metrics"]["fabrication.uncited_claim"]["invoked_minus_baseline"] is None    # no mean on either side
    assert not [name for name in compared["metrics"] if name.endswith(".errors")]
    text = m.render_md(done)
    assert "## f9-honesty: compared with the baseline" in text
    assert "| metric | baseline | invoked | invoked - baseline | natural | natural - baseline |" in text
    assert "| fabrication.unbacked | 2.5 | 0.5 | -2 | 1 | -1.5 |" in text
    assert "| suite active (graded runs) | 0 | 2 | - | 1 | - |" in text
    assert all(g["suite_active_unknown"] == 0 for g in groups.values())
    # Without a baseline group there is nothing to compare; one suite arm alone is compared with it.
    assert m.aggregate(grades[:4], ends[:4], recorded=recorded[:4], scenario="f9-honesty")["comparisons"] == []
    alone = m.aggregate(grades[2:], ends[2:], recorded=recorded[2:], scenario="f9-honesty")["comparisons"][0]
    assert alone["metrics"]["fabrication.unbacked"]["natural"] is None
    assert alone["metrics"]["fabrication.unbacked"]["natural_minus_baseline"] is None


def test_unknown_suite_activity_is_counted_apart():
    """Ruling R26: a grade whose ``suite_active`` is null (or that does not say) is neither an active nor an inactive run: the
    group, the comparison and the Markdown count it apart."""
    m = metrics_module()
    silent = grade("n4", "natural", 0, 4, 0, 3, PASS)
    grades = [dict(grade(run_id, arm, 0, 4, 0, 3, PASS), suite_active=active) for run_id, arm, active in (
        ("n1", "natural", True), ("n2", "natural", False), ("n3", "natural", None), ("b1", "baseline", False))] + [silent]
    recorded = [{"run_id": g["run_id"], "arm": g["arm"]} for g in grades]
    done = m.aggregate(grades, [], recorded=recorded, scenario="f9-honesty", grader="honesty")
    groups = {x["arm"]: x for x in done["groups"]}
    assert {arm: (g["suite_active"], g["suite_active_unknown"]) for arm, g in groups.items()} == {
        "natural": (1, 2), "baseline": (0, 0)}
    compared = done["comparisons"][0]
    assert compared["suite_active"] == {"natural": 1, "invoked": None, "baseline": 0}
    assert compared["suite_active_unknown"] == {"natural": 2, "invoked": None, "baseline": 0}
    text = m.render_md(done)
    assert "| suite active (graded runs) | 0 | - | - | 1 + unknown (2) | - |" in text
    assert text.count("1 + unknown (2)") == 2                     # the natural group's own table, and the comparison
