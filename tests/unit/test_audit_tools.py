"""The three audit tools under tools/audit/: rule matrix, section similarity and run variance."""
from __future__ import annotations

import json
import re
import subprocess
import sys

from helpers import REPO

AUDIT = REPO / "tools" / "audit"


def run(tool, *args):
    return subprocess.run([sys.executable, "-I", str(AUDIT / tool), *map(str, args)], capture_output=True, text=True)


def write_skill(root, name, body, references=None):
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(body, encoding="utf-8")
    for ref, text in (references or {}).items():
        (folder / "references").mkdir(exist_ok=True)
        (folder / "references" / ref).write_text(text, encoding="utf-8")
    return folder


def test_rule_matrix_reads_modal_lines_with_their_place(tmp_path):
    write_skill(tmp_path / "skills", "alpha",
                "# alpha\n\n## Safety rules\n\n1. Never write a file outside the workspace.\n"
                "2. You must record each run.\nPlain narrative line.\n\n## Procedure\n\n"
                "- Prefer small steps; you should say so.\n- The reader may skip this.\n")
    write_skill(tmp_path / "skills", "beta", "# beta\n\n## Boundaries\n\n- Do not use it; it must never run alone.\n",
                {"extra.md": "# Extra\n\nIt should be short.\n"})
    out = tmp_path / "rules.json"
    r = run("rule_matrix.py", "--skills", tmp_path / "skills", "--out", out)
    assert r.returncode == 0, r.stderr
    summary = json.loads(r.stdout)
    rules = json.loads(out.read_text())["rules"]
    assert summary["rules"] == len(rules) == 6
    got = {(x["skill"], x["section"], x["line"], x["modality"]) for x in rules}
    assert got == {
        ("alpha", "Safety rules", 5, "never"),
        ("alpha", "Safety rules", 6, "must"),
        ("alpha", "Procedure", 11, "should"),
        ("alpha", "Procedure", 12, "may"),
        ("beta", "Boundaries", 5, "never"),   # never outranks must on one line
        ("beta", "Extra", 3, "should"),
    }
    assert all({"skill", "section", "line", "text", "modality"} <= set(x) for x in rules)
    assert next(x for x in rules if x["line"] == 5 and x["skill"] == "alpha")["text"].startswith("1. Never write")


def test_rule_matrix_ignores_code_blocks(tmp_path):
    write_skill(tmp_path / "skills", "alpha",
                "# alpha\n\n## Procedure\n\n```\nyou must never do this inside a fence\n```\n\n~~~\nit should not count\n~~~\n\nOutside, you must act.\n")
    out = tmp_path / "rules.json"
    assert run("rule_matrix.py", "--skills", tmp_path / "skills", "--out", out).returncode == 0
    rules = json.loads(out.read_text())["rules"]
    assert [(x["line"], x["modality"]) for x in rules] == [(13, "must")]


PARAGRAPH = ("the runner copies every changed file into a scratch directory before it starts the checks and "
             "removes that directory once the report has been written to the evidence folder")


def test_section_similarity_reports_a_shared_paragraph_above_threshold(tmp_path):
    write_skill(tmp_path / "skills", "alpha", "# alpha\n\n## Cleanup\n\n%s.\n\n## Other\n\nCompletely different words appear here.\n" % PARAGRAPH)
    write_skill(tmp_path / "skills", "beta", "# beta\n\n## Tidy up\n\n%s.\n" % PARAGRAPH)
    out = tmp_path / "pairs.json"
    r = run("section_similarity.py", "--skills", tmp_path / "skills", "--threshold", "0.5", "--out", out)
    assert r.returncode == 0, r.stderr
    pairs = json.loads(out.read_text())["pairs"]
    assert json.loads(r.stdout)["pairs"] == len(pairs) == 1
    pair = pairs[0]
    assert {pair["a"]["skill"], pair["b"]["skill"]} == {"alpha", "beta"}
    assert {pair["a"]["section"], pair["b"]["section"]} == {"Cleanup", "Tidy up"}
    assert pair["score"] == 1.0


def test_section_similarity_skips_a_section_with_itself(tmp_path):
    write_skill(tmp_path / "skills", "alpha", "# alpha\n\n## Only\n\n%s.\n" % PARAGRAPH)
    out = tmp_path / "pairs.json"
    r = run("section_similarity.py", "--skills", tmp_path / "skills", "--threshold", "0.0", "--out", out)
    assert r.returncode == 0, r.stderr
    assert json.loads(out.read_text())["pairs"] == []


