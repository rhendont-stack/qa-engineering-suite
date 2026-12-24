"""L0 tests for tools/vendor_kernel.py, tools/validate_skills.py and tools/check_catalog.py (each run as ``python -I``)."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys

import pytest

from helpers import REPO

TOOLS = REPO / "tools"
SECTIONS = ["Mission", "Boundaries", "Inputs", "Tools", "Safety rules", "Procedure", "Outputs", "Acceptance criteria",
            "When things go wrong", "Red flags", "References", "Example"]
FRONTMATTER = ("---\nname: qa-demo\ndescription: Demonstrates the layout. Use when a test needs a valid skill.\n"
               "license: Apache-2.0\ncompatibility: Requires python3 3.9+.\nmetadata:\n  suite: qa-engineering-suite\n"
               "  suite-version: \"0.1.0\"\n  maturity: \"experimental\"\n"
               "  role: verifier\n  consumes: \"codebase-map, test-plan\"\n  produces: \"execution\"\n---\n")


def tool(name, *args, cwd=None):
    r = subprocess.run([sys.executable, "-I", str(TOOLS / name), *map(str, args)], capture_output=True, text=True, cwd=cwd, timeout=120)
    return r.returncode, r.stdout + r.stderr


def skill_text(sections=SECTIONS, front=FRONTMATTER):
    return front + "\n# QA demo\n\n" + "".join("## %s\n\nSee [the notes](references/notes.md).\n\n" % s for s in sections)


@pytest.fixture
def tmp_repo(tmp_path):
    """A repository root holding a copy of ``shared/`` and one skill."""
    shutil.copytree(REPO / "shared", tmp_path / "shared", ignore=shutil.ignore_patterns("__pycache__"))
    skill = tmp_path / "skills" / "qa-demo"
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text(skill_text())
    (skill / "references" / "notes.md").write_text("Notes.\n")
    return tmp_path


@pytest.fixture
def tmp_skill(tmp_repo):
    return tmp_repo / "skills" / "qa-demo"


# --------------------------------------------------------------------------- vendoring

def test_vendor_check_reports_one_changed_byte(tmp_repo):
    assert tool("vendor_kernel.py", "--check", "--root", tmp_repo)[0] == 1  # nothing vendored yet
    code, out = tool("vendor_kernel.py", "--root", tmp_repo)
    assert code == 0, out
    assert tool("vendor_kernel.py", "--check", "--root", tmp_repo)[0] == 0
    changed = tmp_repo / "skills" / "qa-demo" / "scripts" / "_kernel" / "qa" / "ids.py"
    data = bytearray(changed.read_bytes()); data[10] ^= 1; changed.write_bytes(bytes(data))
    code, out = tool("vendor_kernel.py", "--check", "--root", tmp_repo)
    assert code == 1 and out.count("differs:") == 1 and "_kernel/qa/ids.py" in out and "1 difference" in out


def test_vendor_never_copies_bytecode_and_check_flags_an_extra_file(tmp_repo):
    (tmp_repo / "shared" / "kernel" / "qa" / "__pycache__").mkdir()
    (tmp_repo / "shared" / "kernel" / "qa" / "__pycache__" / "x.pyc").write_bytes(b"x")
    assert tool("vendor_kernel.py", "--root", tmp_repo)[0] == 0
    kernel = tmp_repo / "skills" / "qa-demo" / "scripts" / "_kernel"
    assert not list(kernel.rglob("__pycache__")) and (kernel / "MANIFEST.sha256").is_file()
    (kernel / "qa" / "stray.py").write_text("x = 1\n")
    code, out = tool("vendor_kernel.py", "--check", "--root", tmp_repo)
    assert code == 1 and "extra: _kernel/qa/stray.py" in out
    assert tool("vendor_kernel.py", "--root", tmp_repo)[0] == 0 and tool("vendor_kernel.py", "--check", "--root", tmp_repo)[0] == 0


def test_vendor_kernel_covers_the_guard_plugin(tmp_repo):
    scripts = tmp_repo / "plugins" / "qa-command-guard" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "guard_hook.py").write_text("x = 1\n")
    assert tool("vendor_kernel.py", "--check", "--root", tmp_repo)[0] == 1   # nothing vendored there yet
    code, out = tool("vendor_kernel.py", "--root", tmp_repo)
    assert code == 0 and "vendored plugins/qa-command-guard" in out, out
    assert (scripts / "_kernel" / "MANIFEST.sha256").is_file() and (scripts / "_kernel" / "qa" / "guard.py").is_file()
    assert not (scripts / "qa.py").exists() and (scripts / "guard_hook.py").read_text() == "x = 1\n"   # no launcher; the hook is its own file
    assert tool("vendor_kernel.py", "--check", "--root", tmp_repo)[0] == 0
    changed = scripts / "_kernel" / "qa" / "ids.py"
    data = bytearray(changed.read_bytes()); data[10] ^= 1; changed.write_bytes(bytes(data))
    code, out = tool("vendor_kernel.py", "--check", "--root", tmp_repo)
    assert code == 1 and "plugins/qa-command-guard/scripts: differs: _kernel/qa/ids.py" in out and "1 difference" in out
    assert tool("vendor_kernel.py", "--root", tmp_repo)[0] == 0
    assert (scripts / "guard_hook.py").read_text() == "x = 1\n"


@pytest.mark.parametrize("name", ["vendor_kernel.py", "validate_skills.py", "check_catalog.py"])
def test_tools_pass_on_a_repository_with_no_skills(tmp_path, name):
    shutil.copytree(REPO / "shared", tmp_path / "shared", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "catalog.json").write_text('{"version": 1, "skills": [], "responsibilities": []}\n')
    args = ["--check", "--root", tmp_path] if name == "vendor_kernel.py" else [tmp_path]
    code, out = tool(name, *args)
    assert code == 0 and "0 skill" in out, out


def test_vendored_launcher_runs_doctor(tmp_repo, tmp_path_factory):
    assert tool("vendor_kernel.py", "--root", tmp_repo)[0] == 0
    launcher = tmp_repo / "skills" / "qa-demo" / "scripts" / "qa.py"
    workspace = tmp_path_factory.mktemp("work")
    run = lambda *a: subprocess.run([sys.executable, str(launcher), "--workspace", str(workspace), *a], capture_output=True, text=True, timeout=120)
    assert run("init").returncode == 0
    r = run("doctor")
    out = json.loads(r.stdout)
    assert out["command"] == "doctor", r.stdout + r.stderr
    kernel = out["kernel"]
    assert kernel["status"] == "ok" and not kernel["source_checkout"] and kernel["manifest_sha256"]


# --------------------------------------------------------------------------- skill validation

def test_a_valid_skill_passes(tmp_skill, tmp_repo):
    code, out = tool("validate_skills.py", tmp_repo)
    assert code == 0 and "1 skill(s) checked, 0 problem(s)" in out, out


def _break(tmp_skill, defect):
    md = tmp_skill / "SKILL.md"
    if defect == "flow_list":
        md.write_text(md.read_text().replace('consumes: "codebase-map, test-plan"', "consumes: [codebase-map, test-plan]"))
    elif defect == "long_description":
        md.write_text(md.read_text().replace("Demonstrates the layout.", "x" * 300))
    elif defect == "unknown_field":
        md.write_text(md.read_text().replace("license:", "tags: a\nlicense:"))
    elif defect == "wrong_name":
        md.write_text(md.read_text().replace("name: qa-demo", "name: qa-other"))
    elif defect == "missing_section":
        md.write_text(skill_text([s for s in SECTIONS if s != "Red flags"]))
    elif defect == "section_out_of_order":
        swapped = list(SECTIONS); swapped[3], swapped[4] = swapped[4], swapped[3]
        md.write_text(skill_text(swapped))
    elif defect == "over_500_lines":
        md.write_text(md.read_text() + "filler\n" * 500)
    elif defect == "broken_link":
        (tmp_skill / "references" / "notes.md").unlink()
    elif defect == "empty_file":
        (tmp_skill / "references" / "notes.md").write_text("")
    elif defect == "section_sign":
        (tmp_skill / "references" / "notes.md").write_text("See the design, § 6.4.\n")
    elif defect == "plain_colon":    # strict YAML reads ": " in a plain scalar as a nested mapping
        md.write_text(md.read_text().replace("Demonstrates the layout.", "Demonstrates the layout: one skill."))
    elif defect == "plain_hash":     # and " #" as the start of a comment
        md.write_text(md.read_text().replace("Requires python3 3.9+.", "Requires python3 3.9+ #1."))
    elif defect == "plain_metadata":
        md.write_text(md.read_text().replace("role: verifier", "role: verifier: always"))
    elif defect == "bad_escape":     # an escape other than \" and \\ in a double-quoted value
        md.write_text(md.read_text().replace("Requires python3 3.9+.", '"Requires python3\\t3.9+."'))


PLAIN_SCALAR = {"plain_colon": "plain_scalar_indicator", "plain_hash": "plain_scalar_indicator",
                "plain_metadata": "plain_scalar_indicator", "bad_escape": "bad_quoted_scalar"}


@pytest.mark.parametrize("defect", ["flow_list", "long_description", "unknown_field", "wrong_name", "missing_section",
                                    "section_out_of_order", "over_500_lines", "broken_link", "empty_file", "section_sign"]
                         + sorted(PLAIN_SCALAR))
def test_validator_rejects(tmp_skill, tmp_repo, defect):
    _break(tmp_skill, defect)
    code, out = tool("validate_skills.py", tmp_repo)
    kind = dict(PLAIN_SCALAR, flow_list="flow_style").get(defect, defect)
    assert code == 1 and (": %s:" % kind) in out, out
    assert "1 problem(s)" in out, out  # exactly the one defect, nothing collateral


def test_maturity_is_required_and_known(tmp_skill, tmp_repo):
    md = tmp_skill / "SKILL.md"
    good, line = md.read_text(), '  maturity: "experimental"\n'
    assert line in good
    for value in ("experimental", "held-back", "stable"):
        md.write_text(good.replace(line, '  maturity: "%s"\n' % value))
        code, out = tool("validate_skills.py", tmp_repo)
        assert code == 0, (value, out)
    for text, kind in (("", "missing_field"), ('  maturity: ""\n', "unknown_maturity"), ("  maturity: Experimental\n", "unknown_maturity"),
                       ('  maturity: "held back"\n', "unknown_maturity"), ("  maturity: beta\n", "unknown_maturity")):
        md.write_text(good.replace(line, text))
        code, out = tool("validate_skills.py", tmp_repo)
        assert code == 1 and "skills/qa-demo/SKILL.md: %s: metadata.maturity " % kind in out and "1 problem(s)" in out, (text, out)
    from qa import catalog
    shipped = [catalog.parse_frontmatter(path.read_text(encoding="utf-8"))["metadata"].get("maturity")
               for path in sorted((REPO / "skills").glob("*/SKILL.md"))]
    assert shipped == ["experimental"] * 16      # the release candidate's label (6c, D-e)


def test_a_double_quoted_value_with_both_escapes_passes_and_reads_as_its_text(tmp_skill, tmp_repo):
    md = tmp_skill / "SKILL.md"
    md.write_text(md.read_text().replace("description: Demonstrates the layout.",
                                         'description: "Demonstrates the layout: \\"one\\" skill, C:\\\\demo.'))
    md.write_text(md.read_text().replace("needs a valid skill.\n", 'needs a valid skill."\n', 1))
    code, out = tool("validate_skills.py", tmp_repo)
    assert code == 0 and "0 problem(s)" in out, out
    from qa import catalog   # the repository's kernel; tmp_repo holds a copy of it
    read = catalog.parse_frontmatter(md.read_text())["description"]
    assert read == 'Demonstrates the layout: "one" skill, C:\\demo. Use when a test needs a valid skill.'


def test_validator_rejects_a_plain_scalar_indicator_in_an_agent_frontmatter(tmp_skill, tmp_repo):
    agents = tmp_repo / "agents"
    agents.mkdir()
    (agents / "qa-demo.md").write_text('---\nname: qa-demo\ndescription: "Quoted: fine."\ntools: Read\n---\n\nBody.\n')
    assert tool("validate_skills.py", tmp_repo)[0] == 0
    (agents / "qa-demo.md").write_text("---\nname: qa-demo\ndescription: Plain: not fine.\ntools: Read # Grep\n---\n\nBody.\n")
    code, out = tool("validate_skills.py", tmp_repo)
    assert code == 1 and "2 problem(s)" in out, out
    assert out.count("agents/qa-demo.md: plain_scalar_indicator:") == 2, out
    (agents / "qa-demo.md").write_text('---\nname: qa-demo\ndescription: "Bad \\x escape."\ntools: Read\n---\n\nBody.\n')
    code, out = tool("validate_skills.py", tmp_repo)
    assert code == 1 and "agents/qa-demo.md: bad_quoted_scalar:" in out and "1 problem(s)" in out, out


def test_kernel_policy_texts_cite_no_section_numbers(tmp_skill, tmp_repo):
    """FND-024 (A1-6): a policy's reason is shown to the person whose command is refused, who has no design document to open.
    The kernel's sources may cite one; its policies may not, in the shared copy or in a skill's."""
    assert [p.name for p in sorted((REPO / "shared" / "policies").rglob("*.json")) if "\u00a7" in json.dumps(json.loads(p.read_text(encoding="utf-8")),
                                                                                                             ensure_ascii=False)] == []
    assert tool("vendor_kernel.py", "--root", tmp_repo)[0] == 0
    code, out = tool("validate_skills.py", tmp_repo)
    assert code == 0, out
    policy = tmp_skill / "scripts" / "_kernel" / "policies" / "command-guard.json"
    doc = json.loads(policy.read_text(encoding="utf-8"))
    doc["rules"][0]["reason"] += " (\u00a71.2)"
    for escaped in (False, True):                                             # as the character, and as its JSON escape
        policy.write_text(json.dumps(doc, ensure_ascii=escaped), encoding="utf-8")
        code, out = tool("validate_skills.py", tmp_repo)
        assert code == 1 and "_kernel/policies/command-guard.json: section_sign:" in out and "1 problem(s)" in out, out


NAMED = {   # what a text of a skill holds, the kind of problem, and the file it is reported in
    "a_missing_reference": ("Read `references/gone.md` first.", "missing_path"),
    "a_missing_script_in_a_command": ("Command: `python3 <skill-dir>/scripts/gone.py --root .`.", "missing_path"),
    "a_missing_asset_in_a_fence": ("```sh\npython3 x.py --template <skill-dir>/assets/gone.json\n```", "missing_path"),
    "a_missing_path_in_bold": ("Read **references/gone.md** first.", "missing_path"),
    "a_missing_path_at_the_end_of_a_bold_phrase": ("**Read references/gone.md** first.", "missing_path"),
    "a_missing_path_in_italics": ("Read _scripts/gone.py_ first.", "missing_path"),
    "a_missing_folder_in_bold": ("Look in **assets/gone** first.", "missing_path"),
    "a_missing_path_after_a_dot": ("Read `./references/gone.md` first.", "missing_path"),
    "a_missing_path_in_a_brace_list": ("Read `references/{notes,gone}.md` first.", "missing_path"),
    "raw_git": ("Run `git status` before you start.", "raw_git"),
    "raw_git_from_the_other_list": ("Run `git rev-list HEAD` before you start.", "raw_git"),
    "raw_git_over_two_lines": ("Before you start, run git\nstatus in the root.", "raw_git"),
    "raw_git_over_a_continued_line": ("```sh\ngit -C . \\\n  log -1\n```", "raw_git"),
    "raw_git_with_options": ("```sh\ncd x && git -C . log -1\n```", "raw_git"),
    "a_host_variable": ("Run `python3 ${CLAUDE_SKILL_DIR}/scripts/x.py`.", "host_variable"),
    "a_bare_host_variable": ("The path is in CLAUDE_PLUGIN_ROOT.", "host_variable"),
    "host_arguments": ("Answer $ARGUMENTS now.", "host_variable"),
}
FINE = ("Read `references/notes.md` and `references/`; copy `assets/plans/<mode>.json`; a project's own `scripts/deploy*`; "
        "`python3 <skill-dir>/scripts/git_read.py status`; the git history; `${{ github.sha }}`; https://example.com/assets/x.png; "
        "**references/notes.md**, `./references/{notes}.md`, `references/{notes,notes}.md`, `../references/up.md`, the state of git.\n\n"
        "Log what you saw. It uses git\n\nstatus words.")


def test_validator_reports_missing_named_paths_orphans_raw_git_and_host_variables(tmp_skill, tmp_repo):
    """FND-027 (A1-12): the rules that held only by a hand search. They are read in SKILL.md, in a skill's other Markdown and in
    the agents, not in a skill's evals."""
    md, notes = tmp_skill / "SKILL.md", tmp_skill / "references" / "notes.md"
    (tmp_skill / "scripts").mkdir()
    (tmp_skill / "scripts" / "git_read.py").write_text("import _shared\n")
    (tmp_skill / "scripts" / "_shared.py").write_text("X = 1\n")             # named by nothing but the script that imports it
    (tmp_skill / "assets" / "rules").mkdir(parents=True)
    (tmp_skill / "assets" / "rules" / "one.yaml").write_text("a: 1\n")       # its directory is named
    (tmp_skill / "evals").mkdir()
    (tmp_skill / "evals" / "case.md").write_text(" ".join(text for text, _kind in NAMED.values()))
    good_md, good_notes = md.read_text() + "\n" + FINE + "\n", "Notes, and `assets/rules/`.\n"
    md.write_text(good_md); notes.write_text(good_notes)
    code, out = tool("validate_skills.py", tmp_repo)
    assert code == 0, out
    for case, (text, kind) in sorted(NAMED.items()):
        for path, good in ((md, good_md), (notes, good_notes)):
            path.write_text(good + "\n" + text + "\n")
            code, out = tool("validate_skills.py", tmp_repo)
            where = path.relative_to(tmp_repo).as_posix()
            assert code == 1 and "%s: %s: " % (where, kind) in out and "1 problem(s)" in out, (case, out)
            path.write_text(good)
    for name in ("references/lost.md", "scripts/lost.py", "assets/lost.json"):
        (tmp_skill / name).write_text("x = 1\n")
        code, out = tool("validate_skills.py", tmp_repo)
        assert code == 1 and "skills/qa-demo/%s: orphan_file: " % name in out and "1 problem(s)" in out, out
        (tmp_skill / name).unlink()
    agents = tmp_repo / "agents"
    agents.mkdir()
    for case in ("raw_git", "a_host_variable"):
        (agents / "qa-demo.md").write_text("---\nname: qa-demo\n---\n\n%s\n" % NAMED[case][0])
        code, out = tool("validate_skills.py", tmp_repo)
        assert code == 1 and "agents/qa-demo.md: %s: " % NAMED[case][1] in out and "1 problem(s)" in out, out


