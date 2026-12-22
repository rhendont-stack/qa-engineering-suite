"""qa-orchestrator's plan templates and the text that uses them: every mode with a plan has a template the kernel accepts, the
full audit follows the full-audit graph, the pre-production plan holds its mandatory set, every skill a template names has a
row in the delegation table with its own role, and step 8 still runs the gate before any answer, with the mode's profile.

These pin skill-text edits made without a paid run (unmeasured edits, deviation 58 precedent)."""
from __future__ import annotations

import graphlib
import json
import re

from helpers import REPO
from qa import catalog, gate, schema, vocab

ORCHESTRATOR = REPO / "skills" / "qa-orchestrator"
PLANS = ORCHESTRATOR / "assets" / "plans"
SKILL_TEXT = (ORCHESTRATOR / "SKILL.md").read_text(encoding="utf-8")
APPLICABILITY = (ORCHESTRATOR / "references" / "applicability.md").read_text(encoding="utf-8")
DELEGATION = (ORCHESTRATOR / "references" / "delegation.md").read_text(encoding="utf-8")
CATALOG = json.loads((REPO / "catalog.json").read_text(encoding="utf-8"))["skills"]
TEMPLATE = {"$ref": "plan.schema.json#/$defs/template"}
# The mode each template plans, and how the skill text names it.
MODES = {"change": "a targeted review", "fix": "a fix verification", "audit": "a full audit", "release": "a pre-production validation"}
# What each domain step's one recorded run needs: the activity of the leg that leaves its execution.
MAIN_LEG = {"qa-security": "static-analysis", "qa-database": "db-ephemeral", "qa-api-testing": "test-execution-local",
            "qa-release": "static-analysis", "qa-frontend": "static-analysis", "qa-mobile": "static-analysis",
            "qa-performance": "load-test", "qa-test-generation": "write-tests", "qa-mutation": "test-execution-local",
            "qa-test-execution": "test-execution-local", "qa-regression-guard": "test-execution-local"}
# The subagents may not write files, so only the read-and-run seats go to one.
SEATS = {"qa-codebase-intelligence": "qa-auditor", "qa-test-execution": "qa-verifier", "qa-reporting": "qa-evaluator"}


def template(mode):
    return json.loads((PLANS / (mode + ".json")).read_text(encoding="utf-8"))


def by_skill(plan):
    found = {}
    for step in plan["steps"]:
        assert step["skill"] not in found, step["skill"]           # one step per skill
        found[step["skill"]] = step
    return found


def ancestors(plan, step_id):
    """Every step ``step_id`` waits for, directly or through another step."""
    graph = {s["id"]: set(s.get("depends_on", [])) for s in plan["steps"]}
    seen, todo = set(), list(graph[step_id])
    while todo:
        current = todo.pop()
        if current not in seen:
            seen.add(current)
            todo.extend(graph[current])
    return seen


def kinds(step):
    return {o["kind"]: o for o in step["expected_outputs"]}


def procedure_step(number):
    """The text of one numbered step of the Procedure."""
    procedure = SKILL_TEXT.split("\n## Procedure\n", 1)[1].split("\n## ", 1)[0]
    found = re.search(r"^%d\. (.*)$" % number, procedure, re.M)
    assert found, number
    return found.group(1)


def section(text, title):
    """The text under ``## <title>``, up to the next section."""
    return text.split("\n## %s\n" % title, 1)[1].split("\n## ", 1)[0]


def plan_table(title):
    """``{step id: skill}`` from the table under ``## <title>`` in applicability.md."""
    return dict(re.findall(r"^\| (S\d{2})\b[^|]*\| `(qa-[a-z-]+)` \|", section(APPLICABILITY, title), re.M))


def conditional(title):
    """The skills whose row in that table is marked conditional."""
    return set(re.findall(r"^\| S\d{2} \(conditional\) \| `(qa-[a-z-]+)` \|", section(APPLICABILITY, title), re.M))


# --------------------------------------------------------------------------- every template

