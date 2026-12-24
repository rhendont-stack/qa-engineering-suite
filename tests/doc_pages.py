"""How the tests of the public pages read Markdown: code blocks, sections by their GitHub anchor, table rows and links."""
from __future__ import annotations

import re
from typing import Dict, List, NamedTuple, Optional

FENCE = re.compile(r"^```(\S*)\s*$")
HEADING = re.compile(r"^(#{1,6}) +(.+?)\s*$")
NOT_RUN = re.compile(r"^<!-- not run here: (.*\S) -->$")
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")


class Block(NamedTuple):
    line: int                    # of the opening fence, from 1
    language: str
    code: str
    not_run: Optional[str]       # the reason in the comment right above the fence, or None


def blocks(text: str) -> List[Block]:
    """The fenced code blocks, in order. An unclosed fence is an error."""
    found, start, language, body, before = [], 0, "", [], ""
    for number, line in enumerate(text.splitlines(), 1):
        fence = FENCE.match(line)
        if start:
            if fence and not fence.group(1):
                reason = NOT_RUN.match(before)
                found.append(Block(start, language, "\n".join(body) + "\n", reason.group(1) if reason else None))
                start, before = 0, ""
            else:
                body.append(line)
        elif fence:
            start, language, body = number, fence.group(1), []
        else:
            before = line.strip()
    assert not start, "the code block at line %d is not closed" % start
    return found


def prose(text: str) -> str:
    """The text with its fenced code blocks blanked, so that a ``#`` or a ``|`` in one is no heading and no table."""
    kept, inside = [], False
    for line in text.splitlines():
        fence = FENCE.match(line)
        kept.append("" if inside or fence else line)
        inside = inside != bool(fence)
    return "\n".join(kept)


def slug(heading: str) -> str:
    """GitHub's anchor for a heading: lower case, no punctuation but ``-`` and ``_``, each space a hyphen."""
    text = LINK.sub(r"\1", heading).replace("`", "").replace("*", "").lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def sections(text: str) -> Dict[str, str]:
    """Each section's own text by its anchor, code blocks included: from its heading to the next heading of any level."""
    found, name = {}, None
    for line, outside in zip(text.splitlines(), prose(text).split("\n")):
        heading = HEADING.match(outside)
        if heading:
            name = slug(heading.group(2))
            assert name not in found, "two headings give the anchor #%s" % name
            found[name] = ""
        elif name is not None:
            found[name] += line + "\n"
    return found


def cells(line: str) -> List[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def tables(text: str) -> List[Dict]:
    """The tables: their column names, their rows as lists of cells, and the paragraph right above them."""
    found, lead = [], ""
    for paragraph in re.split(r"\n\s*\n", prose(text)):
        lines = [line for line in paragraph.splitlines() if line.strip()]
        if len(lines) > 2 and all(line.startswith("|") for line in lines) and set(lines[1]) <= set("|-: "):
            found.append({"head": cells(lines[0]), "rows": [cells(line) for line in lines[2:]], "lead": lead})
        elif lines:
            lead = " ".join(lines)
    return found
