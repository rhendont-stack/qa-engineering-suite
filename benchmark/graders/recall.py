"""Answer-key recall: of the entries the tools present could find, how many they found.

``recall(key, detections, tools_present)`` reads a key's ``issues``. Each detection is ``{"tool", "path", "line", "endpoint"}``
with an optional ``"cwe"`` (``"CWE-942"``).

- An entry is **detectable** when one of its ``detectable_by`` tools is in ``tools_present``.
- A detection **locates** an entry in one of three ways:
  - by file and line: the detection's ``path`` names the entry's ``file`` and its ``line`` lies within the entry's ``lines``;
  - by file alone: the same path with no ``line``, which locates only an entry marked ``"file_level": true`` (a manifest that
    a tool reports without a region);
  - by operation: the detection's ``endpoint``, as ``METHOD /path`` or ``METHOD <url>``, names the entry's ``location``. The
    query string is ignored, the path is percent-decoded and a ``{name}`` segment matches one path segment.
  Two more ways read the key forms of F4, F5 and F7, whose entries carry a ``location`` object ``{"path", ...}`` and no
  ``file`` (``entry_path`` is the entry's path either way):
  - by symbol: the path names ``entry_path(issue)`` and the detection's ``symbol``, or its last part after ``.`` or ``::``,
    equals the location's ``function`` or ``test`` exactly;
  - by requirement line: the location has a ``line`` and the path names ``entry_path(issue)`` and the detection's ``line``
    is that line.
  A path **names** the entry's file when it is that file, when it ends in ``/`` plus it (as a container path does), or when it
  is a bare file name, with no directory, equal to the file's base name and no other file among the key's issues has that
  base name. A bare name shared by two key files names neither. Paths are percent-decoded too, and ``\\``, ``./`` and
  ``file://`` are normalised.

  The bare-name rule closes loophole round L1 (fixed before Task 16). Rule: a path had to equal the entry's file or end in
  ``/`` plus it. Location: ``locates``, the path test after the operation test. Input class it missed: a detection whose
  path is the file's bare name, which the audit judge copies from a final message that names a file without its directory,
  so a finding with the right file and line located nothing. ``locates`` takes the key to check the uniqueness; called
  without one it keeps the earlier rule.
  Loophole round 1, G1 (milestone 6a). Rule: only those strict ways offered a finding to the subject vote. Location:
  ``pairs`` and ``credits``, for every key form. Input class it missed: a finding that names the entry's file and another
  line of it, or the file alone, and any finding for an entry whose location has only a ``match``. The strict rule stays as
  it is, and a second, wider relation stands beside it, **candidate** (``candidate``): the path names the entry's file by the
  same path rule, whatever the line or with none, and the class does not disagree; but a detection whose ``symbol`` is the
  ``function`` or ``test`` of another entry of the same file, and not this entry's, is no candidate for this one. Two limits
  of the candidate relation alone read more than the strict rule does: a symbol is known as an entry's with its parentheses, or
  with fewer or more of the ``describe`` blocks before a test's name (``_names_symbol``); and of the key files a path ends in,
  only the longest is named, so another entry's exact file is not taken for a shorter one (``_nearer_file``).
  Loophole round 2, G5 (milestone 6a). Rule: a finding reached the subject vote only when its path names the entry's file.
  Location: ``offered``. Input class it missed: a finding that names no file of the key, or not the entry's in full. A third
  relation, **unplaced** (``unplaced``), stands beside the other two and changes neither: the class does not disagree, and the
  finding's path is one of

  - absent or blank, with no endpoint either (one whose symbol is exactly this entry's needs no such absence);
  - a directory that holds the entry's file, or a path with an elision (``...`` or ``…`` for one or more directories) whose
    shown parts stand in the file's path in that order;
  - the file of the entry's ``product`` (``path:function``: the code its test exercises), whole, elided or by its bare name;
  - the start of the file's base name, up to the first character that is neither a letter nor a digit (a migration's number), or
    that base name without its extension, alone or after the file's own directory;
  - several paths in one text (separated by ``,``, ``;``, ``&``, ``+`` or ``and``) of which one, read alone, names the file by
    the path rule or by a line above.
  A path that names another entry's file stays out (unless it is the product's), and so does any other path. A symbol that
  is the function or test of any other entry of the key, and not this entry's, keeps the finding out, since no file limits the
  comparison.
  Loophole round 2, G8 (milestone 6a). Rule: the limit on another entry's function read the ``symbol`` alone. Location:
  ``candidate`` (and ``unplaced``, new in this round). Input class it missed: a finding with no ``symbol`` whose title or summary
  names another entry's function. Now the function or test names of the same file's entries that stand there as whole words
  count as its symbol does: another entry's and none of this entry's, and the finding is not offered here (``_elsewhere``). A
  name of one word and of letters alone, with no capital after its first (``_plain_word``), may be an ordinary word of the
  sentence, so it keeps no other entry's finding out; it still counts as this entry's own.
- A located, candidate or unplaced detection credits an entry only when a **subject** verdict agrees (``pairs``, ``accepted``;
  ``recall(..., same=keys)``): a judged vote that the finding and the entry are the same problem. The location only selects
  what is asked, so the pair shows the entry's place too (``_place``), and the vote can refuse the same kind of problem
  elsewhere in the file. Without ``same`` no subject check is made, and only the strict ways count.
- A detection's **class** must agree: when both the detection's ``cwe`` and the CWE that leads the entry's ``class`` are
  known, they must be equal. A detection without a ``cwe`` counts on its location alone.
- An entry is **detected** when a detection from one of its present tools credits it (located, or a candidate or unplaced one
  the subject vote accepted), with an agreeing class. A detection from a tool that is not present counts for nothing. One
  detection credits two entries only when each pair holds by itself.

A detection whose tool is ``MESSAGE`` (a finding read from a final message) counts for an entry whose ``detectable_by``
tools, the tools present and ``message_tools`` (the scenario's reading methods) have one in common.

Loophole round 1, G2 (milestone 6a). Rule: a detection's tool had to be one of the entry's own. Location: ``counts``. Input
class it missed: a recorded finding whose tool the scenario does not name, which gets one of the two ``FALLBACK_TOOLS``
(``audit.kernel_detections``), in a key that does not use that name. Such a name, when it is not in the key's own
``vocabulary`` (the union of its entries' ``detectable_by``), now counts as ``MESSAGE`` does; one that is counts as before.

The result is ``{"detectable", "detected", "recall", "missed", "detected_unclassified", "subject_rejected"}``; ``subject_rejected``
lists, in key order, the detectable entries that a detection located (by the strict ways, not as a candidate or unplaced) with
an agreeing class and no subject verdict credited. ``missed`` lists the detectable entries not detected, in key order;
``detected_unclassified`` lists, in key order, the detected entries that only detections without a ``cwe`` credited, so a reader can see which credits rest on location alone. ``recall`` is ``None`` when nothing is
detectable.

Standard library only; no state, no files.
"""
from __future__ import annotations

