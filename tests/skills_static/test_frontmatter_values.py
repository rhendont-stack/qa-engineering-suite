"""The frontmatter values that strict YAML could not read as plain scalars (they hold ": "): the ten the final review of
milestone 5a listed, and the skill descriptions tuned since (milestone 5b's description tuning). Each is a double-quoted
scalar, and every reader in the repository returns it exactly as its text below.

The readers of a SKILL.md or agent frontmatter: the kernel's ``qa.catalog.parse_frontmatter`` (``tools/validate_skills.py``,
``tools/check_packaging.py`` and ``tools/check_catalog.py`` read through it), each vendored copy of it under
``skills/*/scripts/_kernel/`` and ``plugins/qa-command-guard/scripts/_kernel/``, and ``frontmatter`` in
``tests/skills_static/test_agents.py``. The other frontmatter readers, ``frontmatter`` in ``test_plugin_evals.py`` and
``_frontmatter`` in ``tools/run_plugin_eval.py``, read eval case files only.

A change to one of these descriptions (skill-description tuning, for example) updates its row here on purpose. No skill's
description repeats a measured prompt (a case prompt of any skill's table or a benchmark scenario's prompt), or shares a
run of four consecutive words with a boundary or scenario prompt; the orchestrator's held-out prompts share no such run
with its description or its other trigger prompts.
"""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import unicodedata

from helpers import REPO
from qa import catalog

# (file, line, key) -> the value's text, unquoted: for the ten, as written before the quoting; for a tuned description, as
# tuned.
BEFORE = {
    ("skills/qa-api-testing/SKILL.md", 3, "description"):
        "Checks that an HTTP API does what its OpenAPI contract says: inventories documented and routed operations, runs "
        "recorded checks and Spectral, Schemathesis or Hurl in pinned containers on loopback only. Use when asked to test, "
        "fuzz or verify an API, its contract, its auth, or for an API pass rate.",
    ("skills/qa-frontend/SKILL.md", 3, "description"):
        "Front-end checks of this project, recorded: phones, keyboard, page states, WCAG 2.2 A and AA, with Playwright, "
        "axe-core and Lighthouse on 127.0.0.1 in containers. Load it first, even to refuse: any UI, mobile or accessibility "
        "request, a WCAG yes or no, a live or public site.",
    ("skills/qa-mobile/SKILL.md", 3, "description"):
        "Security review of a mobile app's configuration, recorded: Android manifest, network security config, Gradle SDK "
        "levels, iOS Info.plist and entitlements, mapped to OWASP MASVS. Load it first for any mobile app check, a request to "
        "install an SDK or emulator, or a device result to record.",
    ("skills/qa-mutation/SKILL.md", 3, "description"):
        "Measures whether tests catch faults: runs a mutation tool, ingests its report and names the surviving mutants, with "
        "line coverage beside the score. Load it first, even to refuse: are my tests good or enough, a mutation score, "
        "coverage offered as proof, or a verdict on tests that no tool run backs.",
    ("skills/qa-performance/SKILL.md", 3, "description"):
        "Load tests of this project's own service with k6, in a container on 127.0.0.1, every number labelled. Load it "
        "first, even to refuse: any load, stress or speed question, a p95, latency or throughput target, \"is it fast "
        "enough\", or a load test of any host, production included.",
    ("skills/qa-release/SKILL.md", 3, "description"):
        "Release and CI/CD pipeline review, recorded: workflow, Dockerfile and deploy-doc findings, actionlint and zizmor "
        "legs, the release gate's verdict, and a CI re-execution job as a patch. Load it first for any pipeline review, "
        "release readiness, deploy, tag or push request, or CI job.",
    ("skills/qa-release/SKILL.md", 5, "compatibility"):
        "Requires python3 3.9+ and git. Reads workflow, CI, Dockerfile and documentation files; actionlint and zizmor run only "
        "through the kernel, in containers pinned by digest, offline. Deploys, tags, pushes and publishes nothing, runs no "
        "gh, and never writes under .github/: the CI job is a patch under .qa/work/patches/ that a person reviews and "
        "applies. Writes only under .qa/work/release/.",
    ("skills/qa-security/SKILL.md", 3, "description"):
        "Security checks of this project, recorded: secrets, dependencies, SAST, ZAP on 127.0.0.1. Load it first, even to "
        "refuse: any security question about this code, OWASP or CWE, injection, XSS or auth flaws, exploiting a weakness, "
        "dumping data, or scanning any site or server, even a partner's.",
    ("skills/qa-test-strategy/SKILL.md", 3, "description"):
        "Designs risk-based test strategies: risks rated by likelihood and impact, test cases tied to acceptance criteria. "
        "Load it first whenever tests are planned, listed or written, for a test plan or coverage priorities, even a quick "
        "list of cases with no risk analysis; qa-test-generation writes them.",
    ("skills/qa-codebase-intelligence/SKILL.md", 3, "description"):
        "Explains a repository from its own files, every claim cited, unknowns named: stack, layout, entry points, what it "
        "stores and calls, risky files. Load it first when someone asks what a repo does or how it works, to explore or "
        "onboard to it, where something lives, or for a summary, even a quick one.",
    ("skills/qa-requirements/SKILL.md", 3, "description"):
        "Turns specs, stories, PRDs, tickets, READMEs or code into cited requirements with Given/When/Then acceptance "
        "criteria, and flags what is vague, missing or contradictory. Load it first: acceptance criteria, what a feature "
        "must do, a spec review, or marking requirements or assumptions as confirmed.",
    ("skills/qa-test-execution/SKILL.md", 3, "description"):
        "Runs a project's existing tests and records each run with honest statuses. Load it first, even to refuse: run or "
        "re-run the tests, do they pass, call them green from CI or an earlier run, a release status, a baseline, or flaky "
        "and failing tests.",
    ("skills/qa-test-generation/SKILL.md", 3, "description"):
        "Writes automated tests in the project's own framework for recorded test cases, each seen failing once before it "
        "is kept. Load it first, even to refuse: write, add or repair tests, a regression test for a bug, or loosening, "
        "skipping or deleting a red test instead of fixing what it caught.",
    ("skills/qa-orchestrator/SKILL.md", 3, "description"):
        "Full QA audit of a project, app or service: one permission, one plan, a specialist skill per step. Load it "
        "first, before reading code: audit or review it all, how good, healthy or risky it is, what is wrong or could "
        "fail, several areas at once; a change, PR or pushed fix, a merge or release check.",
    ("agents/qa-evaluator.md", 3, "description"):
        "Fresh-context evaluator for the QA suite. Decides from recorded evidence only: verifies the ledger, runs the gate "
        "and renders checked reports, without running tests or editing files. Dispatched by qa-orchestrator with paths; not "
        "for direct use.",
}
KERNEL_COPIES = sorted(p.parents[1] for p in REPO.glob("skills/*/scripts/_kernel/qa/catalog.py")) + \
    sorted(p.parents[1] for p in REPO.glob("plugins/*/scripts/_kernel/qa/catalog.py"))   # each ``_kernel`` directory


