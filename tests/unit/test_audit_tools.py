"""The three audit tools under tools/audit/: rule matrix, section similarity and run variance."""
from __future__ import annotations

import json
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
