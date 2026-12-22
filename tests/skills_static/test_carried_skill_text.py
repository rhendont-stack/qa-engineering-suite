"""Skill text the 5b carry-overs changed: the suite's own static scans are called through ``qa script run``, so each is a
recorded execution, with its skill's role and name, and never a direct, unrecorded run of the script; and qa-frontend's
browser leg attaches its screenshots, compares them with the user's baselines and never accepts one unasked."""
from __future__ import annotations

import json
import re

from helpers import REPO

SKILLS = REPO / "skills"
POLICY = json.loads((REPO / "shared" / "policies" / "static-scripts.json").read_text(encoding="utf-8"))
OWNER = {entry["name"]: entry["skill"] for entry in POLICY["scripts"]}
NAMES = "|".join(re.escape(name) for name in sorted(OWNER))
# python3 [-flags] <anything>scripts/<one of them>: the script run on its own (a container leg's /work/.qa-input/ copy is not)
DIRECT = re.compile(r"python3?\s+(?:-\S+\s+)*\S*scripts/(%s)" % NAMES)
# `wcag_table.py --suspected ...`: a call written from the script's name, as a shorthand of a direct call
SHORTHAND = re.compile(r"`(%s) " % NAMES)
LAUNCHER_CALL = re.compile(r"python3 <skill-dir>/scripts/qa\.py [^`\n]*?script run")
SCRIPT_RUN = re.compile(r"python3 <skill-dir>/scripts/qa\.py --role (\w+) --skill ([\w-]+) script run (\S+)(?: --report \S+| --status-only)* --(?=[\s`])")  # --report: a scan whose SARIF the kernel reads (FND-038)
ROLE = re.compile(r"^  role: (\S+)$", re.M)


def skill_text(skill_dir):
    return [skill_dir / "SKILL.md"] + sorted((skill_dir / "references").glob("*.md"))


def test_scan_scripts_are_called_through_script_run():
    problems, called = [], set()
    for skill_dir in sorted(p for p in SKILLS.iterdir() if (p / "SKILL.md").is_file()):
        skill = skill_dir.name
        role = ROLE.search((skill_dir / "SKILL.md").read_text(encoding="utf-8")).group(1)
        for path in skill_text(skill_dir):
            where = path.relative_to(REPO).as_posix()
            text = path.read_text(encoding="utf-8")
            problems += ["%s: direct call of %s" % (where, m.group(1)) for m in DIRECT.finditer(text)]
            problems += ["%s: shorthand call of %s" % (where, m.group(1)) for m in SHORTHAND.finditer(text)]
            runs = list(SCRIPT_RUN.finditer(text))
            if len(runs) != len(LAUNCHER_CALL.findall(text)):
                problems.append("%s: a script run call not in the form `script run NAME -- ARGS`" % where)
            for m in runs:
                if (m.group(1), m.group(2), OWNER.get(m.group(3))) != (role, skill, skill):
                    problems.append("%s: %s" % (where, m.group(0)))
                called.add((skill, m.group(3)))
    assert problems == []
    assert called == {(skill, name) for name, skill in OWNER.items()}


FRONTEND = SKILLS / "qa-frontend"
SHOT_DIR = ".qa-input/frontend/shots"
APPROVED = '--approval "<the user\'s sentence>"'
ACCEPT = "baseline accept <name> --execution <EXE> --attachment <id> " + APPROVED
COMPARE = "baseline compare <name> --execution <EXE> --attachment <id>"


def test_frontend_attaches_screenshots_and_never_accepts_a_baseline_unasked():
    """The browser checks leg stores its screenshots as attachments of the run; each one with a baseline of its name is
    compared, a changed one becomes a suspected finding for the user to review, and a baseline is accepted only with the
    user's own words: every accept the text writes carries them, and no step of the procedure accepts one on its own."""
    tools = (FRONTEND / "references" / "tools.md").read_text(encoding="utf-8")
    legs = dict((m.group(1), m.group(2)) for m in re.finditer(r"^```qa-leg (\S+)[^\n]*\n(.*?)\n```$", tools, re.M | re.S))
    assert [name for name, line in legs.items() if "--attach" in line] == ["frontend-checks"]
    checks = legs["frontend-checks"]
    assert " --attach %s " % SHOT_DIR in checks and " QA_SHOT_DIR=/work/%s " % SHOT_DIR in checks, checks
    spec = (FRONTEND / "assets" / "checks.spec.mjs").read_text(encoding="utf-8")
    assert "process.env.QA_SHOT_DIR" in spec and "flag: 'wx'" in spec
    skill = (FRONTEND / "SKILL.md").read_text(encoding="utf-8")
    rules = skill.split("\n## Safety rules\n", 1)[1].split("\n## ", 1)[0]
    procedure = skill.split("\n## Procedure\n", 1)[1].split("\n## ", 1)[0]
    assert "A baseline is accepted only with the user's own words" in rules and ACCEPT in rules
    assert COMPARE in procedure and "`changed`: a `suspected` finding for the user to review" in procedure
    assert "baseline accept" not in procedure and "never accept one unasked" in procedure
    text = "\n".join(path.read_text(encoding="utf-8") for path in skill_text(FRONTEND))
    accepting = [line for line in text.splitlines() if "baseline accept" in line]
    assert accepting and all(APPROVED in line or "safety rule 9" in line for line in accepting), accepting
    for skill_dir in sorted(p for p in SKILLS.iterdir() if (p / "SKILL.md").is_file() and p.name != "qa-frontend"):
        assert not [path.name for path in skill_text(skill_dir) if "baseline accept" in path.read_text(encoding="utf-8")], skill_dir


