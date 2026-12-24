"""Who records ``project.trust``, and from which words: the six skills that may record it on their own never do so against
the user's words, and in a plan only the coordinator sets it."""
from __future__ import annotations

import pytest

from helpers import REPO

SKILLS = REPO / "skills"
SIX = ("qa-api-testing", "qa-database", "qa-mutation", "qa-regression-guard", "qa-test-execution", "qa-test-generation")
COMMAND = "config set project.trust"   # the command that sets trust; naming the setting is not setting it
NEVER = ("Never record trust from words that deny it, that doubt where the code comes from, or that allow only a container: "
         "leave the project `untrusted`, use a container run or report `blocked`, and say which words decided it.")
IN_A_PLAN = ("In a plan only the coordinator sets `project.trust`. A step's skill reads it, never changes it, and reports "
             "`blocked` for a run that is refused because the project is untrusted.")
IN_THE_MESSAGE = ("`project.trust` is the coordinator's to set: never change it, and if a run is refused because the project "
                  "is untrusted, report `blocked`.")


def rule_that_gives_the_command(skill):
    """The one line that states the rule with the command: a numbered safety rule, or test generation's ``Trust:`` bullet."""
    text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
    if skill == "qa-test-generation":
        lines = [line for line in text.split("\n") if line.startswith("- Trust: ")]
    else:
        lines = text.split("\n## Safety rules\n", 1)[1].split("\n## ", 1)[0].split("\n")
    [rule] = [line for line in lines if COMMAND in line]
    return rule


@pytest.mark.parametrize("skill", SIX)
def test_six_skills_never_record_trust_from_words_that_deny_it(skill):
    assert NEVER in rule_that_gives_the_command(skill)


def test_only_the_orchestrator_sets_trust_in_a_plan():
    text = (SKILLS / "qa-orchestrator" / "references" / "delegation.md").read_text(encoding="utf-8")
    before, message = text.split("\n## The dispatch message\n", 1)
    assert IN_A_PLAN in before
    # A subagent sees only the message, so the message carries the short form.
    [line] = [x for x in message.split("```\n", 1)[1].split("\n```", 1)[0].split("\n") if x.startswith("Recorded by the user: ")]
    assert line.endswith(IN_THE_MESSAGE)


def test_no_other_skill_sets_trust():
    setters = {path.name for path in SKILLS.iterdir() if (path / "SKILL.md").is_file()
               and any(COMMAND in doc.read_text(encoding="utf-8")
                       for doc in [path / "SKILL.md"] + sorted((path / "references").glob("*.md")))}
    assert setters == set(SIX) | {"qa-orchestrator"}


# The steps and rows around the rule, which have to send an agent the same way it does.
AGREEING = [
    ("qa-api-testing", "- Required: the user's approval", "Without it, and unless safety rule 7 gives a container run, the inventory is the only output."),
    ("qa-api-testing", "1. Prepare", "If its words deny trust or allow only a container, safety rule 7 decides. With no approval, "
                                     "build the inventory only (step 2) and ask."),
    ("qa-database", "4. Roundtrip", "approve running the project's code here (safety rule 5)."),
    ("qa-regression-guard", "| `blocked` / `not_authorized` |", "so without trust there is no base run: report `blocked`. |"),
    ("qa-test-execution", "- If you did not run anything", "If you did not run anything (and safety rule 6 did not stop the run),"),
    ("qa-test-generation", "| `project.trust` is `untrusted`", "and the user did not approve a run, or the `Trust:` rule (Tools) "
                                                             "forbids recording it |"),
    ("qa-test-generation", "| `project.trust` is `untrusted`", "as `unproven` (no run approved), or `blocked` with the words that "
                                                             "decided it, and ask for the approval. |"),
    ("qa-test-execution", "- The status word", "where safety rule 6 stopped the run and there is no execution, it is `blocked`."),
    ("qa-test-execution", "- When you were given a list of suites",
     "a suite that did not run has `Status: not_run` (`blocked` where safety rule 6 stopped it) and the reason."),
    ("qa-test-execution", "- Every suite of a list", "has its own `EXE-` ID, or `not_run` or `blocked` with the reason."),
]


@pytest.mark.parametrize("skill, start, words", AGREEING, ids=["%s %s %d" % (s, b, n) for n, (s, b, _) in enumerate(AGREEING)])
def test_the_steps_around_the_rule_agree_with_it(skill, start, words):
    lines = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8").split("\n")
    [line] = [x for x in lines if x.startswith(start)]
    assert words in line