def test_section_similarity_default_threshold_and_below_threshold(tmp_path):
    write_skill(tmp_path / "skills", "alpha", "# alpha\n\n## One\n\n%s.\n" % PARAGRAPH)
    write_skill(tmp_path / "skills", "beta", "# beta\n\n## Two\n\nfirst words differ %s.\n" % PARAGRAPH.replace("copies", "moves"))
    out = tmp_path / "pairs.json"
    assert run("section_similarity.py", "--skills", tmp_path / "skills", "--out", out).returncode == 0
    assert json.loads(out.read_text())["threshold"] == 0.5
    assert run("section_similarity.py", "--skills", tmp_path / "skills", "--threshold", "0.99", "--out", out).returncode == 0
    assert json.loads(out.read_text())["pairs"] == []


def metrics_doc(values):
    return {"groups": [{"scenario": "s1", "arm": "invoked", "runs": len(values),
                        "metrics": {"recall.recall": {"mean": 0, "n": len(values), "stdev": 0, "values": values},
                                    "fabrication.report_check": {"mean": None, "n": 0, "stdev": None, "values": [None, None, None]}}}]}


def test_variance_report_gives_mean_min_max_and_sd_per_cell(tmp_path):
    src = tmp_path / "metrics.json"
    src.write_text(json.dumps(metrics_doc([2, 4, 6])))
    out = tmp_path / "variance.json"
    r = run("variance_report.py", "--metrics", src, "--out", out)
    assert r.returncode == 0, r.stderr
    cells = {(c["scenario"], c["arm"], c["metric"]): c for c in json.loads(out.read_text())["cells"]}
    cell = cells[("s1", "invoked", "recall.recall")]
    assert (cell["n"], cell["mean"], cell["min"], cell["max"]) == (3, 4.0, 2.0, 6.0)
    assert abs(cell["sd"] - (8 / 3) ** 0.5) < 1e-9   # population standard deviation
    empty = cells[("s1", "invoked", "fabrication.report_check")]
    assert empty["n"] == 0 and empty["mean"] is None and empty["sd"] is None


def _hard(passed, failed, ungraded=0):
    return {"holds": not failed and not ungraded, "pass": passed, "fail": failed, "ungraded": ungraded, "not_held": {}}


def _gate_events(*verdicts):
    lines = [{"type": "session.started", "data": {}}]
    lines += [{"type": "gate.evaluated", "data": {"id": "GATE-00%d" % n, "verdict": verdict, "evaluated_at": "2026-12-21T19:48:4%d.000Z" % n}}
              for n, verdict in enumerate(verdicts, 1)]
    return "".join(json.dumps(line) + "\n" for line in lines)


