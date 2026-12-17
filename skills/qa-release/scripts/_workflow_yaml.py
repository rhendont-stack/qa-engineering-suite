"""The block-style YAML reader of ``workflow_scan.py``: the subset that GitHub Actions workflows are written in, read into
``Node`` objects with line numbers. A line it cannot read exactly is listed in ``Reader.unreadable`` with its number and
reason, and nothing under it is read. It reads text only; it opens no file. ``workflow_scan.py`` loads it from its own folder
and ``--copy-to-work`` copies it beside the script."""
from __future__ import annotations

import re
from typing import Any, List, Optional, Tuple

MAX_LINE = 4096    # the same limit as workflow_scan.py's (a test asserts it)
MAX_DEPTH = 64
LONG_LINE = "a line over %d characters; nothing on it or under it is read" % MAX_LINE
LONG_BLOCK_LINE = "a line over %d characters in a block value; the value is not read" % MAX_LINE


class Node:
    def __init__(self, line: int) -> None:
        self.line = line


class Scalar(Node):
    """A value. ``lines`` holds ``(line, text)`` of each line of a block value, or the one line of a single-line value."""

    def __init__(self, line: int, value: Optional[str], style: str, lines: Optional[List[Tuple[int, str]]] = None) -> None:
        super().__init__(line)
        self.value = value
        self.style = style
        self.lines = lines if lines is not None else ([(line, value)] if value is not None else [])


class Mapping(Node):
    def __init__(self, line: int) -> None:
        super().__init__(line)
        self.items: List[Tuple[str, int, Node]] = []

    def get(self, key: str) -> Optional[Node]:
        for name, _line, value in self.items:
            if name == key:
                return value
        return None

    def key_line(self, key: str) -> Optional[int]:
        for name, line, _value in self.items:
            if name == key:
                return line
        return None


class Sequence_(Node):
    def __init__(self, line: int) -> None:
        super().__init__(line)
        self.items: List[Node] = []


class Unknown(Node):
    """What the reader could not read: no rule looks inside it."""


