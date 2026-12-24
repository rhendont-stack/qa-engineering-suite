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
             "`blocked` when the project is untrusted.")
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