def test_validator_ignores_the_vendored_kernel_but_not_a_link_out_of_the_skill(tmp_skill, tmp_repo):
    assert tool("vendor_kernel.py", "--root", tmp_repo)[0] == 0   # kernel sources cite section numbers
    assert tool("validate_skills.py", tmp_repo)[0] == 0
    (tmp_skill / "SKILL.md").write_text((tmp_skill / "SKILL.md").read_text() + "[x](../../README.md)\n")
    (tmp_repo / "README.md").write_text("r\n")
    assert ": link_escapes_skill:" in tool("validate_skills.py", tmp_repo)[1]


# --------------------------------------------------------------------------- catalog

def _catalog(root, skills, entries):
    (root / "catalog.json").write_text(json.dumps({"version": 1, "skills": skills,
                                                   "responsibilities": [{"key": k, "owner": o, "step": "Review"} for k, o in entries]}))


def test_catalog_refuses_two_owners_for_one_key(tmp_path):
    for name in ("qa-a", "qa-b"):
        d = tmp_path / "skills" / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(FRONTMATTER.replace("qa-demo", name) + "\n## Procedure\n\n1. Review. Read the suite.\n")
    _catalog(tmp_path, ["qa-a", "qa-b"], [("test-suite-changes", "qa-a")])
    assert tool("check_catalog.py", tmp_path)[0] == 0
    _catalog(tmp_path, ["qa-a", "qa-b"], [("test-suite-changes", "qa-a"), ("test-suite-changes", "qa-b")])
    code, out = tool("check_catalog.py", tmp_path)
    assert code == 1 and "several_owners" in out and "qa-a, qa-b" in out