def test_every_template_validates_and_names_catalog_skills():
    assert sorted(p.stem for p in PLANS.glob("*.json")) == sorted(MODES) and set(MODES) == set(vocab.PROFILES)
    for mode in MODES:
        plan = template(mode)
        assert plan["mode"] == mode and schema.errors(plan, TEMPLATE) == [], mode
        tuple(graphlib.TopologicalSorter({s["id"]: set(s.get("depends_on", [])) for s in plan["steps"]}).static_order())
        ids = [s["id"] for s in plan["steps"]]
        assert ids == ["S%02d" % n for n in range(1, len(ids) + 1)], mode     # numbered in file order
        steps = by_skill(plan)
        assert set(steps) <= set(CATALOG) and "qa-orchestrator" not in steps, mode
        last = plan["steps"][-1]
        assert last["skill"] == "qa-reporting" and ancestors(plan, last["id"]) == set(ids[:-1]), mode
        assert kinds(last)["gate"]["profile"] == mode and kinds(last)["report"]["format"] == "md", mode
        for step in plan["steps"]:
            if {"execution", "result_set"} & set(kinds(step)):
                assert step["requires_authorization"], (mode, step["id"])     # every dynamic step names an authorization
            if step["skill"] in MAIN_LEG:
                assert MAIN_LEG[step["skill"]] in step["requires_authorization"], (mode, step["id"])
            assert set(step.get("requires_authorization", [])) <= set(vocab.ACTIVITIES), (mode, step["id"])
        assert "`%s.json` for %s" % (mode, MODES[mode]) in procedure_step(1)
        assert "`assets/plans/%s.json`" % mode in APPLICABILITY and "`assets/plans/%s.json`" % mode in SKILL_TEXT


def test_audit_template_follows_the_full_audit_graph():
    plan = template("audit")
    assert [s["skill"] for s in plan["steps"]] == [
        "qa-requirements", "qa-codebase-intelligence", "qa-test-strategy", "qa-test-execution", "qa-security", "qa-database",
        "qa-api-testing", "qa-release", "qa-performance", "qa-frontend", "qa-mobile", "qa-test-generation", "qa-mutation",
        "qa-reporting"]
    step = {s["id"]: s for s in plan["steps"]}
    depends = {i: sorted(s.get("depends_on", [])) for i, s in step.items()}
    assert depends["S01"] == depends["S02"] == [] and depends["S03"] == ["S01", "S02"]
    for i in ("S04", "S05", "S06", "S07", "S08", "S10", "S11", "S12"):
        assert depends[i] == ["S03"], i
    assert depends["S09"] == ["S04"] and depends["S13"] == ["S04", "S12"]
    assert depends["S14"] == ["S%02d" % n for n in range(1, 14)]
    assert [i for i, s in step.items() if s.get("exclusive")] == ["S09"]           # the load test runs alone
    assert kinds(step["S01"]) == {"requirement": {"kind": "requirement", "min_count": 1}}
    assert kinds(step["S02"])["artifact"]["path"] == "map/codebase-map.json"
    assert kinds(step["S02"])["artifact"]["schema"] == "codebase-map.schema.json"
    assert kinds(step["S03"]) == {"risk": {"kind": "risk", "min_count": 1}}
    assert kinds(step["S04"])["result_set"]["status_not_in"] == ["unknown"]
    for i in ("S05", "S06", "S07", "S08", "S09", "S10", "S11", "S12", "S13"):
        assert kinds(step[i])["execution"] == {"kind": "execution", "skill": step[i]["skill"], "min_count": 1}, i
    assert plan_table("The full audit plan") == {i: s["skill"] for i, s in step.items()}
    assert conditional("The full audit plan") == {step["S%02d" % n]["skill"] for n in range(6, 14)}
    held = procedure_step(5)
    assert "conditional step" in held and "`not_run`" in held and "applicability" in held


def test_release_template_holds_the_release_mandatory_set():
    plan = template("release")
    steps = by_skill(plan)
    mandatory = {"qa-requirements", "qa-codebase-intelligence", "qa-test-strategy", "qa-test-execution", "qa-regression-guard",
                 "qa-security", "qa-release", "qa-reporting"}
    conditional_skills = {"qa-api-testing", "qa-database", "qa-performance", "qa-frontend", "qa-mobile", "qa-mutation"}
    assert set(steps) == mandatory | conditional_skills and "qa-test-generation" not in steps
    execution, guard = steps["qa-test-execution"], steps["qa-regression-guard"]
    assert guard["depends_on"] == [execution["id"]]
    assert kinds(guard)["execution"]["min_count"] == 1 and kinds(guard)["result_set"]["status_not_in"] == ["unknown"]
    assert steps["qa-mutation"]["depends_on"] == [execution["id"]]
    assert steps["qa-performance"]["depends_on"] == [execution["id"]] and steps["qa-performance"]["exclusive"] is True
    assert [s["skill"] for s in plan["steps"] if s.get("exclusive")] == ["qa-performance"]
    assert plan["steps"][-1]["skill"] == "qa-reporting" and kinds(plan["steps"][-1])["gate"]["profile"] == "release"
    assert kinds(steps["qa-requirements"]) == {"requirement": {"kind": "requirement", "min_count": 1}}
    assert kinds(steps["qa-test-strategy"]) == {"risk": {"kind": "risk", "min_count": 1}}
    assert plan_table("The pre-production plan") == {s["id"]: s["skill"] for s in plan["steps"]}
    assert conditional("The pre-production plan") == conditional_skills
    held = procedure_step(5)
    assert "`release_target_not_clean`" in held and "stop" in held


