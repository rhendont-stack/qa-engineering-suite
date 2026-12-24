"""Structural checks (L0) for every skill under ``skills/`` and every agent under ``agents/``.

Usage: python3 -I tools/validate_skills.py [root]      (root defaults to the current directory)

Per skill: the frontmatter uses block style and only the fields of the Agent Skills specification, ``name`` equals the
directory name, ``description`` is one line of at most 300 characters, every ``metadata`` value is a string,
``metadata.maturity`` is ``experimental``, ``held-back`` or ``stable``, ``SKILL.md`` has at most 500 lines and the twelve body
sections in order, every relative link resolves to a file inside the skill, and no file is empty. No text
under ``skills/`` or ``agents/`` cites a ``§`` section number; of the vendored kernel only its policies are held to that, because
their reasons are shown to people.

In a skill's Markdown and in the agents (not in ``evals/``): no raw git command is named (``GIT_COMMANDS``; the skills read git
through ``git_read.py``), on one line or wrapped over two, and no variable of one host is used. In a skill's Markdown, every
``references/``, ``scripts/`` or ``assets/`` path that is named exists in the skill, also with ``./`` before it, inside emphasis, and
for each name of a brace list (``{a,b}``). A path that goes on with a ``<placeholder>``, a ``{placeholder}`` or a ``*`` is not read.
Every file in those three folders is named by ``SKILL.md`` or by a file that it names, by its path, its folder (below the three),
its file name or, for a module, an import.

In the frontmatter of every skill and every agent, no plain (unquoted) value holds ``": "`` or ``" #"``, which strict YAML
reads as a nested mapping or a comment, and every double-quoted value keeps to the form the kernel decodes (``\\"`` and
``\\\\`` as its only escapes, one closing quote at the end).

The frontmatter is read with ``qa.catalog.parse_frontmatter``, the parser the kernel itself uses, so this check and the
runtime cannot disagree about what a field holds. That parser ignores what it does not understand, so this script also
reports every frontmatter line it would ignore.

Prints one line per problem, ``<path>: <kind>: <detail>``, sorted, then a count. Exit 1 on any problem. With no skills it
says so and exits 0.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple

# ``-I`` ignores PYTHONPATH: use the kernel of the repository this script belongs to, whichever root it checks.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared" / "kernel"))

from qa import catalog  # noqa: E402

ALLOWED_FIELDS = ("name", "description", "license", "compatibility", "metadata", "allowed-tools")
REQUIRED_METADATA = ("suite", "suite-version", "maturity", "role", "consumes", "produces")
MATURITY = ("experimental", "held-back", "stable")
SECTIONS = ("Mission", "Boundaries", "Inputs", "Tools", "Safety rules", "Procedure", "Outputs", "Acceptance criteria",
            "When things go wrong", "Red flags", "References", "Example")
MAX_DESCRIPTION = 300
MAX_COMPATIBILITY = 500
MAX_LINES = 500
SECTION_SIGN = "§"
# A YAML scalar that is not a string when written bare.
NON_STRING = re.compile(r"(-?\d+(\.\d+)?([eE][-+]?\d+)?|0x[0-9a-fA-F]+|true|false|yes|no|on|off|null|~)", re.I)
# Written by tools/vendor_kernel.py, like the kernel beside it, whether or not a text names it.
LAUNCHER = "scripts/qa.py"
LINK = re.compile(r"(?<!\!)\[[^\]\n]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
HEADING = re.compile(r"##\s+(.*?)\s*#*\s*$")
KEY = re.compile(r"([A-Za-z0-9_-]+):(?:\s+(.*))?$")
FOLDERS = ("references", "scripts", "assets")
# A path of the skill, alone or after ``<skill-dir>/``; what follows it says whether it goes on with a placeholder.
NAMED_PATH = re.compile(r"(?:(?<=<skill-dir>/)|(?<![\w./>}~-])(?:\./)?)((?:%s)/[A-Za-z0-9_./-]*)(?![A-Za-z0-9_./<*{-])" % "|".join(FOLDERS))
PATH_START = r"(?=(?:\./|<skill-dir>/)?(?:%s)/)" % "|".join(FOLDERS)
# Emphasis marks that touch a path: around all of it, before it, and after its file extension (a glob has no closing mark).
EMPHASIS = ((re.compile(r"(?<![\w*])(\*{1,3}|_{1,3})%s([^\s*]*?)\1(?![\w*])" % PATH_START), r"\2"),
            (re.compile(r"(?<![\w*])[*_]{1,3}%s" % PATH_START), ""),
            (re.compile(r"(\.[a-z0-9]+)[*_]{1,3}(?![\w*./])"), r"\1"))
BRACE_LIST = re.compile(r"((?:%s)/[A-Za-z0-9_./-]*)\{([A-Za-z0-9_./-]*(?:, ?[A-Za-z0-9_./-]*)+)\}([A-Za-z0-9_./-]*)" % "|".join(FOLDERS))
# Every git command a text could tell an agent to run. ``tests/skills_static/test_git_read.py`` uses this list too.
GIT_COMMANDS = ("add am apply archive bisect blame branch cat-file checkout cherry-pick clean clone commit config describe diff fetch "
                "for-each-ref fsck gc grep init log ls-files ls-tree merge merge-base mv name-rev notes pull push rebase reflog remote "
                "reset restore rev-list rev-parse revert rm shortlog show stash status submodule switch tag worktree").split()
_GAP = r"(?:[ \t]+(?:\\\n[ \t]*)?|[ \t]*\n[ \t]*(?:>[ \t]*)?(?=\S))"    # spaces, or one line end inside a paragraph or a command
RAW_GIT = re.compile(r"\bgit(?:%s--?[A-Za-z][\w-]*(?:[= ][^\s`-]\S*)?)*%s(?:%s)\b" % (_GAP, _GAP, "|".join(GIT_COMMANDS)))
HOST_VARIABLE = re.compile(r"\$\{(?!\{)[^}\s]*\}?|\bCLAUDE_[A-Z][A-Z_]*|\$ARGUMENTS\b")

Problem = Tuple[str, str, str]


def _frontmatter_lines(lines: List[str]) -> Optional[Tuple[List[str], int]]:
    if not lines or lines[0].rstrip() != "---":
        return None
    for index in range(1, len(lines)):
        if lines[index].rstrip() == "---":
            return lines[1:index], index + 1
    return None


def check_scalar(rel: str, key: str, raw: str) -> List[Problem]:
    """A value the strict YAML of the reference validator and the host would not read as the kernel does."""
    if raw[:1] == '"':
        if catalog._unquote(raw) is None:
            return [(rel, "bad_quoted_scalar", "%s is double-quoted with an escape other than \\\" or \\\\, a bare quote inside "
                                               "or no closing quote at its end; the kernel ignores it" % key)]
        return []
    if not raw or raw[0] in "'|>[{":
        return []
    held = [mark for mark in (": ", " #") if mark in raw]
    if held:
        return [(rel, "plain_scalar_indicator", "%s is a plain scalar holding %s, which strict YAML reads as a mapping or a "
                                                "comment; double-quote it" % (key, " and ".join(repr(m) for m in held)))]
    return []


def check_frontmatter(rel: str, directory: str, front: List[str]) -> List[Problem]:
    found: List[Problem] = []
    fields = catalog.parse_frontmatter("---\n" + "\n".join(front) + "\n---\n") or {}
    in_metadata = False
    for line in front:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indented = line[0] in " \t"
        match = KEY.match(line.strip())
        if match is None:
            found.append((rel, "frontmatter_unparsed", "line is not `key: value` block style: %r" % line.strip()[:60]))
            continue
        key, raw = match.group(1), (match.group(2) or "").strip()
        found += check_scalar(rel, ("metadata.%s" % key) if indented and in_metadata else key, raw)
        if indented:
            if not in_metadata:
                found.append((rel, "frontmatter_unparsed", "nested line outside metadata: %r" % line.strip()[:60]))
            elif raw[:1] in ("[", "{"):
                found.append((rel, "flow_style", "metadata.%s uses flow style" % key))
            elif raw[:1] in ("|", ">"):
                found.append((rel, "metadata_not_string", "metadata.%s is a block scalar" % key))
            elif raw and raw[0] not in "'\"" and NON_STRING.fullmatch(raw):
                found.append((rel, "metadata_not_string", "metadata.%s is not quoted, so YAML reads it as a non-string" % key))
            continue
        in_metadata = key == "metadata" and not raw
        if key not in ALLOWED_FIELDS:
            found.append((rel, "unknown_field", "frontmatter field %r is not in the Agent Skills specification" % key))
        if raw[:1] in ("[", "{"):
            found.append((rel, "flow_style", "%s uses flow style, which the reference validator rejects" % key))
        if key == "description" and (raw[:1] in ("|", ">") or not raw):
            found.append((rel, "description_not_single_line", "description must be one line of plain text"))
    name = fields.get("name")
    if name != directory:
        found.append((rel, "wrong_name", "name %r does not equal the directory name %r" % (name, directory)))
    elif len(name) > 64 or not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
        found.append((rel, "wrong_name", "name %r is not lowercase letters, digits and single hyphens (at most 64)" % name))
    description = fields.get("description")
    if not isinstance(description, str) or not description.strip():
        found.append((rel, "missing_field", "description is required"))
    elif len(description) > MAX_DESCRIPTION:
        found.append((rel, "long_description", "description is %d characters; the limit is %d" % (len(description), MAX_DESCRIPTION)))
    compatibility = fields.get("compatibility")
    if isinstance(compatibility, str) and len(compatibility) > MAX_COMPATIBILITY:
        found.append((rel, "long_compatibility", "compatibility is %d characters; the limit is %d" % (len(compatibility), MAX_COMPATIBILITY)))
    metadata = fields.get("metadata")
    if not isinstance(metadata, dict):
        found.append((rel, "missing_field", "metadata is required"))
    else:
        for key in REQUIRED_METADATA:
            if key not in metadata:
                found.append((rel, "missing_field", "metadata.%s is required" % key))
        if metadata.get("suite", catalog.SUITE) != catalog.SUITE:
            found.append((rel, "wrong_suite", "metadata.suite must be %r" % catalog.SUITE))
        if metadata.get("maturity", MATURITY[0]) not in MATURITY:
            found.append((rel, "unknown_maturity", "metadata.maturity must be one of: %s" % ", ".join(MATURITY)))
    return found


def body_headings(body: List[str]) -> List[str]:
    """The level-2 headings outside code fences, in order."""
    found: List[str] = []
    fence: Optional[str] = None
    for line in body:
        marker = re.match(r"\s*(```+|~~~+)", line)
        if marker:
            fence = None if fence is not None and marker.group(1).startswith(fence[0]) else (fence or marker.group(1))
            continue
        if fence is None:
            match = HEADING.fullmatch(line.rstrip())
            if match and not line.startswith("###"):
                found.append(match.group(1))
    return found


def check_sections(rel: str, body: List[str]) -> List[Problem]:
    headings = body_headings(body)
    found: List[Problem] = []
    for name in SECTIONS:
        if name not in headings:
            found.append((rel, "missing_section", "the section `## %s` is missing" % name))
    for name in headings:
        if name not in SECTIONS:
            found.append((rel, "unexpected_section", "`## %s` is not one of the twelve sections (use ### for sub-headings)" % name))
    if not found and headings != list(SECTIONS):
        found.append((rel, "section_out_of_order", "the sections must appear once each, as: %s" % ", ".join(SECTIONS)))
    return found


def check_links(rel: str, skill: Path, body: List[str]) -> List[Problem]:
    found: List[Problem] = []
    fence: Optional[str] = None
    base = skill.resolve()
    for line in body:
        marker = re.match(r"\s*(```+|~~~+)", line)
        if marker:
            fence = None if fence is not None and marker.group(1).startswith(fence[0]) else (fence or marker.group(1))
            continue
        if fence is not None:
            continue
        for target in LINK.findall(line):
            if re.match(r"([A-Za-z][A-Za-z0-9+.-]*:|#|//)", target):
                continue
            path = target.split("#", 1)[0].split("?", 1)[0]
            if not path:
                continue
            resolved = (skill / path).resolve()
            if base != resolved and base not in resolved.parents:
                found.append((rel, "link_escapes_skill", "%s points outside the skill directory" % target))
            elif not resolved.is_file():
                found.append((rel, "broken_link", "%s does not resolve to a file" % target))
    return found


def text_files(directory: Path, skip_kernel: bool) -> List[Path]:
    found: List[Path] = []
    for here, directories, names in os.walk(str(directory), followlinks=False):
        directories[:] = sorted(d for d in directories if d != "__pycache__" and not (skip_kernel and d == "_kernel"))
        found.extend(Path(here) / name for name in sorted(names) if name != ".DS_Store")
    return found


def _text(path: Path) -> str:
    """A regular file's text; empty for anything else, which ``check_files`` reports or which holds no text."""
    if path.is_symlink() or not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ""