KERNEL_QA = REPO / "shared" / "kernel" / "qa"
CI_TEXT = SKILLS / "qa-release" / "references" / "ci-reexecution.md"
# The reasons `ci generate` (ci.py ``_skip_reason``, ``_request_reason``) gives a container run it does not re-run, and
# the db-ephemeral run its ci environment cannot confine (deviation 120).
CONTAINER_SKIPS = ("engine_not_on_runner", "request_not_reproducible", "redacted", "activity_not_confined")


def units(path):
    """The text's sentences, with each list item and each table row (one unit: a row says one rule) on its own."""
    found = []
    for line in re.split(r"\n(?=\s*(?:[-|]|\d+\.)\s)", path.read_text(encoding="utf-8")):
        line = " ".join(line.split())
        found += [line] if line.startswith("|") else re.split(r"(?<=[.:])\s+(?=[A-Z0-9`])", line)
    return found


def sentences_with(path, word):
    return [s for s in units(path) if word in s]


def test_ci_text_re_runs_pinned_container_runs_and_reads_remote_pinned():
    """``ci generate`` re-runs a container run whose images are pinned by digest and that ran on the local docker engine
    (``848e7c1``), and skips any other with a reason the code gives; an imported bundle's comparison carries
    ``remote_pinned`` beside ``matching``, and the text reads both (an unmeasured edit, deviation 58 precedent)."""
    ci_source = (KERNEL_QA / "ci.py").read_text(encoding="utf-8")
    bundle_source = (KERNEL_QA / "bundle.py").read_text(encoding="utf-8")
    text = " ".join(CI_TEXT.read_text(encoding="utf-8").split())
    assert "host run (not `--container`)" not in text
    for reason in CONTAINER_SKIPS:
        assert '"%s"' % reason in ci_source, reason
        assert "`%s`" % reason in text, reason
    [route] = sentences_with(CI_TEXT, "`engine_not_on_runner`")
    assert "pinned by digest" in route and "local docker engine" in route, route
    assert '"remote_pinned"' in bundle_source and '"matching"' in bundle_source
    [reading] = sentences_with(CI_TEXT, "`remote_pinned`")
    assert "`matching`" in reading and "ingest bundle" in text, reading


def test_a_bundle_with_unredacted_attachments_is_said_before_it_is_shared():
    """``report bundle`` says how many attachments it carries unredacted (deviation 112); qa-reporting, which runs it, and
    qa-release's CI job text, whose job uploads the bundle with any screenshots its re-runs attach, tell the user so before
    the bundle is shared (an unmeasured edit, deviation 58 precedent)."""
    assert '"attachments_unredacted"' in (KERNEL_QA / "bundle.py").read_text(encoding="utf-8")
    for path in (SKILLS / "qa-reporting" / "SKILL.md", CI_TEXT):
        said = sentences_with(path, "`attachments_unredacted`")
        assert said and all("before" in s and "shar" in s for s in said), (path.name, said)


# --------------------------------------------------------------------------- milestone 6b (Task 8)

PLACEHOLDER = re.compile(r'"location": "<(path[^">]*)>"')   # a path in the project; a requirements document's file is not code


def test_location_symbol_form_is_documented_and_used_by_the_skills():
    """6a-L102: every finding template whose ``refs.location`` is a placeholder offers the ``path::symbol`` form for a
    finding in code, and never a line number."""
    seen = []
    for skill_dir in sorted(p for p in SKILLS.iterdir() if (p / "SKILL.md").is_file()):
        for path in skill_text(skill_dir):
            for found in PLACEHOLDER.finditer(path.read_text(encoding="utf-8")):
                seen.append(path.relative_to(REPO).as_posix())
                assert "path::symbol" in found.group(1) and "no line number" in found.group(1), (path, found.group(0))
    assert len(seen) >= 5, seen


HOST_SCANS = {"qa-frontend": ("static_ui_scan.py",), "qa-mobile": ("mobile_static.py",),
              "qa-release": ("workflow_scan.py", "release_check.py")}
HOST_SCAN_RUN = re.compile(r"script run (?P<opts>(?:--\S+ \S+ |--status-only )*)(?P<name>\S+) (?P<more>(?:--\S+ \S+ |--status-only )*)"
                           r"-- (?P<args>[^`]*)`")


def test_host_scanner_legs_declare_a_status_only_report_and_stay_record_first():
    """R26: the host leg of each skill's own scanner declares the SARIF it writes as a status-only report, so a scan with
    results is `failed` and the kernel ingests none of it; the agent's `finding add` stays the record, with no
    `key_attributes`, and the container leg's results stay sightings of it."""
    for skill, names in HOST_SCANS.items():
        texts = {path: path.read_text(encoding="utf-8") for path in skill_text(SKILLS / skill)}
        scans = []
        for path, text in texts.items():
            for m in HOST_SCAN_RUN.finditer(text):
                if m.group("name") not in names or "--copy-to-work" in m.group("args") or m.group("args") == "<arguments>":
                    continue
                scans.append(m.group("name"))
                options = m.group("opts") + m.group("more")
                out = re.search(r"--out (\S+)", m.group("args"))
                assert "--status-only" in options and out, (path, m.group(0))
                assert "--report sarif:%s " % out.group(1) in options, (path, m.group(0))
        assert set(scans) == set(names), (skill, scans)
        whole = "\n".join(texts.values())
        assert "no `key_attributes`" in whole and "new sightings of your findings" in whole, skill
        assert "--status-only" in texts[SKILLS / skill / "references" / "tools.md"], skill