def test_delegation_lists_every_template_skill():
    rows = {m.group(1): (m.group(2), m.group(3)) for m in
            re.finditer(r"^\| `(qa-[a-z-]+)` \| ([^|]+?) \| `(--role [a-z]+ --skill [a-z-]+)` \|", DELEGATION, re.M)}
    named = set()
    for mode in MODES:
        named |= set(by_skill(template(mode)))
    assert named <= set(rows), sorted(named - set(rows))
    for skill in sorted(named):
        role = catalog.parse_frontmatter((REPO / "skills" / skill / "SKILL.md").read_text(encoding="utf-8"))["metadata"]["role"]
        subagent, flags = rows[skill]
        assert flags == "--role %s --skill %s" % (role, skill), skill
        if skill in SEATS:
            assert subagent == "`%s`" % SEATS[skill], skill
        else:
            assert subagent.startswith("none: run it in your own context"), skill
    gates = DELEGATION.split("\n## Gate profile and independence\n", 1)[1]
    for mode, name in MODES.items():
        assert "`%s` for %s" % (mode, name) in gates, mode


def test_step_eight_runs_the_gate_before_any_answer():
    """L131(d): the text of f4cfeda (step 8 and its red flag) had one paid run and no static test. Step 8 runs qa-reporting
    every time before any answer about the result, through the evaluator or loaded in this context, with the mode's profile."""
    step = procedure_step(8)
    assert step.startswith("Evaluate, every time, before any answer about the result. Action: run `qa-reporting` with the gate "
                           "profile of the mode (")
    assert ("dispatch it to the evaluator when the subagents are listed; otherwise load it with the Skill tool and run it in "
            "this context, after every other step (`references/delegation.md`, Without subagents).") in step
    assert "Check: a `GATE-` ID and a rendered report exist, and the report check printed no problems." in step
    assert "Do not state a result that the evaluator's answer does not contain." in step
    assert step.endswith("No `GATE-` ID yet means the answer is not ready: run this step first.")
    profiles = step.split("gate profile of the mode (", 1)[1].split(")", 1)[0]
    assert profiles == ", ".join("`%s` for %s" % item for item in MODES.items())
    assert procedure_step(9).startswith("Answer in the shape under Outputs")
    flags = SKILL_TEXT.split("\n## Red flags\n", 1)[1].split("\n## ", 1)[0]
    assert ('| "The tests ran and I can see the result, so I will answer without the gate." | The result is the gate\'s. Run '
            "step 8 (`qa-reporting`, in this context when no evaluator subagent runs) before you answer. |") in flags.splitlines()


# --------------------------------------------------------------------------- milestone 6b (Task 10): routing and the audit answer

REPORTING_TEXT = (REPO / "skills" / "qa-reporting" / "SKILL.md").read_text(encoding="utf-8")
SHIP_RULE = ("A question whether the project can ship, go live or be relied on is a pre-production validation, whose gate is "
             "`release`, never a full audit.")
TESTS_RULE = ("A question whether the project's tests can be trusted is a full audit scoped to the tests, never `qa-mutation` "
              "alone")
NOT_A_SHIP_DECISION = "This audit verdict is a quality assessment, not a ship decision."
AUDIT_OPENING = ("- When the gate's profile is `audit`, the answer opens with the findings: before `Verdict:`, after nothing but an "
                 "integrity failure, the line `Open CRITICAL and HIGH findings:`, followed by each finding of those two "
                 "severities the gate counts as unresolved, one per line as `<FND-id> <its severity>, <its recorded "
                 "verification status>: <what goes wrong>`, or by `none recorded (<GATE-id>)`. The line right after `Verdict:` "
                 "is always this sentence: \"" + NOT_A_SHIP_DECISION + "\"")