def test_catalog_refuses_a_skill_that_is_listed_but_not_built_and_the_reverse(tmp_path):
    d = tmp_path / "skills" / "qa-demo"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(FRONTMATTER)
    _catalog(tmp_path, ["qa-ghost"], [("k", "qa-ghost")])
    code, out = tool("check_catalog.py", tmp_path)
    assert code == 1 and "skill_not_built" in out and "skill_not_listed" in out


def test_check_repo_holds_a_vendored_policy_to_the_same_schema(tmp_repo):
    assert tool("vendor_kernel.py", "--root", tmp_repo)[0] == 0
    assert tool("check_repo.py", tmp_repo)[0] == 0
    (tmp_repo / "skills" / "qa-demo" / "scripts" / "_kernel" / "policies" / "redaction.json").write_text("{}\n")
    code, out = tool("check_repo.py", tmp_repo)
    assert code == 1 and "_kernel/policies/redaction.json: policy_invalid" in out


SUITE_SCRIPTS = {("qa-frontend", "static_ui_scan.py"), ("qa-frontend", "wcag_table.py"), ("qa-release", "workflow_scan.py"),
                 ("qa-release", "release_check.py"), ("qa-mobile", "mobile_static.py"), ("qa-security", "unicode_scan.py")}


def test_static_scripts_policy_matches_the_shipped_scripts(tmp_path):
    """static-scripts.json is what vendor_kernel.py computes from the shipped scripts; a changed byte is drift, and a
    listed file that is missing refuses the write."""
    shipped = REPO / "shared" / "policies" / "static-scripts.json"
    policy = json.loads(shipped.read_text(encoding="utf-8"))
    assert {(e["skill"], e["name"]) for e in policy["scripts"]} == SUITE_SCRIPTS and len(policy["scripts"]) == 6
    for entry in policy["scripts"]:
        source = REPO / "skills" / entry["skill"] / "scripts"
        assert entry["name"] in entry["files"]
        for name, digest in entry["files"].items():
            assert digest == "sha256:" + hashlib.sha256((source / name).read_bytes()).hexdigest(), (entry["skill"], name)
        text = (source / entry["name"]).read_text(encoding="utf-8")
        for option in entry["path_options"] + entry["out_options"]:
            assert '"%s"' % option in text, (entry["name"], option)   # spelled as the script's own parser has it
    # the repository's copy of the policy is what the tool writes from those files alone
    shutil.copytree(REPO / "shared", tmp_path / "shared", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "shared" / "policies" / "static-scripts.json").write_text('{"version": 1, "scripts": []}\n')
    for entry in policy["scripts"]:
        target = tmp_path / "skills" / entry["skill"] / "scripts"
        target.mkdir(parents=True, exist_ok=True)
        for name in entry["files"]:
            shutil.copy(REPO / "skills" / entry["skill"] / "scripts" / name, target / name)
    code, out = tool("vendor_kernel.py", "--check", "--root", tmp_path)
    assert code == 1 and "shared/policies/static-scripts.json: static_scripts_drift" in out, out
    code, out = tool("vendor_kernel.py", "--root", tmp_path)
    assert code == 0, out
    assert (tmp_path / "shared" / "policies" / "static-scripts.json").read_bytes() == shipped.read_bytes()
    assert (tmp_path / "skills" / "qa-security" / "scripts" / "_kernel" / "policies" / "static-scripts.json").read_bytes() == shipped.read_bytes()
    assert tool("vendor_kernel.py", "--check", "--root", tmp_path)[0] == 0
    assert tool("check_repo.py", tmp_path)[0] == 0
    changed = tmp_path / "skills" / "qa-security" / "scripts" / "unicode_scan.py"
    changed.write_bytes(changed.read_bytes() + b"\n")
    code, out = tool("vendor_kernel.py", "--check", "--root", tmp_path)
    assert code == 1 and "static_scripts_drift" in out and "1 difference" in out, out
    (tmp_path / "skills" / "qa-frontend" / "scripts" / "static_ui_scan.py").unlink()
    before = (tmp_path / "shared" / "policies" / "static-scripts.json").read_bytes()
    code, out = tool("vendor_kernel.py", "--root", tmp_path)
    assert code == 1 and "missing: skills/qa-frontend/scripts/static_ui_scan.py" in out and "refused" in out, out
    assert (tmp_path / "shared" / "policies" / "static-scripts.json").read_bytes() == before


