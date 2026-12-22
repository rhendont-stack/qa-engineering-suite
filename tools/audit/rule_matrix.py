"""Lists the rule lines of every skill with their place and modality, for an audit of the instructions.

Usage: python3 -I tools/audit/rule_matrix.py --skills DIR --out FILE

``DIR`` holds one folder per skill. Every ``SKILL.md`` and every ``references/*.md`` in each folder is read. A line is a rule when
it holds a word of the closed lists in ``MODAL_WORDS`` (whole word, case-insensitive). The file is Markdown: the leading
front matter and every fenced code block (backticks or tildes) are skipped, so an example inside a fence is never a rule.
A line maps to exactly one modality, the strongest present, in this order: ``never``, ``must``, ``should``, ``may``.
The section of a rule is the text of the nearest preceding Markdown heading ("" before the first heading); ``line`` is
1-based in the file.

``FILE`` is written as ``{"rules": [{"skill", "section", "line", "text", "modality"}...]}`` ordered by skill, file and line. ``path``
(relative to ``DIR``) is added to each rule so that two files of one skill can be told apart.
Stdout: one compact JSON summary ``{"ok": true, "rules": N, "skills": N, "by_modality": {...}, "out": FILE}``.

Exit 0 ok, 2 usage or a missing input, 3 refused (the output path is a link or a directory), 4 internal error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

# Strongest first. English words are the suite's own register; the Spanish words are there because the suite answers in the
# user's language and its documents quote requirement text in Spanish. Plain "can" and "could" are left out on purpose:
# they describe ability far more often than they give a rule.
MODALITIES: Tuple[str, ...] = ("never", "must", "should", "may")
MODAL_WORDS: Dict[str, Tuple[str, ...]] = {
    "never": ("never", "do not", "don't", "must not", "shall not", "may not", "forbidden", "prohibited",
              "nunca", "jamás", "no debe", "no deben", "no debes", "prohibido", "prohibida"),
    "must": ("must", "shall", "always", "required", "mandatory",
             "debe", "deben", "debes", "siempre", "obligatorio", "obligatoria"),
    "should": ("should", "ought to", "recommended",
               "debería", "deberían", "deberías", "recomendado", "recomendada", "se recomienda"),
    "may": ("may", "optional", "optionally",
            "puede", "pueden", "puedes", "podrá", "opcional", "opcionalmente"),
}


def _compile() -> Dict[str, "re.Pattern[str]"]:
    out = {}
    for modality, words in MODAL_WORDS.items():
        alternatives = "|".join(re.escape(w).replace("\\ ", r"\s+").replace("'", "['’]") for w in words)
        out[modality] = re.compile(r"(?<!\w)(?:%s)(?!\w)" % alternatives, re.IGNORECASE)
    return out


PATTERNS = _compile()
HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


class Usage(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> "None":
        raise Usage(message)


def summary_error(code: str, message: str) -> str:
    return json.dumps({"ok": False, "error": {"code": code, "message": message}}, sort_keys=True)


def markdown_lines(text: str) -> Iterator[Tuple[int, str, str, bool]]:
    """(line number, line, section, in_code) for every line after the front matter; headings are not code."""
    lines = text.splitlines()
    start = 0
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                start = index + 1
                break
    section = ""
    fence: Optional[str] = None
    for number in range(start, len(lines)):
        line = lines[number]
        match = FENCE.match(line)
        if fence is not None:
            closes = match is not None and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) \
                and not line.strip().strip(fence[0])
            yield number + 1, line, section, True
            if closes:
                fence = None
            continue
        if match is not None:
            fence = match.group(1)
            yield number + 1, line, section, True
            continue
        heading = HEADING.match(line)
        if heading is not None:
            section = heading.group(1).strip()
        yield number + 1, line, section, False


def modality_of(line: str) -> Optional[str]:
    for modality in MODALITIES:
        if PATTERNS[modality].search(line):
            return modality
    return None


def skill_files(skill: Path) -> List[Path]:
    found = [skill / "SKILL.md"] if (skill / "SKILL.md").is_file() else []
    references = skill / "references"
    if references.is_dir():
        found.extend(sorted(p for p in references.glob("*.md") if p.is_file()))
    return found


def collect(root: Path) -> Tuple[List[dict], int]:
    rules: List[dict] = []
    skills = 0
    for skill in sorted(p for p in root.iterdir() if p.is_dir()):
        files = skill_files(skill)
        if not files:
            continue
        skills += 1
        for path in files:
            text = path.read_text(encoding="utf-8")
            for number, line, section, in_code in markdown_lines(text):
                if in_code or not line.strip():
                    continue
                modality = modality_of(line)
                if modality is not None:
                    rules.append({"skill": skill.name, "section": section, "line": number, "text": line.strip(),
                                  "modality": modality, "path": path.relative_to(root).as_posix()})
    return rules, skills


def write_out(out: Path, doc: dict) -> None:
    if out.is_symlink() or out.is_dir():
        raise PermissionError("the output path is a link or a directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(out))


def main(argv: List[str]) -> int:
    parser = Parser(prog="rule_matrix.py", add_help=False)
    parser.add_argument("--skills", required=True)
    parser.add_argument("--out", required=True)
    try:
        args = parser.parse_args(argv)
        root = Path(args.skills)
        if not root.is_dir():
            raise Usage("--skills is not a directory")
        rules, skills = collect(root)
    except Usage as exc:
        print(summary_error("usage", str(exc)))
        return 2
    except (OSError, UnicodeDecodeError) as exc:
        print(summary_error("input_unreadable", type(exc).__name__))
        return 2
    try:
        write_out(Path(args.out), {"rules": rules})
    except PermissionError as exc:
        print(summary_error("refused", str(exc)))
        return 3
    except OSError as exc:
        print(summary_error("internal", type(exc).__name__))
        return 4
    counts = {m: sum(1 for r in rules if r["modality"] == m) for m in MODALITIES}
    print(json.dumps({"ok": True, "rules": len(rules), "skills": skills, "by_modality": counts, "out": args.out}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