THIN_EVIDENCE = ("- After a `READY` or `READY_WITH_CONDITIONS` of the `audit` profile, read the criteria of the gate record. When "
                 "one is `NO_EVIDENCE`, or a single finding is all that makes one `NOT_MET`, the evidence is thin, and thin "
                 "evidence is insufficient evidence, never readiness: the next line is `Evidence: insufficient for any readiness "
                 "answer: <each such criterion, by id, with its outcome> (<GATE-id>)`, and `Verdict:` still copies the gate's "
                 "word. The other profiles say it in the verdict itself: a blocking criterion with `NO_EVIDENCE` makes it "
                 "`INSUFFICIENT_EVIDENCE`.")


def item(text, start):
    """The one bullet of a section that starts with ``start``, on one line."""
    [found] = [line for line in text.split("\n") if line.startswith("- " + start)]
    return found


def test_ship_questions_route_to_the_release_profile():
    """FND-010 (S15, D-c): whether the project can ship or be relied on is a pre-production validation, judged by the release
    profile, whose criteria block; the audit profile stays advisory and never answers it."""
    assert SHIP_RULE in procedure_step(1)
    rule = item(section(APPLICABILITY, "Questions that decide the mode"), "**Ship or trust.**")
    assert "is a pre-production validation: template `assets/plans/release.json`, gate profile `release`" in rule
    assert "It is never answered from the `audit` profile, which is advisory." in rule
    assert "one that asks for both is a pre-production validation" in rule and "The question decides, not the occasion" in rule
    [row] = [line for line in section(APPLICABILITY, "Modes").split("\n") if line.startswith("| Pre-production validation |")]
    assert "go live" in row and "| `release` |" in row
    inputs = section(REPORTING_TEXT, "Inputs")
    assert ("if none is named, `release` for a question whether the project can ship, go live or be relied on, otherwise the "
            "project's configured default") in inputs
    # What the text says of the two profiles is what the policy files hold.
    audit, release = (gate_criteria(name) for name in ("audit", "release"))
    assert audit["no_unresolved_high"]["blocking"] is False and release["no_unresolved_high"]["blocking"] is True


def gate_criteria(profile):
    policy = json.loads((REPO / "shared" / "policies" / ("gate.%s.json" % profile)).read_text(encoding="utf-8"))
    return {c["id"]: c for c in policy["criteria"]}


def test_audit_closing_rule_leads_with_open_high_findings():
    """FND-010 (S15, D-c, R22): under the audit profile the closing message opens with the open CRITICAL and HIGH findings and
    says that the verdict is not a ship decision, in both skills that give that answer; the worked audit example does so."""
    for text in (SKILL_TEXT, REPORTING_TEXT):
        lines = section(text, "Outputs").split("\n")
        assert AUDIT_OPENING in lines
        assert lines.index(AUDIT_OPENING) < next(i for i, line in enumerate(lines) if line.startswith("- The closing message, "))
    assert "`Findings:` then holds the others" in section(SKILL_TEXT, "Outputs")
    template = (REPO / "skills" / "qa-reporting" / "assets" / "answer.md").read_text(encoding="utf-8").split("\n")
    places = [next(i for i, line in enumerate(template) if line.startswith(start)) for start in
              ("Integrity failure: ", "Open CRITICAL and HIGH findings: ", "Verdict: ", NOT_A_SHIP_DECISION, "Evidence: ")]
    assert places == sorted(places)
    answer = section(REPORTING_TEXT, "Example").split("```\n", 1)[1].split("\n")
    assert answer[0] == "Open CRITICAL and HIGH findings:"
    verdict = next(i for i, line in enumerate(answer) if line.startswith("Verdict: "))
    assert "profile audit)" in answer[verdict] and answer[verdict + 1] == NOT_A_SHIP_DECISION
    rated = answer[1:verdict]
    assert rated and all(re.match(r"FND-\d{3} (?:CRITICAL|HIGH), (?:suspected|probable|confirmed): \S", line) for line in rated), rated


def test_trust_in_tests_routes_to_execution_of_every_suite_before_mutation():
    """FND-011 (S9): whether the project's tests can be trusted is a planned question: every suite is run and recorded before
    any mutation measurement, and a suite nobody opened is named."""
    assert TESTS_RULE in procedure_step(1)
    rule = item(section(APPLICABILITY, "Questions that decide the mode"), "**Trust in the tests.**")
    assert "is a full audit scoped to the tests, never `qa-mutation` alone" in rule
    assert ("S04 runs every suite the project has, in every language, each as its own recorded execution, before S13 measures any "
            "of them") in rule
    assert "The answer names every suite with its `EXE-` ID, or as not run with the reason." in rule
    steps = {s["id"]: s for s in template("audit")["steps"]}                      # the step numbers the rule gives are the plan's
    assert (steps["S03"]["skill"], steps["S04"]["skill"], steps["S13"]["skill"]) == ("qa-test-strategy", "qa-test-execution",
                                                                                     "qa-mutation")
    assert "S04" in ancestors(template("audit"), "S13")
    assert "Hold S05 to S12 as descoped, with the user's question quoted as the reason" in rule
    held = {steps["S%02d" % n]["skill"] for n in range(5, 13)}
    assert not held & {"qa-test-strategy", "qa-test-execution", "qa-mutation", "qa-reporting"}