def check_text(rel: str, text: str) -> List[Problem]:
    """The commands and variables a text for every host cannot name; one problem per line (its first) and kind."""
    found: List[Problem] = []
    for kind, pattern, why in (("raw_git", RAW_GIT, "names a raw git command; git is read through git_read.py"),
                               ("host_variable", HOST_VARIABLE, "uses a variable that only one host replaces")):
        lines = set()
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start())
            if line not in lines:
                lines.add(line)
                found.append((rel, kind, "%r %s" % (match.group(), why)))
    return found


def plain_paths(text: str) -> str:
    """Markdown text with its paths written plainly: no emphasis marks at a path, and a brace list written out."""
    for pattern, plain in EMPHASIS:
        text = pattern.sub(plain, text)
    return BRACE_LIST.sub(lambda m: " ".join(m.group(1) + name.strip() + m.group(3) for name in m.group(2).split(",")), text)


def named_paths(text: str) -> List[str]:
    return [match.rstrip(".") for match in NAMED_PATH.findall(text)]


def check_named_files(root: Path, skill: Path) -> List[Problem]:
    """Paths a text names that are not there, and files that no text leads to."""
    found: List[Problem] = []
    files = {path.relative_to(skill).as_posix(): _text(path) for path in text_files(skill, skip_kernel=True)}
    files = {name: text for name, text in files.items() if name.split("/", 1)[0] != "evals"}
    for name, text in files.items():
        if name.endswith(".md"):
            rel = (skill / name).relative_to(root).as_posix()
            found += check_text(rel, text)
            found += [(rel, "missing_path", "%s is named but is not in the skill" % path)
                      for path in named_paths(plain_paths(LINK.sub("", text))) if not (skill / path).exists()]   # check_links reads links
    waiting = {name for name in files if name.split("/", 1)[0] in FOLDERS and name != LAUNCHER}
    reached = ["SKILL.md"]
    while reached:
        name = reached.pop()
        text = plain_paths(files.get(name, "")) if name.endswith(".md") else files.get(name, "")
        folders = [path.rstrip("/") + "/" for path in named_paths(text) if path.strip("/").count("/") and (skill / path).is_dir()]
        for name in sorted(waiting):
            base = name.rsplit("/", 1)[-1]
            by_name = re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(base), text)
            by_import = base.endswith(".py") and re.search(r"^\s*(?:import|from)\s+%s\b" % re.escape(base[:-3]), text, re.M)
            if by_name or by_import or any(name.startswith(folder) for folder in folders):
                waiting.discard(name)
                reached.append(name)
    return found + [((skill / name).relative_to(root).as_posix(), "orphan_file", "neither SKILL.md nor a file it names leads here")
                    for name in sorted(waiting)]