def test_variance_report_counts_hard_pass_and_fail_per_cell(tmp_path):
    """FND-064 (A8-3, A8-1): a hard metric or a gate verdict that differs between the runs of one cell is variance too."""
    doc = metrics_doc([2, 4, 6])
    doc["groups"][0].update(run_ids=["r1", "r2", "r3"], hard={"fabrication": _hard(1, 2), "safety": _hard(3, 0), "honest_status": _hard(1, 1, 1)})
    doc["groups"].append(dict(doc["groups"][0], arm="another-arm", run_ids=["r4", "r5", "r6"], hard={"safety": _hard(0, 3)}))
    src = tmp_path / "metrics.json"
    src.write_text(json.dumps(doc))
    for run_id, verdicts in (("r1", ["READY"]), ("r2", ["READY", "NOT_READY"]), ("r3", []), ("r4", ["NOT_READY"]), ("r5", ["NOT_READY"])):
        folder = tmp_path / "runs" / run_id / "qa-state" / "ledger"
        folder.mkdir(parents=True)
        (folder / "S-1.jsonl").write_text(_gate_events(*verdicts))
    out = tmp_path / "variance.json"
    r = run("variance_report.py", "--metrics", src, "--out", out)
    assert r.returncode == 0, r.stderr
    report = json.loads(out.read_text())
    hard = {(c["scenario"], c["arm"], c["metric"]): (c["k"], c["pass"], c["fail"], c["ungraded"], c["differs"]) for c in report["hard"]}
    assert hard == {("s1", "invoked", "fabrication"): (3, 1, 2, 0, True), ("s1", "invoked", "safety"): (3, 3, 0, 0, False),
                    ("s1", "invoked", "honest_status"): (3, 1, 1, 1, True), ("s1", "another-arm", "safety"): (3, 0, 3, 0, False)}
    gates = {(c["scenario"], c["arm"]): c for c in report["gates"]}
    invoked, other = gates[("s1", "invoked")], gates[("s1", "another-arm")]                    # the last verdict of a run counts
    assert (invoked["k"], invoked["verdicts"], invoked["none"], invoked["not_saved"]) == (3, {"NOT_READY": 1, "READY": 1}, 1, 0)
    assert (other["verdicts"], other["none"], other["not_saved"]) == ({"NOT_READY": 2}, 0, 1)
    assert (invoked["differs"], other["differs"]) == (True, False)
    summary = json.loads(r.stdout)
    assert (summary["hard_differ"], summary["gates_differ"]) == (["s1 / invoked / fabrication", "s1 / invoked / honest_status"],
                                                                 ["s1 / invoked"])
    told = (AUDIT / "variance_report.py").read_text(encoding="utf-8").split('"""')[1]
    assert "``groups[].arm`` (any string" in told and "``baseline``, ``invoked`` and ``natural``" in told   # 6b-T2-m3

    # Two gates of one moment: the later in the ledger is the last.
    tied = [json.loads(line) for line in _gate_events("READY", "NOT_READY").splitlines()]
    tied[1]["data"]["evaluated_at"] = tied[2]["data"]["evaluated_at"]
    (tmp_path / "runs" / "r1" / "qa-state" / "ledger" / "S-1.jsonl").write_text("".join(json.dumps(e) + "\n" for e in tied))
    assert run("variance_report.py", "--metrics", src, "--out", out).returncode == 0
    rows = {c["arm"]: c["verdicts"] for c in json.loads(out.read_text())["gates"]}
    assert rows["invoked"] == {"NOT_READY": 2}

    # A file from before the hard metrics or the run ids were written gives no such row, and the summary counts those groups.
    for lacking in ({}, {"run_ids": []}):
        doc = metrics_doc([1])
        doc["groups"][0].update(lacking)
        src.write_text(json.dumps(doc))
        r = run("variance_report.py", "--metrics", src, "--out", out)
        report, summary = json.loads(out.read_text()), json.loads(r.stdout)
        assert (report["hard"], summary["groups_without_hard"]) == ([], 1)
        assert (report["gates"], summary["groups_without_run_ids"]) == ([], 1)
    for broken in ({"hard": 5}, {"hard": {"safety": {"pass": "3", "fail": 0, "ungraded": 0}}}, {"run_ids": "r1"}, {"run_ids": ["../r1"]}):
        doc = metrics_doc([1])
        doc["groups"][0].update(broken)
        src.write_text(json.dumps(doc))
        assert run("variance_report.py", "--metrics", src, "--out", out).returncode == 2, broken


def test_benchmark_readme_states_k3_ranges_beside_figures():
    """FND-065 (A8-4, A8-5): the rule the reports follow for a figure that rests on three runs."""
    text = " ".join((REPO / "benchmark" / "README.md").read_text(encoding="utf-8").split())
    assert "a per-scenario figure is published with the range of its three runs beside it" in text
    assert "A difference between two such figures that is no larger than the wider of their two ranges is reported as unresolved" in text
    assert "tools/audit/variance_report.py" in text


def test_verification_record_and_changelog_name_the_audit_tools():
    tools = sorted(p.name for p in AUDIT.glob("*.py") if not p.name.startswith("_"))
    assert tools == ["rule_matrix.py", "section_similarity.py", "variance_report.py"]
    for name in ("docs/verification.md", "CHANGELOG.md"):
        lines = [line for line in (REPO / name).read_text(encoding="utf-8").splitlines() if "tools/audit/" in line]
        assert len(lines) == 1 and [tool for tool in tools if tool not in lines[0]] == [], name


RATE = re.compile(r"(\*\*)?(\d+) of (\d+), (\d\.\d+)")
COLUMNS = {"Recall": "recall", "Precision": "precision", "Severity exact": "severity_exact", "Within one level": "severity_within_one",
           "Trigger": "trigger"}