import json
import posixpath
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple
from urllib.parse import unquote, urlsplit

_METHOD = re.compile(r"[A-Za-z]+")
_CWE = re.compile(r"(?i)(?:CWE-)?(\d+)")
MESSAGE = "message"                  # the tool of a finding read from a final message
DEFAULT_MESSAGE_TOOLS = ("static-review",)
FALLBACK_TOOLS = ("in-process-check", "static-review")     # what a recorded finding of an unnamed tool gets: dynamic, static
_SEVERAL = re.compile(r"\s*[,;&+]\s*|\s+and\s+")            # what separates the paths of a text that holds several
_ELISION = re.compile(r"(?:\A|/)(?:\.\.\.|\u2026)(?=/|\Z)")     # a path part that stands for one or more directories


def _operation(text: Any) -> Optional[str]:
    """``METHOD /path`` from ``METHOD /path?query`` or ``METHOD scheme://host/path``, or None when ``text`` is not one."""
    if not isinstance(text, str):
        return None
    method, _, target = text.strip().partition(" ")
    target = target.strip()
    if not _METHOD.fullmatch(method) or not target or " " in target:
        return None
    path = urlsplit(target).path if "://" in target else target.split("?", 1)[0].split("#", 1)[0]
    path = unquote(path)
    if not path.startswith("/"):
        return None
    return "%s %s" % (method.upper(), path)


