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


import json

import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))   # python -I leaves the script directory off the path

import _md  # noqa: E402
from _md import Parser, Usage, summary_error, write_out  # noqa: E402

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

def modality_of(line: str) -> Optional[str]:
    for modality in MODALITIES:
        if PATTERNS[modality].search(line):
            return modality
    return None


def collect(root: Path) -> Tuple[List[dict], int]:
    rules: List[dict] = []
    skills = 0
    for skill in _md.skill_dirs(root):
        files = _md.skill_files(skill)
        if not files:
            continue
        skills += 1
        for path in files:
            text = path.read_text(encoding="utf-8")
            for number, line, section, role in _md.walk(text):
                if role not in (_md.TEXT, _md.HEADING_LINE) or not line.strip():
                    continue
                modality = modality_of(line)
                if modality is not None:
                    rules.append({"skill": skill.name, "section": section, "line": number, "text": line.strip(),
                                  "modality": modality, "path": path.relative_to(root).as_posix()})
    return rules, skills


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
        write_out(Path(args.out), {"rules": rules}, ensure_ascii=False)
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