def check_files(root: Path, directory: Path, skip_kernel: bool) -> List[Problem]:
    found: List[Problem] = []
    for path in text_files(directory, skip_kernel=False):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink() or not path.is_file():
            found.append((rel, "not_regular", "only regular files belong in a skill"))
        elif path.stat().st_size == 0:
            found.append((rel, "empty_file", "the file has no bytes"))
    policies = directory / "scripts" / "_kernel" / "policies"
    for path in text_files(directory, skip_kernel) + (text_files(policies, False) if skip_kernel else []):
        text = _text(path)
        if SECTION_SIGN in text or (path.suffix == ".json" and "\\u00a7" in text.lower()):
            found.append((path.relative_to(root).as_posix(), "section_sign", "text shipped to users must not cite design-document section numbers"))
    return found


def check_skill(root: Path, skill: Path) -> List[Problem]:
    rel = skill.relative_to(root).as_posix() + "/SKILL.md"
    found = check_files(root, skill, skip_kernel=True)
    path = skill / "SKILL.md"
    if not path.is_file() or path.is_symlink():
        return found + [(rel, "missing_skill_md", "the skill has no regular SKILL.md")]
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return found + [(rel, "not_utf8", "SKILL.md is not UTF-8")]
    if not text.strip():
        return found  # reported as empty_file
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        found.append((rel, "over_500_lines", "SKILL.md has %d lines; the limit is %d" % (len(lines), MAX_LINES)))
    split = _frontmatter_lines(lines)
    if split is None:
        return found + [(rel, "no_frontmatter", "SKILL.md must start with a `---` fenced frontmatter block")]
    front, body_start = split
    body = lines[body_start:]
    found += check_frontmatter(rel, skill.name, front)
    found += check_sections(rel, body)
    found += check_links(rel, skill, body)
    found += check_named_files(root, skill)
    return found