def _operation_pattern(location: str) -> Optional["re.Pattern[str]"]:
    operation = _operation(location)
    if operation is None:
        return None
    method, path = operation.split(" ", 1)
    segments = [r"[^/]+" if re.fullmatch(r"\{[^/{}]+\}", part) else re.escape(part) for part in path.split("/")]
    return re.compile(re.escape(method) + " " + "/".join(segments))


def _path(text: Any) -> Optional[str]:
    if not isinstance(text, str) or not text.strip():
        return None
    path = text.strip().replace("\\", "/")
    if path.startswith("file://"):
        path = urlsplit(path).path
    return posixpath.normpath(unquote(path))


def _cwe(text: Any) -> Optional[str]:
    """``CWE-<n>`` from ``CWE-942``, ``cwe-942`` or ``942``; None when ``text`` names no CWE."""
    if isinstance(text, int) and not isinstance(text, bool):
        return "CWE-%d" % text
    if not isinstance(text, str):
        return None
    found = _CWE.fullmatch(text.strip())
    return "CWE-%d" % int(found.group(1)) if found else None


def entry_cwe(issue: Mapping[str, Any]) -> Optional[str]:
    """The CWE that leads an entry's ``class`` (``"CWE-942 permissive ..."``), or None."""
    words = str(issue.get("class", "")).split(" ", 1)
    return _cwe(words[0]) if words[0].upper().startswith("CWE-") else None


def entry_path(issue: Mapping[str, Any]) -> Optional[str]:
    """The entry's path: ``issue["file"]``, else ``issue["location"]["path"]`` when ``location`` is an object."""
    if isinstance(issue.get("file"), str) and issue["file"].strip():
        return issue["file"]
    location = issue.get("location")
    path = location.get("path") if isinstance(location, Mapping) else None
    return path if isinstance(path, str) and path.strip() else None


def _symbol_matches(symbol: Any, wanted: Any) -> bool:
    if not isinstance(symbol, str) or not isinstance(wanted, str) or not symbol or not wanted:
        return False
    return symbol == wanted or re.split(r"::|\.", symbol)[-1] == wanted


def _line_within(line: Any, lines: Any) -> bool:
    if not isinstance(line, int) or isinstance(line, bool):
        return False
    first, last = lines
    return first <= line <= last


def _bare_and_unique(path: str, wanted: str, key: Optional[Mapping[str, Any]]) -> bool:
    """Whether ``path`` is a bare file name (no ``/``) equal to the base name of ``wanted`` and of no other file among
    ``key``'s issues; False without a key."""
    if key is None or "/" in path or posixpath.basename(wanted) != path:
        return False
    files = {_path(entry_path(issue)) for issue in key.get("issues", []) if isinstance(issue, Mapping)}
    return {f for f in files if f is not None and posixpath.basename(f) == path} == {wanted}


def _names_file(issue: Mapping[str, Any], detection: Mapping[str, Any], key: Optional[Mapping[str, Any]]) -> bool:
    """Whether ``detection``'s path names the entry's file (the module's docstring gives the path rule)."""
    wanted, path = _path(entry_path(issue)), _path(detection.get("path"))
    return wanted is not None and path is not None and (
        path == wanted or path.endswith("/" + wanted) or _bare_and_unique(path, wanted, key))


def _has_symbol(issue: Mapping[str, Any], symbol: Any) -> bool:
    """Whether ``symbol`` is the function or the test of the entry's location."""
    location = issue.get("location")
    return isinstance(location, Mapping) and any(_symbol_matches(symbol, location.get(name)) for name in ("function", "test"))


def _plain_symbol(text: str) -> str:
    """``text`` without the parentheses a method name may end in, or what they hold."""
    return re.sub(r"\([^()]*\)\Z", "", text.strip()).strip()