def test_thin_evidence_gives_insufficient_evidence_not_a_ready_verdict():
    """FND-013 (S10): evidence that is missing, or that rests on one optional finding, is insufficient evidence and never
    readiness. The profiles that block say so in the verdict; under the advisory audit profile the answer says so beside the
    gate's own word, which nobody rewrites."""
    gates = " ".join(DELEGATION.split("\n## Gate profile and independence\n", 1)[1].split())
    assert ("Thin evidence is insufficient evidence, never a ready verdict: evidence is thin when a criterion of the gate record "
            "is `NO_EVIDENCE`, or when a single finding, which a run may or may not have recorded, is all that makes one "
            "`NOT_MET`.") in gates
    for text in (SKILL_TEXT, REPORTING_TEXT):
        lines = section(text, "Outputs").split("\n")
        assert THIN_EVIDENCE in lines and lines.index(THIN_EVIDENCE) == lines.index(AUDIT_OPENING) + 1
    assert ("Every defect a step's answer states has its `FND-` ID in `state show findings`: ask the skill that saw it to record "
            "one that has none, so that the verdict does not turn on which findings a run happened to record.") in procedure_step(7)
    example = section(REPORTING_TEXT, "Example")
    assert "\nEvidence: insufficient for any readiness answer: performance_objectives_met NO_EVIDENCE (GATE-002)\n" in example
    # The kernel's side of the rule: a missing blocking criterion decides every profile but the advisory audit one.
    for profile in vocab.PROFILES:
        criteria = [{"id": c["id"], "blocking": c["blocking"], "outcome": "MET"} for c in gate_criteria(profile).values()]
        for c in criteria:
            if c["id"] == "suite_executed":
                c["outcome"] = "NO_EVIDENCE"
        assert gate.verdict(criteria, []) == ("READY" if profile == "audit" else "INSUFFICIENT_EVIDENCE"), profile


def test_orchestrator_records_a_plan_before_any_step():
    """FND-014 (A8-2): in every mode with a template, no step starts before `plan create` printed its PLAN- ID."""
    rule = ("No step starts before its plan is on record: in every mode with a template, `plan create` has printed a `PLAN-` ID "
            "before you load a step's skill or dispatch a subagent.")
    assert rule in procedure_step(5)
    assert "- The plan was on record before its first step started." in section(SKILL_TEXT, "Acceptance criteria").split("\n")


def test_a_step_reuses_a_finding_an_earlier_step_recorded():
    """FND-016 (S17): the hand-off gives each step the findings on record, and a step that meets one of those problems updates
    it by its ID instead of adding a second record."""
    rule = " ".join(section(DELEGATION, "Findings already on record").split())
    assert "One problem has one `FND-` ID, whichever step met it first." in rule
    assert ("it updates that finding by its ID (`finding update <FND> --json <file>`, with the new evidence listed after the "
            "evidence already there: the list you give replaces the old one) and does not add it again") in rule
    assert "A different problem in the same file is a new finding." in rule
    message = section(DELEGATION, "The dispatch message").split("```\n", 1)[1].split("\n```", 1)[0].split("\n")
    [line] = [line for line in message if line.startswith("Findings on record: ")]
    assert line.endswith("A problem one of them describes is updated by its ID, never added again.")
    assert "(`references/delegation.md`, Findings already on record)" in procedure_step(6)


def test_orchestrator_names_an_inactive_guard_reported_by_doctor():
    """FND-048, the text half: doctor says when the guard hook's interpreter does not resolve; step 2 reads it, and both
    answers carry it."""
    assert "`guard_hook`" in procedure_step(2) and "`resolves` false" in procedure_step(2)
    rule = item(section(SKILL_TEXT, "Outputs"), "When `doctor` printed `guard_hook` with `resolves` false, ")
    assert "both answers, the first and the closing one, carry the line `Command guard: inactive: <doctor's note, as printed>`" in rule
