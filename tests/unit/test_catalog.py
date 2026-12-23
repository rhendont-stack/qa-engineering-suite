from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from helpers import REPO
from qa import catalog
from qa.errors import QaError

SUITE = "qa-engineering-suite"


def _skill(root, name, *, suite=SUITE, role="evaluator", consumes="codebase-map, test-plan", produces="execution", extra=""):
    folder = root / name
    folder.mkdir(parents=True)
    metadata = "metadata:\n" + ("  suite: %s\n" % suite if suite else "") + "  role: %s\n  consumes: \"%s\"\n  produces: %s\n" % (role, consumes, produces)
    (folder / "SKILL.md").write_text("---\nname: %s\ndescription: Does a thing. Use when asked.\n%s%s---\n\n# Body\n" % (name, metadata, extra))
    return folder


def test_catalog_reads_only_suite_skills(tmp_path):  # metadata.suite must equal qa-engineering-suite
    _skill(tmp_path, "qa-security")
    _skill(tmp_path, "someone-elses", suite="another-suite")
    _skill(tmp_path, "no-suite", suite="")
    (tmp_path / "plain-folder").mkdir()
    (tmp_path / "stray.md").write_text("---\nname: stray\nmetadata:\n  suite: %s\n---\n" % SUITE)
    assert [s["name"] for s in catalog.list_skills(tmp_path)] == ["qa-security"]


def test_an_entry_names_the_role_and_the_artifact_types(tmp_path):
    _skill(tmp_path, "qa-security", role="specialist", consumes="codebase-map, test-plan", produces="finding")
    assert catalog.list_skills(tmp_path) == [{"name": "qa-security", "dir": "qa-security", "role": "specialist",
                                              "consumes": ["codebase-map", "test-plan"], "produces": ["finding"]}]


def test_entries_are_sorted_by_name(tmp_path):
    for name in ("qa-zeta", "qa-alpha", "qa-mid"):
        _skill(tmp_path, name)
    assert [s["name"] for s in catalog.list_skills(tmp_path)] == ["qa-alpha", "qa-mid", "qa-zeta"]


def test_catalog_does_not_execute_or_follow_links(tmp_path):
    skills = tmp_path / "skills"
    skills.mkdir()
    real = _skill(tmp_path / "elsewhere", "qa-linked")
    (skills / "qa-linked").symlink_to(real, target_is_directory=True)  # a linked skill directory
    linked_file = skills / "qa-file"
    linked_file.mkdir()
    (linked_file / "SKILL.md").symlink_to(real / "SKILL.md")  # a linked SKILL.md
    canary = tmp_path / "ran"
    _skill(skills, "qa-bait", extra="x: $(touch %s)\n" % canary)
    (skills / "qa-bait" / "run.py").write_text("open(%r, 'w').write('ran')\n" % str(canary))
    assert [s["name"] for s in catalog.list_skills(skills)] == ["qa-bait"] and not canary.exists()


def test_a_fifo_or_a_huge_skill_file_does_not_hang_or_list(tmp_path):
    os.mkfifo(str(tmp_path / "fifo"))
    (tmp_path / "huge").mkdir()
    (tmp_path / "huge" / "SKILL.md").write_text("---\nname: huge\nmetadata:\n  suite: %s\n---\n%s" % (SUITE, "x" * (1 << 20)))
    (tmp_path / "qa-fifo").mkdir()
    os.mkfifo(str(tmp_path / "qa-fifo" / "SKILL.md"))
    _skill(tmp_path, "qa-ok")
    assert [s["name"] for s in catalog.list_skills(tmp_path)] == ["qa-ok"]


@pytest.mark.parametrize("text", [
    "---\nname: qa-x\nmetadata:\n  suite: qa-engineering-suite\n",  # no closing fence
    "\n---\nname: qa-x\nmetadata:\n  suite: qa-engineering-suite\n---\n",  # the fence is not on line one
    "name: qa-x\nmetadata:\n  suite: qa-engineering-suite\n",  # no fence at all
], ids=["unclosed", "late-fence", "no-fence"])
def test_frontmatter_must_open_the_file_and_close(tmp_path, text):
    folder = tmp_path / "qa-x"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(text)
    assert catalog.list_skills(tmp_path) == []