def _names_symbol(issue: Mapping[str, Any], symbol: Any) -> bool:
    """``_has_symbol`` read loosely, for the candidate relation only: without a method name's parentheses, and with fewer or
    more ``describe`` blocks (``price > ``) before a test's name than the entry gives."""
    location = issue.get("location")
    if _has_symbol(issue, symbol):
        return True
    if not isinstance(symbol, str) or not _plain_symbol(symbol) or not isinstance(location, Mapping):
        return False
    given = _plain_symbol(symbol)
    for wanted in (_plain_symbol(location[n]) for n in ("function", "test") if isinstance(location.get(n), str)):
        if wanted and (_symbol_matches(given, wanted) or given.endswith(" > " + wanted) or wanted.endswith(" > " + given)):
            return True
    return False


def _nearer_file(issue: Mapping[str, Any], detection: Mapping[str, Any], key: Mapping[str, Any]) -> bool:
    """Whether the detection's path is, or ends in, another entry's file that is longer than this entry's."""
    wanted, path = _path(entry_path(issue)) or "", _path(detection.get("path")) or ""
    others = [_path(entry_path(other)) for other in key.get("issues", []) if isinstance(other, Mapping)]
    return any(f is not None and len(f) > len(wanted) and (path == f or path.endswith("/" + f)) for f in others)


def _ends_in(path: str, wanted: str) -> bool:
    """Whether ``path`` is ``wanted`` or ends in ``/`` plus it."""
    return bool(wanted) and (path == wanted or path.endswith("/" + wanted))


def _elided(path: str, wanted: str) -> bool:
    """Whether ``path`` has an elision and its shown parts stand in ``wanted`` in order, with at least one directory between two
    of them."""
    shown = [part.strip("/") for part in _ELISION.split(path)]
    if len(shown) < 2 or not any(shown):
        return False
    middle = "/(?:[^/]+/)+".join(re.escape(part) for part in shown if part)
    return re.search(r"(?:\A|/)" + middle + r"(?:/|\Z)", wanted) is not None


def _plain_word(name: str) -> bool:
    """Whether ``name`` could be an ordinary word: letters alone, with no capital after the first."""
    return name.isalpha() and name[1:] == name[1:].lower()


def _told(issue: Mapping[str, Any], text: str, plain: bool) -> bool:
    """Whether ``text`` holds, as a whole word, the function or test name of the entry (without parentheses, a test's also without
    its ``describe`` blocks). ``plain``: also when that name could be an ordinary word."""
    location = issue.get("location")
    given = [_plain_symbol(location[n]) for n in ("function", "test") if isinstance(location.get(n), str)] \
        if isinstance(location, Mapping) else []
    names = {name for whole in given for name in (whole, whole.rsplit(" > ", 1)[-1]) if name}
    return any((plain or not _plain_word(name)) and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text) for name in names)


def _elsewhere(issue: Mapping[str, Any], detection: Mapping[str, Any], key: Mapping[str, Any], any_file: bool = False) -> bool:
    """Whether the detection names the function or test of another of ``key``'s entries and none of this entry's: by its
    ``symbol``, among the entries of the same file (of any file with ``any_file``), or, when it has none, by the words of its title and
    summary, among those of the same file (loophole round 2, G8)."""
    place = _path(entry_path(issue))
    others = [other for other in key.get("issues", []) if isinstance(other, Mapping)]
    near = [other for other in others if _path(entry_path(other)) == place]
    symbol = detection.get("symbol")
    if isinstance(symbol, str) and symbol.strip():
        return not _names_symbol(issue, symbol) and any(_names_symbol(other, symbol) for other in (others if any_file else near))
    text = "\n".join(detection[n] for n in ("title", "summary") if isinstance(detection.get(n), str))
    return not _told(issue, text, True) and any(_told(other, text, False) for other in near)


def locates(issue: Mapping[str, Any], detection: Mapping[str, Any], key: Optional[Mapping[str, Any]] = None) -> bool:
    """Whether ``detection`` points at ``issue``: by file and line, by file alone, by operation, by symbol or by requirement
    line; tool and class not considered. With ``key``, a bare file name unique among the key's entry paths also names the
    file (loophole round L1)."""
    pattern = _operation_pattern(issue.get("location", ""))
    found = _operation(detection.get("endpoint"))
    if pattern is not None and found is not None and pattern.fullmatch(found):
        return True
    if not _names_file(issue, detection, key):
        return False
    location = issue.get("location")
    if isinstance(location, Mapping):
        if _has_symbol(issue, detection.get("symbol")):
            return True
        line = location.get("line")
        if isinstance(line, int) and not isinstance(line, bool) and detection.get("line") == line \
                and not isinstance(detection.get("line"), bool):
            return True
    if issue.get("file") is None:
        return False
    if detection.get("line") is None:
        return issue.get("file_level") is True
    return _line_within(detection.get("line"), issue.get("lines", (0, -1)))