class Reader:
    def __init__(self, text: str) -> None:
        self.lines = [line[:-1] if line.endswith("\r") else line for line in text.split("\n")]
        self.i = 0
        self.unreadable: List[Tuple[int, str]] = []
        self.depth = 0

    # ---- lines
    @staticmethod
    def blank(raw: str) -> bool:
        stripped = raw.strip(" ")
        return stripped == "" or stripped.startswith("#")

    @staticmethod
    def indent(raw: str) -> int:
        return len(raw) - len(raw.lstrip(" "))

    def skip_blank(self) -> None:
        while self.i < len(self.lines) and self.blank(self.lines[self.i]):
            self.i += 1

    def refuse(self, reason: str, below: int) -> Unknown:
        """List the current line unreadable and skip it with every following line indented deeper than ``below``."""
        line = self.i + 1
        self.unreadable.append((line, reason))
        self.i += 1
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            if not self.blank(raw) and self.indent(raw) <= below:
                break
            self.i += 1
        return Unknown(line)

    def tab_check(self) -> Optional[str]:
        raw = self.lines[self.i]
        lead = raw[:len(raw) - len(raw.lstrip(" \t"))]
        return "a tab in the indentation" if "\t" in lead else None

    # ---- the document
    def document(self) -> Node:
        self.skip_blank()
        if self.i < len(self.lines) and self.lines[self.i].rstrip() == "---":
            self.i += 1
            self.skip_blank()
        if self.i >= len(self.lines):
            return Mapping(1)
        root = self.collection(self.indent(self.lines[self.i]), -1)
        while True:
            self.skip_blank()
            if self.i >= len(self.lines):
                break
            raw = self.lines[self.i]
            if len(raw) > MAX_LINE:
                self.refuse(LONG_LINE, -1)
                continue
            if raw.rstrip() in ("---", "...") or raw.startswith("%"):
                self.unreadable.append((self.i + 1, "a document marker or directive; the rest of the file is not read"))
                break
            self.refuse("a line outside the document's top-level mapping", -1)
        return root

    def collection(self, indent: int, parent: int) -> Node:
        """The block node whose first line is the current one, at ``indent``."""
        reason = self.tab_check()
        if reason:
            return self.refuse(reason, parent)
        self.depth += 1
        try:
            if self.depth > MAX_DEPTH:
                return self.refuse("nested deeper than %d levels" % MAX_DEPTH, parent)
            content = self.lines[self.i][indent:]
            if content == "-" or content.startswith("- "):
                return self.sequence(indent)
            return self.mapping(indent)
        finally:
            self.depth -= 1

    def mapping(self, indent: int) -> Node:
        node = Mapping(self.i + 1)
        seen = set()
        while True:
            self.skip_blank()
            if self.i >= len(self.lines):
                break
            raw = self.lines[self.i]
            here = self.indent(raw)
            if here < indent:
                break
            if len(raw) > MAX_LINE:
                self.refuse(LONG_LINE, indent)
                continue
            reason = self.tab_check()
            if reason:
                self.refuse(reason, indent)
                continue
            if here > indent:
                self.refuse("a line indented where no value can start", indent)
                continue
            content = raw[indent:]
            if content.rstrip() in ("---", "..."):
                break
            if content == "-" or content.startswith("- "):
                self.refuse("a sequence entry where a key was expected", indent)
                continue
            split = split_key(content)
            if isinstance(split, str):
                self.refuse(split, indent)
                continue
            key, rest = split
            if key in seen:
                self.refuse("a duplicate key %r" % key, indent)
                continue
            seen.add(key)
            line = self.i + 1
            node.items.append((key, line, self.value(rest, indent, line)))
        return node

    def sequence(self, indent: int) -> Node:
        node = Sequence_(self.i + 1)
        while True:
            self.skip_blank()
            if self.i >= len(self.lines):
                break
            raw = self.lines[self.i]
            here = self.indent(raw)
            if here < indent:
                break
            if len(raw) > MAX_LINE:
                self.refuse(LONG_LINE, indent)
                continue
            reason = self.tab_check()
            if reason:
                self.refuse(reason, indent)
                continue
            if here > indent:
                self.refuse("a line indented where no value can start", indent)
                continue
            content = raw[indent:]
            if not (content == "-" or content.startswith("- ")):
                break
            rest = content[1:]
            item = rest.lstrip(" ")
            line = self.i + 1
            if item == "" or item.startswith("#"):
                node.items.append(self.value("", indent, line))
                continue
            if item.startswith("- ") or item == "-":
                node.items.append(self.refuse("a sequence nested on one line", indent))
                continue
            inner = indent + 1 + (len(rest) - len(item))
            if item[0] not in "'\"[{|>&*!" and not isinstance(split_key(item), str):
                self.lines[self.i] = " " * inner + item          # the entry is a mapping that starts on the dash's line
                node.items.append(self.collection(inner, indent))
                continue
            node.items.append(self.value(" " + item, indent, line))
        return node

    def value(self, rest: str, indent: int, line: int) -> Node:
        """The value after ``key:`` or ``-`` on line ``line``, whose parent sits at ``indent``. Leaves the reader after it."""
        text = rest.strip(" ")
        if text == "" or text.startswith("#"):
            self.i += 1
            self.skip_blank()
            if self.i < len(self.lines):
                raw = self.lines[self.i]
                here = self.indent(raw)
                content = raw[here:]
                if here > indent:
                    return self.collection(here, indent)
                if here == indent and (content == "-" or content.startswith("- ")) and self.in_mapping_value(line, indent):
                    return self.sequence(indent)
            return Scalar(line, None, "null")
        head = text[0]
        if head in "&*!":
            return self.refuse("an anchor, an alias or a tag", indent)
        if head in "@`%,":
            return self.refuse("a value that starts with a reserved character", indent)
        if head in "|>":
            return self.block(text, indent, line)
        if head in "'\"":
            parsed = quoted(text)
            if parsed is None:
                return self.refuse("a quoted value continued on another line", indent)
            value, after = parsed
            if after.strip() and not re.match(r"\s+#", after):
                return self.refuse("text after a quoted value", indent)
            return self.single(Scalar(line, value, "quoted"), indent)
        if head in "[{":
            parsed_flow = flow(strip_comment(text))
            if parsed_flow is None:
                return self.refuse("a nested, multi-line or unclosed flow collection", indent)
            return self.single(build_flow(parsed_flow, line), indent)
        value = strip_comment(text)
        if re.search(r":(?:\s|$)", value):
            return self.refuse("': ' inside a plain value", indent)
        return self.single(Scalar(line, value, "plain"), indent)

    def in_mapping_value(self, line: int, indent: int) -> bool:
        """Whether line ``line`` (1-based) is a ``key:`` line at ``indent``: only a key's value may be a sequence at its own indent."""
        raw = self.lines[line - 1]
        content = raw[indent:] if self.indent(raw) == indent else ""
        return bool(content) and not (content == "-" or content.startswith("- "))

    def single(self, node: Node, indent: int) -> Node:
        """A one-line value: the next line must not continue it."""
        self.i += 1
        probe = self.i
        while probe < len(self.lines) and self.blank(self.lines[probe]):
            probe += 1
        if probe < len(self.lines) and self.indent(self.lines[probe]) > indent:
            self.i = node.line - 1
            return self.refuse("a value continued on the next line", indent)
        return node

    def block(self, header: str, indent: int, line: int) -> Node:
        match = re.match(r"([|>])([+-]?)(\s+#.*)?\s*$", header)
        if not match:
            return self.refuse("a block value header with an indentation indicator or text after it", indent)
        style = "literal" if match.group(1) == "|" else "folded"
        self.i += 1
        body: List[Tuple[int, str]] = []
        content_indent: Optional[int] = None
        too_long: Optional[int] = None
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            if raw.strip(" ") == "":
                body.append((self.i + 1, ""))
                self.i += 1
                continue
            here = self.indent(raw)
            if content_indent is None:
                if here <= indent:
                    break
                content_indent = here
            if here < content_indent:
                break
            if len(raw) > MAX_LINE and too_long is None:
                too_long = self.i + 1
            body.append((self.i + 1, raw[content_indent:]))
            self.i += 1
        if too_long is not None:
            self.unreadable.append((too_long, LONG_BLOCK_LINE))
            return Unknown(line)
        while body and body[-1][1] == "":
            body.pop()
        joined = "\n".join(t for _, t in body) if style == "literal" else " ".join(t for _, t in body if t)
        return Scalar(line, joined, style, body)


