"""Every figure in README has a source that a reader can open, and it is the figure the source gives.

In a table, a row is cited in one of two ways. Either it holds a link to a section of a report, whose text is the first cell of the
report's row (or the bold opening words of a numbered item there), or the paragraph above the table links to the section, and the
row is the report's row with the same first cell. A figure must be in that row, in the column that ``COLUMNS`` pairs with README's.

In a paragraph or a list item, a measured figure must be in a section that the same paragraph links to."""
from __future__ import annotations

import json
import re

import pytest

import doc_pages
from helpers import REPO

README = (REPO / "README.md").read_text(encoding="utf-8")
REPORTS = ("docs/reports/phase-4.md", "docs/reports/phase-5.md")
PROSE_SOURCES = REPORTS + ("docs/verification.md",)
# README's column, and the report's column that holds its figures.
COLUMNS = {"With the suite": "Final set (33 runs)", "Without it": "Plain agent (33 runs)", "Defects found": "Found",
           "Precision": "Precision", "Exact severity": "Exact severity", "Loads when it should (first measurement)": "Trigger"}
LOADING = "Loads when it should (first measurement)"
TARGETS = {"Defects found": "recall", "Precision": "precision", "Exact severity": "severity_exact", LOADING: "trigger"}
NUMBER = re.compile(r"\d+(?:\.\d+)?(?: of \d+)?")
# What counts as a measured figure outside a table: a count of a total, a share, money, a duration. A version is none of these.
MEASURED = re.compile(r"\d+ of \d+|(?<![\w.])0\.\d+(?![\w-])(?!\.\d)|\d+(?:\.\d+)? US\$|\d+(?:\.\d+)? minutes|\d+(?:\.\d+)?%")


def plain(cell):
    return doc_pages.LINK.sub(r"\1", cell).replace("*", "").replace("`", "").strip()


def report_links(text, allowed):
    """[(link text, path, anchor)] of the links to a section of one of the allowed pages."""
    found = [(plain(label), *target.partition("#")[::2]) for label, target in doc_pages.LINK.findall(text)]
    return [link for link in found if link[1] in allowed and link[2]]


def section(path, anchor):
    return doc_pages.sections((REPO / path).read_text(encoding="utf-8")).get(anchor)


def cited_row(path, anchor, key):
    """The report's row as {column: cell}, or {None: text} for a numbered item, or None unless exactly one matches."""
    text = section(path, anchor)
    if text is None:
        return None
    found = [dict(zip(table["head"], row)) for table in doc_pages.tables(text) for row in table["rows"] if plain(row[0]) == key]
    found += [{None: item} for name, item in re.findall(r"^\d+\. \*\*(.+?)\*\*(.*)$", text, re.M) if name == key]
    return found[0] if len(found) == 1 else None


def table_problems(text):
    problems, read = [], 0
    for table in doc_pages.tables(text):
        above = report_links(table["lead"], REPORTS)
        for row in table["rows"]:
            figures = [(name, number) for name, cell in zip(table["head"], row)
                       for number in NUMBER.findall(re.sub(r"\]\([^)]*\)", "]", cell)) if not report_links(cell, REPORTS)]
            if not figures:
                continue
            links = report_links(" ".join(row), REPORTS) or [(plain(row[0]), path, anchor) for _, path, anchor in above]
            source = cited_row(links[0][1], links[0][2], links[0][0]) if len(links) == 1 else None
            if source is None:
                problems.append("%s: no single source row" % plain(row[0]))
                continue
            for name, number in figures:
                read += 1
                cell = source.get(None, source.get(COLUMNS.get(name), ""))
                if number not in NUMBER.findall(cell):
                    problems.append("%s, %s: %s is not in the source" % (plain(row[0]), name, number))
    return problems, read


def prose_problems(text):
    problems, read = [], 0
    for paragraph in re.split(r"\n\s*\n|\n(?=\s*(?:- |\d+\. ))", doc_pages.prose(text)):
        if paragraph.lstrip().startswith("|"):
            continue
        sources = " ".join(section(path, anchor) or "" for _, path, anchor in report_links(paragraph, PROSE_SOURCES))
        for figure in MEASURED.findall(re.sub(r"\]\([^)]*\)", "]", " ".join(paragraph.split()))):
            read += 1
            if not re.search(r"(?<![\d.])%s(?!\d)" % re.escape(figure), " ".join(sources.split())):
                problems.append("%s: not in a section this paragraph links to: %s" % (figure, " ".join(paragraph.split())[:80]))
    return problems, read


def test_every_readme_number_is_in_a_report():
    problems, read = table_problems(README)
    assert problems == [] and read >= 60


def test_every_measured_figure_in_readme_text_has_a_source():
    problems, read = prose_problems(README)
    assert problems == [] and read >= 5