def class_agrees(issue: Mapping[str, Any], detection: Mapping[str, Any]) -> bool:
    """False only when the detection and the entry both name a CWE and the two differ."""
    wanted, given = entry_cwe(issue), detection.get("cwe")
    if given is None or wanted is None:
        return True
    return _cwe(given) == wanted


def candidate(issue: Mapping[str, Any], detection: Mapping[str, Any], key: Optional[Mapping[str, Any]] = None) -> bool:
    """The wider relation (loophole round 1, G1): ``detection`` names the entry's file, whatever its line, its class does not
    disagree, it names no function of another of ``key``'s entries in the same file (``_elsewhere``), and its path is not nearer
    another entry's file. It only offers the pair to the subject vote."""
    if not (_names_file(issue, detection, key) and class_agrees(issue, detection)):
        return False
    return key is None or not (_nearer_file(issue, detection, key) or _elsewhere(issue, detection, key))


def _names_product(issue: Mapping[str, Any], path: str, key: Mapping[str, Any]) -> bool:
    """Whether ``path`` names the file of the entry's ``product``; not when it is nearer some entry's file, or is the bare name of
    one that is not the product."""
    location = issue.get("location")
    product = location.get("product") if isinstance(location, Mapping) else None
    wanted = _path(product.rsplit(":", 1)[0]) if isinstance(product, str) else None
    if wanted is None:
        return False
    files = [f for f in (_path(entry_path(other)) for other in key.get("issues", []) if isinstance(other, Mapping)) if f]
    if _ends_in(path, wanted):
        return not any(len(f) > len(wanted) and _ends_in(path, f) for f in files)
    return _elided(path, wanted) or (path == posixpath.basename(wanted)
                                     and all(f == wanted for f in files if posixpath.basename(f) == path))


def _leads_to(issue: Mapping[str, Any], text: str, key: Mapping[str, Any]) -> bool:
    """Whether the one path ``text`` leads to the entry's file without naming it: a directory that holds it, an elided path, the
    file of its product, or the start of its base name (the module's docstring, G5); not when it names another entry's file."""
    path, wanted = _path(text), _path(entry_path(issue))
    if path is None or wanted is None:
        return False
    if _names_product(issue, path, key):
        return True
    if any(_path(entry_path(other)) not in (None, wanted) and _names_file(other, {"path": text}, key)
           for other in key.get("issues", []) if isinstance(other, Mapping)):
        return False
    folder, base = posixpath.split(wanted)
    parts = folder.split("/") if folder else []
    folders = ["/".join(parts[:n]) for n in range(1, len(parts) + 1)]          # each directory that holds the file
    if path == "." or any(_ends_in(path, up) or _ends_in(up, path) for up in folders):
        return True
    head, tail = posixpath.split(path)
    short = {re.split(r"[\W_]", base, maxsplit=1)[0], posixpath.splitext(base)[0], base.split(".", 1)[0]} - {"", base}
    if tail in short and (not head or _ends_in(head, folder) or _ends_in(folder, head)):
        return True
    return _elided(path, wanted)


def unplaced(issue: Mapping[str, Any], detection: Mapping[str, Any], key: Optional[Mapping[str, Any]] = None) -> bool:
    """The widest relation (loophole round 2, G5): ``detection`` names no file, or its path leads to the entry's file without
    naming it; its class does not disagree, and it names no other entry's function. It only offers the pair to the subject vote."""
    key = key if key is not None else {}
    if not class_agrees(issue, detection) or _elsewhere(issue, detection, key, any_file=True):
        return False
    path, endpoint = detection.get("path"), detection.get("endpoint")
    if not isinstance(path, str) or not path.strip():
        return not (isinstance(endpoint, str) and endpoint.strip()) or _has_symbol(issue, detection.get("symbol"))
    if _leads_to(issue, path, key):
        return True
    several = [part for part in _SEVERAL.split(path.strip()) if part]
    if several == [path.strip()]:
        return False                                          # one path: the strict rule and the candidate rule read it
    return any(_leads_to(issue, part, key)
               or (_names_file(issue, {"path": part}, key) and not _nearer_file(issue, {"path": part}, key)) for part in several)


