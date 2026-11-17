"""Skill text the 5b carry-overs changed: the suite's own static scans are called through ``qa script run``, so each is a
recorded execution, with its skill's role and name, and never a direct, unrecorded run of the script."""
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
SCRIPT_RUN = re.compile(r"python3 <skill-dir>/scripts/qa\.py --role (\w+) --skill ([\w-]+) script run (\S+) --(?=[\s`])")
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