def strip_comment(text: str) -> str:
    match = re.search(r"\s#", text)
    return (text[:match.start()] if match else text).rstrip(" ")


def quoted(text: str) -> Optional[Tuple[str, str]]:
    """``(value, the text after it)`` of a quoted value that closes on this line, else None."""
    mark = text[0]
    out = []
    i = 1
    while i < len(text):
        c = text[i]
        if mark == "'" and c == "'":
            if text[i + 1:i + 2] == "'":
                out.append("'")
                i += 2
                continue
            return "".join(out), text[i + 1:]
        if mark == '"' and c == "\\":
            out.append(text[i:i + 2])
            i += 2
            continue
        if mark == '"' and c == '"':
            return "".join(out), text[i + 1:]
        out.append(c)
        i += 1
    return None


def split_key(content: str) -> Any:
    """``(key, the text after its colon)``, or the reason the line holds no key the reader can read."""
    if content.startswith("? ") or content == "?":
        return "a complex key"
    if content.startswith("<<"):
        return "a merge key"
    if content[:1] in "&*!":
        return "an anchor, an alias or a tag"
    if content[:1] in "'\"":
        parsed = quoted(content)
        if parsed is None:
            return "a quoted key continued on another line"
        key, after = parsed
        if not (after.startswith(":") and (after[1:2] in ("", " "))):
            return "a quoted value where a key was expected"
        return key, after[1:]
    if content[:1] in "[{|>%@`#,":
        return "a line that holds no key"
    match = re.search(r":(?: |$)", content)
    if not match:
        return "a line that holds no key"
    key = content[:match.start()].rstrip(" ")
    if not key or " #" in key:
        return "a line that holds no key"
    return key, content[match.end():]


def flow(text: str) -> Optional[Any]:
    """A flat, single-line flow collection: a list of scalars or a dict of scalar values; None for anything else."""
    if len(text) < 2 or text[0] + text[-1] not in ("[]", "{}"):
        return None
    inner = text[1:-1].strip()
    if any(c in inner for c in "[]{}&*!|>"):
        return None
    parts = [p.strip() for p in inner.split(",")] if inner else []
    if text[0] == "[":
        values = []
        for part in parts:
            if not part or ":" in part and re.search(r":(?:\s|$)", part):
                return None
            values.append(scalar_text(part))
            if values[-1] is None:
                return None
        return values
    mapping: Dict[str, str] = {}
    for part in parts:
        match = re.match(r"([^:'\"]+):\s+(.+)$", part) or re.match(r"([^:'\"]+):$", part)
        if not match:
            return None
        key = match.group(1).strip()
        value = scalar_text(match.group(2)) if match.lastindex and match.lastindex >= 2 else ""
        if value is None or key in mapping:
            return None
        mapping[key] = value
    return mapping


def scalar_text(part: str) -> Optional[str]:
    if part[:1] in "'\"":
        parsed = quoted(part)
        return parsed[0] if parsed and not parsed[1].strip() else None
    return part


def build_flow(value: Any, line: int) -> Node:
    if isinstance(value, list):
        node: Node = Sequence_(line)
        node.items.extend(Scalar(line, v, "plain") for v in value)   # type: ignore[attr-defined]
        return node
    mapping = Mapping(line)
    mapping.items.extend((k, line, Scalar(line, v, "plain")) for k, v in value.items())
    return mapping