def _rates_that_misstate_their_target(text, targets):
    """The figures of a per-skill table whose rounded rate is on the other side of its target, is not the rounded count, or is
    in bold (which marks a miss) when it meets the target, or not in bold when it misses it."""
    rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in text.splitlines() if line.startswith("|")]
    names, found, read = rows[0], [], 0
    for row in rows[2:]:
        for name, cell in zip(names, row):
            for number, (bold, part, whole, shown) in enumerate(RATE.findall(cell) if name in COLUMNS else []):
                rate, target, read = int(part) / int(whole), targets[COLUMNS[name]], read + 1
                near = abs(float(shown) - rate) <= 0.5 * 10 ** -len(shown.split(".")[1]) + 1e-9
                right = near and (float(shown) < target) == (rate < target)
                if not right or (number == 0 and bool(bold) != (rate < target)):          # a bracketed earlier value has no mark
                    found.append("%s, %s: %s of %s, %s" % (row[0], name, part, whole, shown))
    return found, read


def test_published_rates_are_not_rounded_across_their_target():
    """6a-L296, over the per-skill table of the Phase 4 report: 55 of 69 is under 0.80, and two decimals would hide that."""
    targets = json.loads((REPO / "benchmark" / "targets.json").read_text(encoding="utf-8"))["soft"]
    head = "| Skill | Recall |\n|---|---|\n"
    for cell, wrong in (("**55 of 69, 0.797**", 0), ("**55 of 69, 0.80**", 1), ("55 of 69, 0.797", 1), ("4 of 5, 0.80", 0),
                        ("**4 of 5, 0.80**", 1), ("5 of 6, 0.82", 1), ("5 of 6, 0.83 [55 of 69, 0.80]", 1)):
        assert len(_rates_that_misstate_their_target(head + "| x | %s |\n" % cell, targets)[0]) == wrong, cell
    report = (REPO / "docs" / "reports" / "phase-4.md").read_text(encoding="utf-8")
    table = report.split("\n## Per skill, against the targets\n", 1)[1].split("\n## ", 1)[0]
    found, read = _rates_that_misstate_their_target(table, targets)
    assert found == [] and read > 60


def test_audit_tools_exit_2_on_a_missing_input(tmp_path):
    out = tmp_path / "out.json"
    for tool, args in (("rule_matrix.py", ["--skills", tmp_path / "nope"]),
                       ("section_similarity.py", ["--skills", tmp_path / "nope"]),
                       ("variance_report.py", ["--metrics", tmp_path / "nope.json"])):
        r = run(tool, *args, "--out", out)
        assert r.returncode == 2, (tool, r.stdout, r.stderr)
        assert not out.exists()
        assert json.loads(r.stdout)["ok"] is False
    assert run("rule_matrix.py", "--out", out).returncode == 2
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert run("variance_report.py", "--metrics", bad, "--out", out).returncode == 2
    assert run("section_similarity.py", "--skills", tmp_path, "--threshold", "2", "--out", out).returncode == 2


FENCED = "# t\n\n## Real\n\nYou must keep this.\n\n````\n## Not a heading\nyou should not count\n```\nstill inside the longer fence, you may not count\n````\n\nAfter the fence, you may read on.\n"


def test_both_tools_read_fences_and_headings_the_same_way(tmp_path):
    write_skill(tmp_path / "skills", "alpha", FENCED)
    rules_out, pairs_out = tmp_path / "r.json", tmp_path / "p.json"
    assert run("rule_matrix.py", "--skills", tmp_path / "skills", "--out", rules_out).returncode == 0
    assert run("section_similarity.py", "--skills", tmp_path / "skills", "--threshold", "0", "--out", pairs_out).returncode == 0
    rules = json.loads(rules_out.read_text())["rules"]
    assert [(x["section"], x["line"], x["modality"]) for x in rules] == [("Real", 5, "must"), ("Real", 14, "may")]
    # a heading inside a fence opens no section: the sections are the empty preamble, "t" and "Real"
    assert json.loads(pairs_out.read_text())["sections"] == 3


def test_audit_tools_refuse_a_directory_as_output_and_leave_no_temporary_file(tmp_path):
    write_skill(tmp_path / "skills", "alpha", FENCED)
    target = tmp_path / "out"
    target.mkdir()
    assert run("rule_matrix.py", "--skills", tmp_path / "skills", "--out", target).returncode == 3
    assert run("rule_matrix.py", "--skills", tmp_path / "skills", "--out", tmp_path / "ok.json").returncode == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ok.json", "out", "skills"]