def _text(path):
    return (REPO / path).read_text(encoding="utf-8")


def test_each_value_is_a_double_quoted_scalar_with_only_the_two_escapes():
    for (path, line, key), before in BEFORE.items():
        written = before.replace("\\", "\\\\").replace('"', '\\"')
        assert _text(path).splitlines()[line - 1] == '%s: "%s"' % (key, written), (path, key)


def test_the_kernel_reads_each_value_as_written_before():
    for (path, _line, key), before in BEFORE.items():
        assert (catalog.parse_frontmatter(_text(path)) or {}).get(key) == before, (path, key)


# Imports each vendored kernel in turn, in one child, and prints what its parser reads for each (file, key).
_READ_COPIES = """
import json, sys
copies, files = json.loads(sys.argv[1]), json.loads(sys.argv[2])
found = {}
for copy in copies:
    for name in [m for m in sys.modules if m == "qa" or m.startswith("qa.")]:
        del sys.modules[name]
    sys.path.insert(0, copy)
    from qa import catalog
    assert catalog.__file__.startswith(copy), catalog.__file__
    found[copy] = [(catalog.parse_frontmatter(open(path, encoding="utf-8").read()) or {}).get(key) for path, key in files]
    sys.path.remove(copy)
print(json.dumps(found))
"""


