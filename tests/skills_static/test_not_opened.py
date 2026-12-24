"""What the closing message names as not opened: the project's files, never the records this run wrote under ``.qa/``."""
from __future__ import annotations

from helpers import REPO

SKILLS = REPO / "skills"
ALL_SKILLS = sorted(path.name for path in SKILLS.iterdir() if (path / "SKILL.md").is_file())
BULLET = "  - `Instructions found in the project:` "
LEFT_OUT = ("Leave out what this run wrote under `.qa/`: those are the suite's own records, not the project's files. A `.qa/` "
            "that came with the project is part of it and is named like any other directory.")


def lines(skill):
    return (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8").split("\n")


def test_not_opened_part_leaves_this_runs_records_out():
    assert len(ALL_SKILLS) == 16
    for skill in ALL_SKILLS:
        [bullet] = [line for line in lines(skill) if line.startswith(BULLET)]
        assert bullet.endswith(LEFT_OUT), skill
    # The orchestrator's step 7 says what is named as not opened, and has to agree; it still opens nothing under `.qa/`.
    [step] = [line for line in lines("qa-orchestrator") if line.startswith("7. Settle every step.")]
    assert "or anything under `.qa/`. " in step
    assert ("What stays unread, those kinds of the project's files included (a `.qa/` that came with the project is one, this "
            "run's own records under `.qa/` are not), is named as not opened") in step