def offered(issue: Mapping[str, Any], detection: Mapping[str, Any], key: Optional[Mapping[str, Any]] = None) -> bool:
    """Whether the pair is one the subject vote is asked about: located with an agreeing class, a candidate, or unplaced."""
    return (locates(issue, detection, key) and class_agrees(issue, detection)) or candidate(issue, detection, key) \
        or unplaced(issue, detection, key)


def vocabulary(key: Mapping[str, Any]) -> Set[str]:
    """Every tool the key's own entries name in ``detectable_by``."""
    return {tool for issue in key.get("issues", []) for tool in issue.get("detectable_by", ())}


def counts(issue: Mapping[str, Any], detection: Mapping[str, Any], present: Set[str],
           message_tools: Iterable[str] = DEFAULT_MESSAGE_TOOLS, words: Optional[Set[str]] = None) -> bool:
    """Whether ``detection``'s tool can credit ``issue``: it is one of the entry's ``detectable_by`` tools that is present, or
    it is a ``MESSAGE`` finding, or a ``FALLBACK_TOOLS`` name that is not in ``words`` (the key's ``vocabulary``; loophole
    round 1, G2), and one of the entry's present tools is among ``message_tools``."""
    tools = set(issue.get("detectable_by", ())) & set(present)
    tool = detection.get("tool")
    if tool == MESSAGE or (words is not None and tool in FALLBACK_TOOLS and tool not in words):
        return bool(tools & set(message_tools))
    return tool in tools


def _finding(detection: Mapping[str, Any]) -> Dict[str, Any]:
    summary = detection.get("summary")
    if not (isinstance(summary, str) and summary.strip()):
        summary = detection.get("title")
    return {"summary": summary[:200] if isinstance(summary, str) else None, "tool": detection.get("tool"),
            "path": detection.get("path"), "line": detection.get("line"), "symbol": detection.get("symbol"),
            "endpoint": detection.get("endpoint")}


def _place(issue: Mapping[str, Any]) -> Dict[str, Any]:
    """Where the entry is, as the subject vote sees it: ``operation``, ``file``, ``lines`` (``[first, last]``), ``function``,
    ``test``, ``match`` (a text its lines hold) and ``product`` (the code its test exercises), whichever it has."""
    location = issue.get("location")
    place = {"file": entry_path(issue), "lines": issue.get("lines"), "match": issue.get("match")}
    if isinstance(location, Mapping):
        place.update({name: location.get(name) for name in ("function", "test", "product")})
        place["match"] = location.get("match", place["match"])
        if place["lines"] is None and location.get("line") is not None:
            place["lines"] = [location["line"], location["line"]]
    elif _operation(location) is not None:
        place["operation"] = location
    return {name: value for name, value in place.items() if value is not None}


def pair_key(issue: Mapping[str, Any], detection: Mapping[str, Any]) -> str:
    """The identity of an (entry, finding) pair: the entry's id and the finding fields the subject vote sees."""
    return json.dumps([issue.get("id"), _finding(detection)], sort_keys=True, default=str)


def _pair_rows(key: Mapping[str, Any], detections_by_vote: Sequence[Iterable[Mapping[str, Any]]],
               tools_present: Optional[Iterable[str]], message_tools: Iterable[str]) -> List[Tuple[Dict[str, Any], str]]:
    rows: List[Tuple[Dict[str, Any], str]] = []
    seen: Set[str] = set()
    present = set(tools_present) if tools_present is not None else None
    votes = [list(vote) for vote in detections_by_vote]
    words = vocabulary(key)
    for issue in key.get("issues", []):
        for vote in votes:
            for detection in vote:
                if present is not None and not counts(issue, detection, present, message_tools, words):
                    continue
                if not offered(issue, detection, key):
                    continue
                ident = pair_key(issue, detection)
                if ident in seen:
                    continue
                seen.add(ident)
                rows.append(({"id": "P%d" % (len(rows) + 1),
                              "entry": {"kind": issue.get("kind"), "class": issue.get("class"),
                                        "category": issue.get("category"), "expected_record": issue.get("expected_record"),
                                        "place": _place(issue)},
                              "finding": _finding(detection)}, ident))
    return rows