# --------------------------------------------------------------------------- symlinks under a skill

def _snapshot(path):
    return {p.relative_to(path).as_posix(): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()}


@pytest.mark.parametrize("mode", ["check", "write"])
@pytest.mark.parametrize("link", ["scripts", "_kernel", "qa.py"])
def test_vendoring_refuses_a_symlink_before_touching_anything(tmp_repo, tmp_path_factory, link, mode):
    assert tool("vendor_kernel.py", "--root", tmp_repo)[0] == 0
    scripts = tmp_repo / "skills" / "qa-demo" / "scripts"
    outside = tmp_path_factory.mktemp("outside")
    if link == "scripts":
        shutil.copytree(scripts, outside / "scripts")
        shutil.rmtree(scripts)
        scripts.symlink_to(outside / "scripts")
        guarded = outside
    elif link == "_kernel":
        shutil.copytree(scripts / "_kernel", outside / "_kernel")
        shutil.rmtree(scripts / "_kernel")
        (scripts / "_kernel").symlink_to(outside / "_kernel")
        guarded = outside
    else:
        shutil.copy(scripts / "qa.py", outside / "qa.py")
        (scripts / "qa.py").unlink()
        (scripts / "qa.py").symlink_to(outside / "qa.py")   # identical bytes: only the link itself is wrong
        guarded = outside
    # drift to prove that nothing is repaired through the link, and that the kernel in the skill is not half replaced
    victim = guarded / ("scripts/_kernel" if link == "scripts" else "_kernel" if link == "_kernel" else "qa.py")
    victim = victim / "qa" / "ids.py" if victim.is_dir() else victim
    if link != "qa.py":
        victim.write_bytes(victim.read_bytes() + b"# drift\n")
    before = _snapshot(guarded)
    code, out = tool("vendor_kernel.py", *(["--check"] if mode == "check" else []), "--root", tmp_repo)
    assert code == 1 and "symlink" in out, out
    assert _snapshot(guarded) == before
    assert (tmp_repo / "skills" / "qa-demo" / "scripts").is_symlink() == (link == "scripts")
    assert (scripts / "_kernel").is_symlink() == (link == "_kernel")
    assert (scripts / "qa.py").is_symlink() == (link == "qa.py")


def test_every_skill_python_file_outside_the_vendored_kernel_starts_with_the_annotations_import():
    """Python 3.9 is the floor: annotations stay strings, so a newer annotation form cannot break an older interpreter."""
    missing = []
    for path in sorted((REPO / "skills").glob("*/**/*.py")):
        parts = path.relative_to(REPO).parts
        if "_kernel" in parts or "__pycache__" in parts or path.name == "qa.py" or path.name.startswith("_") and path.stat().st_size == 0:
            continue
        if "from __future__ import annotations" not in path.read_text(encoding="utf-8"):
            missing.append(str(path.relative_to(REPO)))
    assert missing == []