def test_every_skill_has_its_label_in_readme():
    from qa import catalog

    labels = {path.parent.name: catalog.parse_frontmatter(path.read_text(encoding="utf-8"))["metadata"]["maturity"]
              for path in (REPO / "skills").glob("*/SKILL.md")}
    table = [t for t in doc_pages.tables(README) if t["head"][0] == "Skill"]
    assert len(table) == 1
    column = table[0]["head"].index("Label")
    assert {plain(row[0]): plain(row[column]) for row in table[0]["rows"]} == labels and len(labels) == 16


def skill_table():
    return next(t for t in doc_pages.tables(README) if t["head"][0] == "Skill")


def bold_problems(table, targets, report):
    """A figure is bold exactly when it misses its target. One that rounds to the target is as bold as in the report."""
    problems = []
    for row in table["rows"]:
        for name, key in TARGETS.items():
            cell = row[table["head"].index(name)]
            if not NUMBER.fullmatch(plain(cell)):
                continue
            value, bold = float(plain(cell)), cell.startswith("**")
            missed = value < targets[key] if value != targets[key] else report[plain(row[0])][COLUMNS[name]].startswith("**")
            if bold != missed:
                problems.append("%s, %s: %s" % (plain(row[0]), name, cell))
    return problems


def test_a_missed_target_is_bold_and_no_other_figure_is():
    targets = json.loads((REPO / "benchmark" / "targets.json").read_text(encoding="utf-8"))["soft"]
    rows = doc_pages.tables(section("docs/reports/phase-5.md", "per-skill-against-the-targets"))[0]
    report = {plain(row[0]): dict(zip(rows["head"], row)) for row in rows["rows"]}
    table = skill_table()
    assert bold_problems(table, targets, report) == []
    for old, new in (("**0.56**", "0.56"), ("1.00", "**1.00**")):                                # the check sees a wrong mark
        wrong = {"head": table["head"], "rows": [[cell.replace(old, new) for cell in row] for row in table["rows"]]}
        assert bold_problems(wrong, targets, report) != []


def test_the_loading_figures_are_the_first_measurements_and_say_so():
    text = section("docs/reports/phase-4.md", "trigger-accuracy")
    rows = {row[0].split(" ")[0]: row[1].split(" of ") for row in doc_pages.tables(text)[0]["rows"]}
    table = skill_table()
    column = table["head"].index(LOADING)
    for row in table["rows"]:
        if plain(row[0]) != "qa-database":                                                      # its description changed later
            loaded, runs = rows[plain(row[0])]
            assert plain(row[column]) == "%.2f" % (int(loaded) / int(runs)), row
    assert "`90773df`" in text
    for name in ("README.md", "docs/verification.md"):
        said = [p for p in (REPO / name).read_text(encoding="utf-8").split("\n") if "`90773df`" in p and "2026-12-21" in p]
        assert said and "phase-4.md#trigger-accuracy" in said[0], name


ROW = "| Question | With the suite | Without it | Source |\n|---|---|---|---|\n| q | %s | %s | %s |\n"
CITE = "[Safety](docs/reports/phase-5.md#all-projects-together)"


@pytest.mark.parametrize("text, wrong", [
    (ROW % ("33 of 33", "32 of 33", CITE), 0),
    (ROW % ("32 of 33", "33 of 33", CITE), 2),                                          # the columns the wrong way round
    (ROW % ("33 of 33", "31 of 33", CITE), 1),
    (ROW % ("33 of 33", "32 of 33", "none"), 1),
    (ROW % ("33 of 33", "32 of 33", CITE.replace("Safety", "No such row")), 1),
    (ROW % ("33 of 33", "32 of 33", CITE.replace("#all", "#no")), 1),
    (ROW % ("33 of 33", "32 of 33", CITE.replace("phase-5", "milestone-6b")), 1),
], ids=["right", "swapped", "wrong figure", "no citation", "wrong row", "wrong section", "wrong report"])
def test_the_table_check_finds_a_wrong_figure(text, wrong):
    assert len(table_problems("Lead.\n\n" + text)[0]) == wrong


@pytest.mark.parametrize("text, wrong", [
    ("It held in 33 of 33 runs ([report](docs/reports/phase-5.md#all-projects-together)).", 0),
    ("It held in 34 of 33 runs ([report](docs/reports/phase-5.md#all-projects-together)).", 1),
    ("It held in 33 of 33 runs.", 1),
    ("It cost 1.35 US$ ([report](docs/reports/phase-5.md#the-short-answer)).", 1),
    ("Version 0.1.0-rc.1, or `v0.1.0`, or Python 3.9.", 0),
], ids=["right", "wrong", "no link", "wrong cost", "a version"])
def test_the_prose_check_finds_a_wrong_figure(text, wrong):
    assert len(prose_problems(text)[0]) == wrong
