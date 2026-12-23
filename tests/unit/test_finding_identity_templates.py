"""The finding templates of the skills, recorded through the kernel: two defects of one file are two findings.

The kernel's identity of a finding is its category, rule, component, location and ``key_attributes``; on a match it keeps the
old record's text and drops the new one's. A template that leaves the distinguishing part out loses the second defect
(FND-018, FND-071 and FND-017; 6b Task 10, fix round 1)."""
from __future__ import annotations

import json
import re

import pytest

from helpers import REPO, WRITE_SARIF, base
from qa import execution, findings, state

SKILLS = REPO / "skills"
IDENTITY = re.compile(r'"refs": \{"rule": "manual", "location": "[^"]*"\}, "key_attributes": \{[^{}]*\}')


def text(*parts):
    return SKILLS.joinpath(*parts).read_text(encoding="utf-8")


def filled(template, **values):
    """``template`` (JSON text) with each named ``<placeholder>`` replaced; one left over fails the test."""
    for name, value in values.items():
        assert "<%s>" % name in template, name
        template = template.replace("<%s>" % name, value)
    assert not re.search(r"<[^>]*>", template), template
    return json.loads(template)


def recorded(ws, actor, records):
    """The ``created`` answer of each ``finding add``, and how many findings the state then holds."""
    created = [findings.add(ws, actor, record)[1] for record in records]
    return created, len(state.load(ws)["findings"])


@pytest.mark.parametrize("skill", ["qa-requirements", "qa-test-strategy"])
def test_two_defects_seen_in_one_file_are_two_findings(ws, actor, skill):
    [identity] = IDENTITY.findall(text(skill, "SKILL.md"))

    def defect(symbol, what, title):
        return base(category="functional", severity_rationale={"anchor": "FUNC-M1", "modifiers": []}, title=title,
                    component={"path": "app/a.py"}, **filled("{%s}" % identity, file="app/a.py", symbol=symbol, defect=what))

    created, held = recorded(ws, actor, [defect("renew", "standing not checked", "one"), defect("close", "fee not charged", "two"),
                                         defect("renew", "limit off by one", "three"), defect("renew", "standing not checked", "again")])
    assert (created, held) == ([True, True, True, False], 3)
    assert "`created: false`" in text(skill, "SKILL.md")


def test_two_sdk_levels_of_one_file_are_two_findings(ws, actor):
    triage = text("qa-mobile", "references", "triage.md")
    template = json.loads(triage.split("```json\n", 1)[1].split("\n```", 1)[0])
    [key] = set(re.findall(r'`"key_attributes": (\{"setting": "<setting>"\})`', triage))

    def reading(setting):
        return dict(template, component={"path": "app/build.gradle"}, key_attributes=filled(key, setting=setting),
                    refs={"rule": "static-review", "location": "app/build.gradle"})

    created, held = recorded(ws, actor, [reading("minSdk"), reading("targetSdk"), reading("signingConfig"), reading("minSdk")])
    assert (created, held) == ([True, True, True, False], 3)
    assert "`created: false`" in triage
    assert '`{"setting": "<setting>"}`' in text("qa-mobile", "SKILL.md")


def test_two_non_atomic_operations_of_one_file_are_two_findings(ws, actor):
    checks = text("qa-database", "references", "integrity-checks.md")
    template = checks.split("```json\n", 1)[1].split("\n```", 1)[0]
    rule = "For `non-atomic-write` and `lost-update`, `refs.location` is always `path::symbol`"
    assert rule in " ".join(checks.split()) and "`created: false`" in checks
    assert '"location": "<path, or path::symbol for a finding in code; no line number>"' in template

    def operation(symbol):
        return base(category="data-integrity", severity_rationale={"anchor": "FUNC-H2", "modifiers": []},
                    component={"path": "app/store.py"}, refs={"rule": "non-atomic-write", "location": "app/store.py::" + symbol},
                    key_attributes={"rule": "non-atomic-write", "table": "loans", "column": ""})

    assert recorded(ws, actor, [operation("lend"), operation("give_back"), operation("lend")]) == ([True, True, False], 2)


CATEGORY = {"qa-frontend": "accessibility", "qa-release": "pipeline"}


@pytest.mark.parametrize("skill", sorted(CATEGORY))
def test_two_problems_read_in_one_file_are_two_findings_and_a_scan_rule_still_matches(trusted, actor, py, skill):
    """T10-B: two `static-review` problems of one file are two findings, by the key the text gives. A finding for a rule of the
    skill's own scan keeps no key, so the container leg's later result for it is a sighting and not a second finding (R27)."""
    triage = text(skill, "references", "triage.md")
    template = json.loads(triage.split("```json\n", 1)[1].split("\n```", 1)[0])
    assert "key_attributes" not in template and template["refs"]["rule"] != "static-review"
    [key] = set(re.findall(r'`"key_attributes": (\{"defect": "<defect>"\})`', triage))

    def read(defect):
        return dict(template, key_attributes=filled(key, defect=defect),
                    refs={"rule": "static-review", "location": template["refs"]["location"]})

    created, held = recorded(trusted, actor, [read("no focus style"), read("low contrast"), read("no focus style"), template])
    assert (created, held) == ([True, True, False, True], 3)
    rule, place = template["refs"]["rule"], template["refs"]["location"]
    code = WRITE_SARIF.replace("'R1'", repr(rule)).replace("'a.py'", repr(place))
    assert code.count(repr(rule)) == 2 and repr(place) in code
    leg = execution.execute(trusted, actor, execution.RunRequest(command=py.argv(code, "{evidence}/r.sarif"), category=CATEGORY[skill],
                                                                 reports=(("sarif", "{evidence}/r.sarif"),)))
    assert (leg["status"], leg["findings"]) == ("failed", {"opened": 0, "updated": 1}), leg  # the scanner's own result, read by the kernel
    assert len(state.load(trusted)["findings"]) == 3
    assert "`created: false`" in triage
    [step] = [line for line in text(skill, "SKILL.md").split("\n") if re.match(r"\d+\. Findings, before any container run\.", line)]
    assert "no `key_attributes` for a rule" in step and '`{"defect": "<defect>"}` for a `static-review` finding' in step


def test_one_page_changed_at_two_viewports_is_two_findings(ws, actor):
    """T10-B, fix round 1: a `changed` screenshot is a finding of its page and viewport, by the screenshot's name, which holds both.
    The same difference seen again at the same viewport matches the finding already on record."""
    triage = text("qa-frontend", "references", "triage.md")
    template = json.loads(triage.split("```json\n", 1)[1].split("\n```", 1)[0])
    [bullet] = [line for line in triage.split("\n") if line.startswith("- Baseline comparisons ")]
    [key] = re.findall(r'`"key_attributes": (\{"screenshot": "<name>"\})`', bullet)
    assert "`created: false`" in bullet

    def changed(name):
        return dict(template, category="usability", severity_rationale={"anchor": "FUNC-I1", "modifiers": []},
                    key_attributes=filled(key, name=name), refs={"rule": "visual-baseline", "location": template["refs"]["location"]})

    created, held = recorded(ws, actor, [changed("team-mobile"), changed("team-desktop"), changed("team-mobile")])
    assert (created, held) == ([True, True, False], 2)
    spec = text("qa-frontend", "assets", "checks.spec.mjs")
    assert "`${shotName(path, info.project.name)}.png`" in spec    # the name a screenshot gets: page, then viewport project