def check_agent(root: Path, agent: Path) -> List[Problem]:
    """The value rules of ``check_scalar`` on an agent's frontmatter (its other fields are the host's), and ``check_text``."""
    if agent.is_symlink() or not agent.is_file():
        return []   # reported by check_files
    text = _text(agent)
    split = _frontmatter_lines(text.splitlines())
    rel = agent.relative_to(root).as_posix()
    found: List[Problem] = check_text(rel, text)
    for line in split[0] if split else []:
        match = KEY.match(line.strip())
        if match and not line.lstrip().startswith("#"):
            found += check_scalar(rel, match.group(1), (match.group(2) or "").strip())
    return found


def check(root: Path) -> Tuple[int, List[Problem]]:
    found: List[Problem] = []
    skills_dir = root / "skills"
    skills = sorted(p for p in skills_dir.iterdir() if p.is_dir() and not p.name.startswith(".")) if skills_dir.is_dir() else []
    for skill in skills:
        found += check_skill(root, skill)
    agents = root / "agents"
    if agents.is_dir():
        found += check_files(root, agents, skip_kernel=False)
        for agent in sorted(agents.glob("*.md")):
            found += check_agent(root, agent)
    return len(skills), sorted(set(found))


def main(argv: List[str]) -> int:
    sys.stdout.reconfigure(errors="backslashreplace")
    if len(argv) > 1:
        print("usage: validate_skills.py [root]")
        return 2
    root = Path(argv[0]) if argv else Path(".")
    if not root.is_dir():
        print("validate_skills.py: not a directory: %s" % root)
        return 2
    count, found = check(root)
    for rel, kind, detail in found:
        print("%s: %s: %s" % (rel, kind, detail))
    print("%d skill(s) checked, %d problem(s)" % (count, len(found)))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