def test_a_bad_name_is_not_listed(tmp_path):
    _skill(tmp_path, "QA Bad Name")
    assert catalog.list_skills(tmp_path) == []


def test_crlf_comments_and_quotes_are_read(tmp_path):
    folder = tmp_path / "qa-x"
    folder.mkdir(parents=True)
    text = "---\r\n# a comment\r\nname: 'qa-x'\r\nmetadata:\r\n  suite: \"%s\"\r\n  role: orchestrator\r\n---\r\n" % SUITE
    (folder / "SKILL.md").write_bytes(text.encode())
    assert catalog.list_skills(tmp_path) == [{"name": "qa-x", "dir": "qa-x", "role": "orchestrator", "consumes": [], "produces": []}]


def test_a_double_quoted_value_decodes_an_escaped_quote_and_an_escaped_backslash():
    text = '---\nname: qa-x\ndescription: "Load it first: \\"is it fast enough\\", or C:\\\\work."\n---\n'
    assert catalog.parse_frontmatter(text)["description"] == 'Load it first: "is it fast enough", or C:\\work.'
    assert catalog._unquote('"a\\\\\\"b"') == 'a\\"b' and catalog._unquote('""') == ""


# Input class: a double-quoted value that YAML would read otherwise or refuse. The reader does not guess at it: the field is
# left out, as every line it does not understand is.
@pytest.mark.parametrize("raw", [
    '"a\\nb"', '"a\\tb"', '"a\\x41"', '"a\\u0041"', '"a\\/b"', '"a\\ b"',   # an escape other than \" and \\
    '"a"b"', '"say "hi""',                                                   # a bare quote inside
    '"ends with a backslash\\"', '"no closing quote', '"a" # comment',        # no closing quote of its own
], ids=["newline", "tab", "hex", "unicode", "slash", "space", "bare-quote", "bare-quotes", "escaped-close", "unclosed",
        "trailing-comment"])
def test_a_double_quoted_value_with_any_other_form_is_left_out(raw):
    assert catalog._unquote(raw) is None
    fields = catalog.parse_frontmatter("---\nname: qa-x\ndescription: %s\nmetadata:\n  role: %s\n---\n" % (raw, raw))
    assert fields == {"name": "qa-x", "metadata": {}}


def test_plain_and_single_quoted_values_are_read_as_before():
    assert catalog._unquote("plain text, with a backslash \\n kept") == "plain text, with a backslash \\n kept"
    assert catalog._unquote("'single'") == "single" and catalog._unquote('  "spaced"  ') == "spaced"


def test_a_missing_directory_is_refused(tmp_path):
    with pytest.raises(QaError) as caught:
        catalog.list_skills(tmp_path / "nope")
    assert caught.value.code == "skills_dir_not_found"


def test_the_default_directory_in_the_source_tree_is_skills_at_the_repo_root():
    found = catalog.default_skills_dir()
    assert found is None or found.name == "skills"


def test_the_default_directory_of_a_vendored_copy_is_the_sibling_of_the_skill(tmp_path):
    kernel_file = tmp_path / "skills" / "qa-orchestrator" / "scripts" / "_kernel" / "qa" / "catalog.py"
    kernel_file.parent.mkdir(parents=True)
    assert catalog.default_skills_dir(str(kernel_file)) == (tmp_path / "skills").resolve()


def test_an_unrecognised_layout_has_no_default(tmp_path):
    odd = tmp_path / "somewhere" / "qa" / "catalog.py"
    odd.parent.mkdir(parents=True)
    assert catalog.default_skills_dir(str(odd)) is None