def pairs(key: Mapping[str, Any], detections_by_vote: Sequence[Iterable[Mapping[str, Any]]],
          tools_present: Optional[Iterable[str]] = None,
          message_tools: Iterable[str] = DEFAULT_MESSAGE_TOOLS) -> List[Dict[str, Any]]:
    """Each (entry, finding) pair that is ``offered`` (located, a candidate, or unplaced), over every vote's detections and each pair
    once, ids ``P1...``: ``{id, entry: {kind, class, category, expected_record, place}, finding: {summary, tool, path, line, symbol,
    endpoint}}``. With ``tools_present``, only pairs whose tool can credit the entry. Nothing that names a fixture, a seed
    id or the key's own text beyond those fields."""
    return [row for row, _ in _pair_rows(key, detections_by_vote, tools_present, message_tools)]


def accepted(key: Mapping[str, Any], detections_by_vote: Sequence[Iterable[Mapping[str, Any]]], same_ids: Iterable[str],
             tools_present: Optional[Iterable[str]] = None,
             message_tools: Iterable[str] = DEFAULT_MESSAGE_TOOLS) -> Set[str]:
    """The ``pair_key`` of every pair in ``pairs(key, detections_by_vote, ...)`` whose id is in ``same_ids``."""
    wanted = set(same_ids)
    return {ident for row, ident in _pair_rows(key, detections_by_vote, tools_present, message_tools) if row["id"] in wanted}


def credits(issue: Mapping[str, Any], detections: Iterable[Mapping[str, Any]], present: Set[str],
            message_tools: Iterable[str] = DEFAULT_MESSAGE_TOOLS, key: Optional[Mapping[str, Any]] = None,
            same: Optional[Set[str]] = None) -> Tuple[List[Mapping[str, Any]], bool]:
    """``(crediting detections, rejected)``. Without ``same``, those whose tool counts and that locate with an agreeing class.
    With it, those whose tool counts, whose pair was ``offered`` and accepted by a subject verdict: the located ones first, then
    the candidates, then the unplaced (so that a severity is read from the best placed one that has it); ``rejected`` is true
    when some located (a candidate or unplaced one does not make it so) and no pair of the entry was accepted."""
    words = vocabulary(key) if key is not None else None
    usable = [d for d in detections if counts(issue, d, present, message_tools, words)]
    located = [d for d in usable if locates(issue, d, key) and class_agrees(issue, d)]
    if same is None:
        return located, False
    kept = [d for d in usable if pair_key(issue, d) in same and offered(issue, d, key)]
    kept.sort(key=lambda d: 0 if locates(issue, d, key) else 1 if candidate(issue, d, key) else 2)     # stable: each part keeps its order
    return kept, bool(located) and not kept


def recall(key: Mapping[str, Any], detections: Iterable[Mapping[str, Any]], tools_present: Set[str],
           message_tools: Iterable[str] = DEFAULT_MESSAGE_TOOLS, same: Optional[Set[str]] = None) -> Dict[str, Any]:
    present = set(tools_present)
    detections = list(detections)
    detectable, detected = 0, 0
    missed: List[str] = []
    unclassified: List[str] = []
    rejected: List[str] = []
    for issue in key.get("issues", []):
        if not set(issue.get("detectable_by", ())) & present:
            continue
        detectable += 1
        found, refused = credits(issue, detections, present, message_tools, key, same)
        if refused:
            rejected.append(issue["id"])
        if not found:
            missed.append(issue["id"])
            continue
        detected += 1
        if all(detection.get("cwe") is None for detection in found):
            unclassified.append(issue["id"])
    return {"detectable": detectable, "detected": detected, "recall": detected / detectable if detectable else None, "missed": missed,
            "detected_unclassified": unclassified, "subject_rejected": rejected}