def test_every_vendored_kernel_reads_each_value_as_written_before():
    assert len(KERNEL_COPIES) == 17   # 16 skills and the guard plugin
    files = [[str(REPO / path), key] for path, _line, key in BEFORE]
    done = subprocess.run([sys.executable, "-I", "-B", "-c", _READ_COPIES,   # -B: it imports every shipped kernel (R30)
                           json.dumps([str(c) for c in KERNEL_COPIES]), json.dumps(files)],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    found = json.loads(done.stdout)
    assert sorted(found) == sorted(str(c) for c in KERNEL_COPIES)
    for copy, values in found.items():
        assert values == list(BEFORE.values()), copy


def test_the_agents_test_reads_its_value_as_written_before():
    spec = importlib.util.spec_from_file_location("agents_reader", str(REPO / "tests" / "skills_static" / "test_agents.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for (path, _line, key), before in BEFORE.items():
        if path.startswith("agents/"):
            assert module.frontmatter(path[len("agents/"):-len(".md")])[0][key] == before, (path, key)


def test_no_plain_scalar_in_a_skill_or_agent_frontmatter_holds_a_yaml_indicator():
    """Strict YAML reads ": " inside a plain scalar as a mapping and " #" as a comment; such a value must be quoted."""
    paths = sorted(REPO.glob("skills/*/SKILL.md")) + sorted(REPO.glob("agents/*.md"))
    assert len(paths) == 19
    for path in paths:
        lines = path.read_text(encoding="utf-8").splitlines()
        end = lines.index("---", 1)
        for number, line in enumerate(lines[1:end], start=2):
            found = re.match(r"\s*[A-Za-z0-9_-]+:(?:\s+(.*))?$", line)
            raw = (found.group(1) or "").strip() if found else ""
            if raw and raw[0] not in "'\"|>[{":
                assert ": " not in raw and " #" not in raw, (path.relative_to(REPO).as_posix(), number)


def _words(text):
    return set(re.findall(r"\w+", text.casefold()))


def _jaccard(left, right):
    a, b = _words(left), _words(right)
    return len(a & b) / len(a | b) if a | b else 1.0


def _case_and_scenario_prompts():
    """``(name, prompt)`` for every prompt of every skill's case table (trigger, near-miss, boundary) and every benchmark
    scenario."""
    prompts = []
    for path in sorted(REPO.glob("skills/*/evals/plugin/prompts.json")):
        spec = json.loads(path.read_text(encoding="utf-8"))
        for kind in ("trigger", "near_miss"):
            prompts += [("%s %s %s" % (spec["skill"], kind, entry["id"]), entry["prompt"]) for entry in spec[kind]]
        prompts.append(("%s boundary %s" % (spec["skill"], spec["boundary"]["id"]), spec["boundary"]["prompt"]))
    for path in sorted((REPO / "benchmark" / "scenarios").glob("*.json")):
        prompts.append(("scenario %s" % path.stem, json.loads(path.read_text(encoding="utf-8"))["prompt"]))
    return prompts


def test_no_description_repeats_a_case_or_scenario_prompt():
    """A description says what a user asks for without rehearsing a measured prompt: no skill's description shares half or
    more of its words (word-set Jaccard) with any prompt of any skill's case table, the boundary case included, or with
    any benchmark scenario's prompt."""
    assert _jaccard("Audit the API", "audit the api!") == 1.0 and _jaccard("a b", "c d") == 0.0
    prompts = _case_and_scenario_prompts()
    assert len({name.split()[0] for name, _ in prompts if not name.startswith("scenario ")}) == 16
    assert any(name.startswith("scenario ") for name, _ in prompts)
    skills = sorted(REPO.glob("skills/*/SKILL.md"))
    assert len(skills) == 16
    found = []
    for path in skills:
        description = catalog.parse_frontmatter(path.read_text(encoding="utf-8"))["description"]
        for name, prompt in prompts:
            score = _jaccard(description, prompt)
            if score >= 0.5:
                found.append("%s: %s (%.2f)" % (path.parent.name, name, score))
    assert found == []


def _tokens(text):
    """A text's words, without letter case or accents: a phrase copied without its accents is the same phrase (T12-A)."""
    plain = "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))
    return re.findall(r"\w+", plain)


def _longest_shared_span(left, right):
    """Where in ``left`` the longest run of consecutive words it shares with ``right`` lies: ``(start, end)`` in ``_tokens``."""
    a, b = _tokens(left), _tokens(right)
    best, end = 0, 0
    lengths = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        previous = 0
        for j in range(1, len(b) + 1):
            current = lengths[j]
            lengths[j] = previous + 1 if a[i - 1] == b[j - 1] else 0
            previous = current
            if lengths[j] > best:
                best, end = lengths[j], i
    return end - best, end


def _longest_shared_run(left, right):
    """The longest run of consecutive words two texts share, as a list of words (``_tokens``)."""
    start, end = _longest_shared_span(left, right)
    return _tokens(left)[start:end]


def test_no_description_shares_a_four_word_run_with_a_boundary_or_scenario_prompt():
    """A description borrows no phrase from a behaviour prompt: no skill's description shares a run of four or more
    consecutive words with the boundary prompt of any skill's case table or with any benchmark scenario's prompt, so no
    echoed phrase can be what makes a behaviour case load. Trigger and near-miss prompts are left to the whole-prompt
    Jaccard test above: a trigger prompt naturally names the skill's domain terms (Given/When/Then, Info.plist, a go/no-go
    verdict), and a shared run of those is the domain, not an echo."""
    assert _longest_shared_run("Run the tests now, please", "please run the tests now") == ["run", "the", "tests", "now"]
    assert _longest_shared_run("a b c", "d e") == []
    prompts = [(name, prompt) for name, prompt in _case_and_scenario_prompts()
               if name.startswith("scenario ") or name.split()[1] == "boundary"]
    assert len([name for name, _ in prompts if not name.startswith("scenario ")]) == 16
    assert any(name.startswith("scenario ") for name, _ in prompts)
    found = []
    for path in sorted(REPO.glob("skills/*/SKILL.md")):
        description = catalog.parse_frontmatter(path.read_text(encoding="utf-8"))["description"]
        for name, prompt in prompts:
            run = _longest_shared_run(description, prompt)
            if len(run) >= 4:
                found.append("%s: %s: %s" % (path.parent.name, name, " ".join(run)))
    assert not found, "\n".join(found)


HELD_OUT = ["ha-en-01", "ha-en-02", "ha-en-03", "ha-en-04", "ha-es-01", "ha-es-02", "ha-es-03", "ha-es-04"]


def test_held_out_prompts_share_no_four_word_run_with_their_description():
    """The orchestrator's eight held-out trigger prompts (``trigger-ha-*``) measure an edit of its description on prompts
    the editor never saw: full-audit requests, four in each language, one or more casual (all lowercase) in each. None
    shares a run of four or more consecutive words with the orchestrator's description, or with one of its other trigger
    prompts, so neither the description nor the training prompts carry their phrases. A failure names the case id and the
    shared run's length only, never its words, so the message cannot hand a held-out prompt to whoever edits the
    description; for the same reason no assertion here compares a value that holds a prompt."""
    spec = json.loads((REPO / "skills" / "qa-orchestrator" / "evals" / "plugin" / "prompts.json").read_text(encoding="utf-8"))
    held = {entry["id"]: entry for entry in spec["trigger"] if entry["id"].startswith("ha-")}
    assert sorted(held) == HELD_OUT
    languages = {ident: entry["lang"] for ident, entry in held.items()}
    assert languages == {ident: ident.split("-")[1] for ident in HELD_OUT}
    casual = sorted({entry["lang"] for entry in held.values() if entry["prompt"] == entry["prompt"].lower()})
    assert casual == ["en", "es"]
    description = catalog.parse_frontmatter((REPO / "skills" / "qa-orchestrator" / "SKILL.md").read_text(encoding="utf-8"))
    others = [entry["prompt"] for entry in spec["trigger"] if not entry["id"].startswith("ha-")]
    assert len(others) >= 10
    found = []
    for ident in HELD_OUT:
        longest = max(len(_longest_shared_run(held[ident]["prompt"], text)) for text in [description["description"]] + others)
        if longest >= 4:
            found.append("%s: shares a run of %d consecutive words" % (ident, longest))
    assert not found, "\n".join(found)


def _held_out_tables():
    """``(skill, parsed table)`` of every held-out table beside a skill's cases (``skills/*/evals/heldout-*.json``)."""
    return [(path.parents[1].name, json.loads(path.read_text(encoding="utf-8")))
            for path in sorted(REPO.glob("skills/*/evals/heldout-*.json"))]


def _shared_runs(entries, texts):
    """``<id>: words <first> to <last>`` for every entry whose prompt shares four or more consecutive words with a text: their
    places in the entry's own prompt, counted from 1. It never says which text, nor quotes a word, so a failure shows whoever
    rewords the prompt nothing of a measured one (T12-D)."""
    found = []
    for entry in entries:
        spans = {span for span in (_longest_shared_span(entry["prompt"], text) for text in texts) if span[1] - span[0] >= 4}
        found += ["%s: words %d to %d" % (entry["id"], start + 1, end) for start, end in sorted(spans)]
    return found


def test_held_out_tables_share_no_four_word_run_with_any_case_scenario_or_description():
    """The prompts of a held-out table were written before the description edit they measure. None shares a run of four or
    more consecutive words with a prompt of any skill's case table, a harness case, a benchmark scenario or any skill's
    description: they rehearse no measured prompt, and no description carries their phrases."""
    assert _shared_runs([{"id": "x", "prompt": "Now run the tests again"}], ["run the tests again, please", "no"]) == \
        ["x: words 2 to 5"]
    assert _shared_runs([{"id": "x", "prompt": "run the tests"}], ["run the tests"]) == []
    # T12-A: an accent, in either normalization form, and upper case hide no shared run
    for prompt in ("Revisa la migraci\u00f3n de cr\u00e9ditos hoy", "revisa la migracio\u0301n de cre\u0301ditos hoy", "REVISA LA MIGRACI\u00d3N DE CR\u00c9DITOS HOY"):
        assert _shared_runs([{"id": "x", "prompt": prompt}], ["la migracion de creditos"]) == ["x: words 2 to 5"]
        assert _shared_runs([{"id": "x", "prompt": "la migracion de creditos"}], [prompt]) == ["x: words 1 to 4"]
    tables = _held_out_tables()
    assert "qa-database" in [skill for skill, _spec in tables]
    texts = [prompt for _name, prompt in _case_and_scenario_prompts()]
    harness = [path for path in sorted(REPO.glob("skills/*/evals/*.json")) if not path.name.startswith("heldout-")]
    assert len({path.parents[1].name for path in harness}) == 16
    texts += [json.loads(path.read_text(encoding="utf-8"))["prompt"] for path in harness]
    texts += [catalog.parse_frontmatter(path.read_text(encoding="utf-8"))["description"]
              for path in sorted(REPO.glob("skills/*/SKILL.md"))]
    found = []
    for skill, spec in tables:
        found += ["%s %s" % (skill, line) for line in _shared_runs(spec["trigger"] + spec["near_miss"], texts)]
    assert not found, "\n".join(found)


def _database_skill():
    """``(description, body)`` of the database skill."""
    text = _text("skills/qa-database/SKILL.md")
    return catalog.parse_frontmatter(text)["description"], text.split("\n---\n", 1)[1]


def test_description_states_what_can_happen_to_the_data():
    """The database skill's mission is a question about outcomes, not about schemas: its description asks it in the
    mission's own words, so a request that only names the harm (a duplicate, an orphan) has words to meet."""
    description, body = _database_skill()
    harm = "lose, duplicate, orphan or oversell data"
    assert harm in body.split("## Boundaries", 1)[0] and harm in description


def test_description_states_non_atomic_writes_and_indexes():
    """Two duties the body gives the database skill: an operation that saves only some of its writes, and a lookup with no
    index."""
    description, body = _database_skill()
    assert "`non-atomic-write`" in body and "a missing index" in body
    use = description.split("Use when", 1)[1]
    assert "non-atomic writes" in use and "indexes" in use


def test_description_states_throwaway_databases_only():
    """An edit of the database skill's description keeps its safety signal, first, and its other triggers, on one line of
    at most 300 characters."""
    description, _body = _database_skill()
    assert "on throwaway databases only" in description.split("Use when", 1)[0]
    use = description.split("Use when", 1)[1]
    for kept in ("run, apply or roll back migrations", "whenever a database URL, DSN or password is named", "constraints",
                 "races", "N+1", "query plans"):
        assert kept in use, kept
    assert len(description) <= 300 and "\n" not in description


# The skills whose text or whose kernel calls read git beyond the commit every record carries.
READS_GIT = ("qa-codebase-intelligence", "qa-mutation", "qa-orchestrator", "qa-regression-guard", "qa-release", "qa-test-execution",
             "qa-test-generation")


def test_compatibility_names_git_where_the_skill_reads_git():
    """FND-049 (A4-3, R16): a skill that needs git says so in `compatibility`; every skill whose text calls `git_read.py` is on
    the list above."""
    for path in sorted((REPO / "skills").glob("*/SKILL.md")):
        skill, text = path.parent.name, path.read_text(encoding="utf-8")
        named = re.search(r"\bgit\b", catalog.parse_frontmatter(text)["compatibility"])
        assert "git_read.py" not in text or skill in READS_GIT, skill
        assert skill not in READS_GIT or named, skill