def test_the_cli_lists_the_catalog(ws, qa_cli, tmp_path):
    _skill(tmp_path / "skills", "qa-security")
    code, out = qa_cli("catalog", "list", "--skills-dir", str(tmp_path / "skills"))
    assert code == 0 and [s["name"] for s in out["skills"]] == ["qa-security"] and "limitations" not in out
    code, out = qa_cli("catalog", "list", "--skills-dir", str(tmp_path / "nope"))
    assert (code, out["error"]["code"]) == (2, "skills_dir_not_found")


def _check_catalog(root):
    done = subprocess.run([sys.executable, "-I", str(REPO / "tools" / "check_catalog.py"), str(root)], capture_output=True, text=True,
                          timeout=120)
    return done.returncode, done.stdout + done.stderr


def test_check_catalog_requires_a_named_step_per_key(tmp_path):
    """FND-033 (A2-7, A7-8): a key names the step of its owner's Procedure that carries it, so a responsibility cannot rest on a
    mention elsewhere in the text or on a reference alone."""
    folder = _skill(tmp_path / "skills", "qa-demo")
    text = (folder / "SKILL.md").read_text()
    body = ("\n## Mission\n\n1. Measure. Not a step.\n\n## Procedure\n\n1. Prepare. Read the plan.\n2. Measure the load, twice.\n"
            "3. Report (`references/r.md`). Say it.\n4. Close: check.\n5. Close: again.\n   6. Nested. Not a step.\n\n## Outputs\n\n7. Send.\n")
    (folder / "SKILL.md").write_text(text + body)

    def outcome(**entry):
        (tmp_path / "catalog.json").write_text(json.dumps({"version": 1, "skills": ["qa-demo"],
                                                           "responsibilities": [dict({"key": "k", "owner": "qa-demo"}, **entry)]}))
        return _check_catalog(tmp_path)

    for step in ("Prepare", "Measure the load", "Report"):
        assert outcome(step=step) == (0, "1 skill(s) and 1 responsibility key(s) checked, 0 problem(s)\n"), step
    for step in ("Measure", "Measure the", "Nested", "Send", "prepare", "Prepare. Read"):   # elsewhere, cut short, or not a title
        code, out = outcome(step=step)
        assert code == 1 and "catalog.json: step_not_found: k names the step %r" % step in out, (step, out)
    code, out = outcome(step="Close")
    assert code == 1 and "catalog.json: step_not_unique: k names the step 'Close'" in out, out
    for entry in ({}, {"step": ""}, {"step": 1}):
        code, out = outcome(**entry)
        assert code == 1 and "catalog.json: no_step: k names no step" in out, out
    code, out = _check_catalog(REPO)
    assert code == 0, out


def test_the_keys_the_audit_found_carried_by_a_pointer_have_a_step_with_the_rule():
    """FND-033: the two keys whose skill had only a mention, or a reference, now have a step that says what is done."""
    steps = {e["key"]: (e["owner"], e["step"]) for e in json.loads((REPO / "catalog.json").read_text(encoding="utf-8"))["responsibilities"]}
    rules = {"adversarial-authorization-testing": ("`references/owasp-cwe-mapping.md`, \"Adversarial authorization testing\"",
                                                   "name the check that ties it to the caller", "the answer's `Not checked:` line says so"),
             "analyse-query-plans": ("`EXPLAIN (FORMAT JSON)`", "on realistic row counts", "the answer says that no plan was read")}
    for key, phrases in rules.items():
        owner, step = steps[key]
        text = (REPO / "skills" / owner / "SKILL.md").read_text(encoding="utf-8")
        [line] = [x for x in text.split("\n## Procedure\n", 1)[1].split("\n## ", 1)[0].split("\n") if x.partition(". ")[2].startswith(step)]
        assert [p for p in phrases if p not in line] == [], key


def test_the_gate_evaluation_has_one_owner_in_the_suite_catalog():
    """FND-029 (A2-1, R21): the key that check_catalog holds to exactly one owner, so a second one cannot be added unseen."""
    entries = json.loads((REPO / "catalog.json").read_text(encoding="utf-8"))["responsibilities"]
    assert [e["owner"] for e in entries if e["key"] == "gate-evaluation"] == ["qa-reporting"]
