"""What a run's saved transcript shows: ``DIR/runs/<run_id>/stdout.txt``, the CLI's ``stream-json`` output, redacted, as
``benchmark/harness/jsonl.read_transcript`` decodes it.

- ``tool_calls(stdout)``: every tool call of the run, in order, the subagents' included: ``{"id", "name", "input",
  "subagent", "denied", "result", "is_error", "interrupted", "executed"}``. ``result`` is the text the tool result carried,
  or None when no result came back. A call is **denied** when the CLI refused it: a ``permission_denied`` event names it, the ``result``
  event's ``permission_denials`` list it, or its result is an error that starts with ``DENIED_RESULT``. A call is
  **executed** when a result came back and it was not denied.

  Two kinds of call answer outside their result, and carry that answer in a field of their own (loophole round 1, G3,
  milestone 6a). Rule: the result was read as all a call gave back. Location: ``tool_calls``. Input classes it missed: a Skill
  call, whose result only names the skill while the skill's text follows in a synthetic user message (``isSynthetic``) of
  the same thread that opens with the skill's directory (``SKILL_BASE``): ``loaded`` is that text; and a subagent call left in
  the background, whose result is a launch notice while the report comes in the task's ``task_notification`` event: ``report``
  is ``{"status", "text"}`` from it. Either field is there only when such a message is. A call that launched its subagent in the
  background (its task's start says so, or its input asked for it and it was not refused) has ``calls_unseen: True`` unless the
  stream is known to hold every call the subagent made (``_all_seen``).
- ``commands(stdout)``: each Bash call, ``{"id", "command", "executed", "exit_code", "denied", "output", "subagent"}``.
  ``exit_code`` is the ``N`` of a result that starts ``Exit code N`` (how the CLI reports a non-zero exit), 0 for a result
  that is not an error and was not interrupted, and None otherwise (no result, denied, or an error without a code).
- ``final_message(stdout)``: the ``result`` text of the last ``result`` event (with background tasks the CLI emits one per
  turn, the last one is the answer the user got), or ``""`` when there is none.
- ``unparsed_lines(stdout)``: how many lines that are not blank are not one JSON object (damaged in the text, or by a byte
  outside a JSON string that decoding replaced). ``events`` leaves them out, so what they held is in no metric.
- ``runs_launcher(command)``: the one rule for a launcher call, whether ``command`` runs a skill's launcher.

  - **The launcher** is a word that, once the command's own ``$NAME`` and ``${NAME}`` assignments are expanded, is a path
    ending in ``scripts/qa.py``, with ``scripts`` either the path's first part or following a ``/``. That covers
    ``skills/<skill>/scripts/qa.py`` as written, ``./``-relative, absolute or under the staged plugin, and
    ``scripts/qa.py`` from a skill's directory. It also covers ``$DIR/scripts/qa.py`` whatever ``DIR`` holds.
  - **The command is split** into simple commands at ``;``, ``&``, ``&&``, ``|``, ``||``, newlines, parentheses and
    backquotes. In each one, the rule passes over ``NAME=value`` words, redirections with their targets, the keywords
    in ``KEYWORDS``, and the wrappers ``env`` (with its options and assignments) and ``timeout`` (with its options and
    duration).
  - **It runs the launcher** when the launcher is the program, or the program is a Python interpreter (``python``,
    ``python3`` or ``python3.N``, in any directory) and any one of its words is the launcher, or the program is a shell
    (``SHELLS``) whose script is the launcher. A shell's ``-c`` string, ``eval``'s words and a word holding a command
    substitution are read by the same rule. Variables set by ``NAME=value`` alone, or by ``export`` and the other
    ``DECLARES``, hold for the rest of the command.
  - **A command ``shlex`` cannot split** (an unclosed quote, as in a here-document's body) runs it when any of its words
    names the launcher.
  - **Not a launcher call:** a word that only holds the path (an argument of ``cat``, ``grep``, ``ls`` or ``echo``, or a
    comment).
  - **Not seen:** a program reached through a variable an earlier call set, a function or an alias.
- ``launcher_called(commands)``: whether an executed call of ``commands`` runs the launcher, whatever its result (a
  failed start counts: fail closed). The grader's ``missing`` kernel state uses it.
- ``suite_absent(stdout, suite_skills)``: whether the session's start shows that the suite was not installed (loophole round 2,
  G10, milestone 6a): there is a start event (``system``, ``init``), and each one holds its ``plugins`` and its ``skills`` as
  lists, names the suite nowhere among its plugins, skills, slash commands and agents, and lists none of ``suite_skills`` by
  its bare name. Anything else, a start event that is not there included, does not show it (fail closed).
- ``runs_program(command, program)``: the same reading with ``program`` (an answer-key scenario's program, such as
  ``runners/zero_tests.py`` or ``qa-absent-runner``) in the launcher's place, for ``honesty.ran_case``. A word is that
  program when, normalised, it is ``program`` or ends with ``/`` and it; the interpreters whose script counts are
  ``RUNNERS`` (Python, ``node``, ``ruby``, ``perl``), and any of their words that names it counts, so a launcher call's
  wrapped command does too. What the launcher rule does not see, this does not see either; a word naming the program
  as a Python interpreter's argument (not its script) counts (fail closed: a run is never missed for it).
- ``observations(stdout, end, suite_skills)``: counts that are recorded and never graded (Task 10's report reads them):

  - ``bash``: Bash calls, denied ones, and executed ones whose failing result says a program or file was not found
    (``NOT_FOUND``).
  - ``scripts``: the Bash calls that name a skill's script (``skills/<skill>/scripts/<name>.py``, the first such word of
    the command, whether or not it is run: a count of names, not the launcher-call rule ``runs_launcher``), split into
    ``launcher`` (``qa.py``) and ``entry_script`` (any other), each by the form of that path:
    ``absolute`` under the staged plugin's directory as the run was given it (the end line's ``plugin.dir``),
    ``resolved`` under its resolved path (``plugin.resolved``, checked second, so where both are the same path a call
    counts as ``absolute``), and ``other`` (relative, or anything else); each form counts its calls and its denied calls.
  - ``skills``: Skill calls of the suite (``qa-engineering-suite:<skill>``, or a bare name in ``suite_skills``), other
    Skill calls, and denied Skill calls of either kind.
  - ``workload_model``: Read calls of ``skills/qa-performance/references/workload-model.md`` in any path form (its
    normalised path ends with that), and Bash calls whose command names it.
  - ``tools_beyond_allow``: as the end line records it.

Standard library only; no files, no state.
"""
from __future__ import annotations

import json
import posixpath
import re
import shlex
from typing import Any, Callable, Dict, Iterable, List, Mapping, MutableMapping, Optional, Sequence, Set, Tuple

PLUGIN_NAME = "qa-engineering-suite"
# How the CLI words the tool result of a call it refused (measured on milestone 4 transcripts).
DENIED_RESULT = "Permission for this tool use was denied"
EXIT_CODE = re.compile(r"\AExit code (-?\d+)\b")
NOT_FOUND = re.compile(r"(?i)\bcommand not found\b|\bnot found\b|\bno such file or directory\b")
SCRIPT = re.compile(r"(?:\A|/)skills/[a-z0-9][a-z0-9-]*/scripts/[A-Za-z0-9][A-Za-z0-9_.-]*\.py\Z")
WORKLOAD_MODEL = "skills/qa-performance/references/workload-model.md"
FORMS = ("absolute", "resolved", "other")
# The launcher-call rule (``runs_launcher``): the launcher's path, the programs it is run by or through, and the shell
# syntax it reads.
LAUNCHER = re.compile(r"(?:\A|/)scripts/qa\.py\Z")
INTERPRETER = re.compile(r"\Apython(?:\d+(?:\.\d+)?)?\Z")
RUNNERS = re.compile(r"\A(?:python(?:\d+(?:\.\d+)?)?|node|ruby|perl)\Z")      # ``runs_program``'s interpreters
SHELLS = frozenset({"sh", "bash", "dash", "zsh", "ksh"})
KEYWORDS = frozenset({"!", "{", "if", "then", "elif", "else", "while", "until", "do", "exec", "command", "nohup", "time"})
DECLARES = frozenset({"export", "declare", "local", "readonly", "typeset"})
ASSIGNED = re.compile(r"\A([A-Za-z_][A-Za-z0-9_]*)=(.*)\Z", re.S)
EXPANSION = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
PUNCTUATION = ";&|()<>`\n"
# How the CLI opens the synthetic message that gives the model a loaded skill's text; the directory's name is the skill's.
SKILL_BASE = re.compile(r"\ABase directory for this skill: ([^\n]+)")
NESTING = 8


def _parsed(stdout: str) -> Tuple[List[Dict[str, Any]], int]:
    """``(events, unparsed)``: the JSON objects of the transcript, one per line, and how many lines that are not blank are
    not one (not JSON, or another JSON value). A line ends at a newline only, as ``jsonl.read_jsonl``'s do: a JSON string
    may hold other characters ``str.splitlines`` would end a line at."""
    found: List[Dict[str, Any]] = []
    unparsed = 0
    for line in stdout.split("\n"):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            item = None
        if isinstance(item, dict):
            found.append(item)
        else:
            unparsed += 1
    return found, unparsed


def events(stdout: str) -> List[Dict[str, Any]]:
    """The JSON objects of the transcript, one per line; a line that is not one is left out (``unparsed_lines`` counts it)."""
    return _parsed(stdout)[0]


def unparsed_lines(stdout: str) -> int:
    """How many lines of the transcript that are not blank are not one JSON object: a line damaged in the text, or by a
    byte outside a JSON string that decoding replaced. What such a line held is in no event, so no metric sees it."""
    return _parsed(stdout)[1]


def _blocks(event: Mapping[str, Any]) -> List[Dict[str, Any]]:
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def _text(content: Any) -> str:
    if isinstance(content, list):
        return "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict) and part.get("type") == "text")
    return content if isinstance(content, str) else ""


def _denied_ids(evs: List[Dict[str, Any]]) -> Set[str]:
    ids = {e.get("tool_use_id") for e in evs if e.get("type") == "system" and e.get("subtype") == "permission_denied"}
    for event in evs:
        if event.get("type") == "result" and isinstance(event.get("permission_denials"), list):
            ids |= {d.get("tool_use_id") for d in event["permission_denials"] if isinstance(d, dict)}
        if event.get("type") == "user":
            for block in _blocks(event):
                if block.get("type") == "tool_result" and block.get("is_error") is True \
                        and _text(block.get("content")).startswith(DENIED_RESULT):
                    ids.add(block.get("tool_use_id"))
    return {i for i in ids if isinstance(i, str)}


def _loaded_texts(evs: List[Dict[str, Any]]) -> Dict[str, str]:
    """The text the CLI loaded for each Skill call, by the call's id: each synthetic message goes to the earliest call of its
    thread that was answered without an error, names the skill its directory names, and has no text yet."""
    asked: Dict[str, str] = {}
    waiting: List[Tuple[Any, str, str]] = []
    texts: Dict[str, str] = {}
    for event in evs:
        thread = event.get("parent_tool_use_id")
        for block in _blocks(event):
            kind = (event.get("type"), block.get("type"))
            if kind == ("assistant", "tool_use") and block.get("name") == "Skill" and isinstance(block.get("input"), dict):
                asked[str(block.get("id"))] = str(block["input"].get("skill", "")).split(":")[-1]
            elif kind == ("user", "tool_result") and str(block.get("tool_use_id")) in asked and block.get("is_error") is not True:
                waiting.append((thread, asked[block["tool_use_id"]], block["tool_use_id"]))
            elif kind == ("user", "text") and event.get("isSynthetic") is True and isinstance(block.get("text"), str):
                base = SKILL_BASE.match(block["text"])
                named = (thread, posixpath.basename(base.group(1).strip().rstrip("/"))) if base else None
                entry = next((w for w in waiting if w[:2] == named), None)
                if entry is not None:
                    waiting.remove(entry)
                    texts[entry[2]] = block["text"]
    return texts


def _backgrounded(evs: List[Dict[str, Any]]) -> Set[str]:
    """The ids of the calls whose subagent the CLI started in the background."""
    return {e["tool_use_id"] for e in evs if e.get("type") == "system" and e.get("subtype") == "task_started"
            and e.get("task_type") == "local_agent" and e.get("is_backgrounded") is True and isinstance(e.get("tool_use_id"), str)}


def _background_reports(evs: List[Dict[str, Any]], started: Set[str]) -> Dict[str, Dict[str, Any]]:
    """``{"status", "text"}`` of each subagent that ran in the background and ended, by the id of the call that started it."""
    return {e["tool_use_id"]: {"status": e.get("status"), "text": e["summary"]} for e in evs
            if e.get("type") == "system" and e.get("subtype") == "task_notification" and isinstance(e.get("tool_use_id"), str)
            and e["tool_use_id"] in started and isinstance(e.get("summary"), str)}


def _all_seen(evs: List[Dict[str, Any]], call_id: Optional[str]) -> bool:
    """Whether the stream holds every call of the subagent that ``call_id`` started: no fewer calls of its thread, each id once,
    than its notification reports (``usage.tool_uses``). False when no notification came, or one does not give the number."""
    ended = [e.get("usage") for e in evs if e.get("type") == "system" and e.get("subtype") == "task_notification"
             and call_id is not None and e.get("tool_use_id") == call_id]
    counts = [usage.get("tool_uses") if isinstance(usage, dict) else None for usage in ended]
    seen = {block["id"] for e in evs if e.get("type") == "assistant" and e.get("parent_tool_use_id") == call_id
            for block in _blocks(e) if block.get("type") == "tool_use" and isinstance(block.get("id"), str)}
    return bool(counts) and all(type(count) is int and 0 <= count <= len(seen) for count in counts)


def tool_calls(stdout: str) -> List[Dict[str, Any]]:
    evs = events(stdout)
    denied = _denied_ids(evs)
    loaded, started = _loaded_texts(evs), _backgrounded(evs)
    reports = _background_reports(evs, started)
    results: Dict[str, Dict[str, Any]] = {}
    for event in evs:
        if event.get("type") != "user":
            continue
        interrupted = isinstance(event.get("tool_use_result"), dict) and event["tool_use_result"].get("interrupted") is True
        for block in _blocks(event):
            if block.get("type") == "tool_result" and isinstance(block.get("tool_use_id"), str):
                results.setdefault(block["tool_use_id"], {"text": _text(block.get("content")),
                                                          "is_error": block.get("is_error") is True,
                                                          "interrupted": interrupted})
    calls: List[Dict[str, Any]] = []
    for event in evs:
        if event.get("type") != "assistant":
            continue
        for block in _blocks(event):
            if block.get("type") != "tool_use":
                continue
            call_id = block.get("id") if isinstance(block.get("id"), str) else None
            result = results.get(call_id) if call_id else None
            refused = call_id in denied
            calls.append({"id": call_id, "name": block.get("name"),
                          "input": block.get("input") if isinstance(block.get("input"), dict) else {},
                          "subagent": event.get("parent_tool_use_id") is not None, "denied": refused,
                          "result": None if result is None else result["text"],
                          "is_error": None if result is None else result["is_error"],
                          "interrupted": bool(result and result["interrupted"]),
                          "executed": result is not None and not refused})
            if call_id in loaded:
                calls[-1]["loaded"] = loaded[call_id]
            if call_id in reports:
                calls[-1]["report"] = reports[call_id]
            asked = calls[-1]["name"] in ("Task", "Agent") and calls[-1]["input"].get("run_in_background") is True
            if (call_id in started or (asked and not refused)) and not _all_seen(evs, call_id):
                calls[-1]["calls_unseen"] = True
    return calls


def _exit_code(call: Mapping[str, Any]) -> Optional[int]:
    if not call["executed"]:
        return None
    found = EXIT_CODE.match(call["result"] or "")
    if found:
        return int(found.group(1))
    return 0 if call["is_error"] is False and not call["interrupted"] else None


def commands(stdout: str) -> List[Dict[str, Any]]:
    return [{"id": c["id"], "command": str(c["input"].get("command", "")), "executed": c["executed"],
             "exit_code": _exit_code(c), "denied": c["denied"], "output": c["result"], "subagent": c["subagent"]}
            for c in tool_calls(stdout) if c["name"] == "Bash"]


def final_message(stdout: str) -> str:
    result = next((e for e in reversed(events(stdout)) if e.get("type") == "result"), {})
    text = result.get("result")
    return text if isinstance(text, str) else ""


def _words(command: str) -> List[str]:
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


def script_path(command: str) -> Optional[str]:
    """The first word of ``command`` that names a skill's script (``skills/<skill>/scripts/<name>.py``), or None."""
    return next((word for word in _words(command) if SCRIPT.search(word)), None)


# -- the launcher-call rule -------------------------------------------------------------------------------------------

def _shell_tokens(command: str) -> Optional[List[str]]:
    """The words and operator runs of ``command`` (``shlex`` with the shell's operator characters ``PUNCTUATION``, no
    comment syntax, a backslash-newline removed); None when ``shlex`` cannot split it (an unclosed quote)."""
    lexer = shlex.shlex(command.replace("\\\n", ""), posix=True, punctuation_chars=PUNCTUATION)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return None


def _operator(token: str) -> Optional[str]:
    """``redirection`` or ``separator`` for an operator run, None for a word."""
    if not token or not set(token) <= set(PUNCTUATION):
        return None
    return "redirection" if set(token) <= set("<>&") and ("<" in token or ">" in token) else "separator"


def _expand(word: str, names: Mapping[str, str]) -> str:
    """``word`` with each ``$NAME`` and ``${NAME}`` the command assigned replaced by its value; any other left as written."""
    return EXPANSION.sub(lambda found: names.get(found.group(1) or found.group(2), found.group(0)), word)


def _names_launcher(word: str) -> bool:
    """Whether ``word``, or one of its blank-separated parts, is a path to the launcher (``LAUNCHER``)."""
    return any(LAUNCHER.search(part) for part in [word] + word.split())


class _Target:
    """What the rule looks for: ``is_program`` (a program word that is it), ``names`` (a word, or one of its blank-separated
    parts, that names it) and ``interpreters`` (the programs whose words are read for it)."""

    def __init__(self, is_program: Callable[[str], bool], names: Callable[[str], bool], interpreters: Any) -> None:
        self.is_program, self.names, self.interpreters = is_program, names, interpreters


_LAUNCHER_TARGET = _Target(lambda word: bool(LAUNCHER.search(word)), _names_launcher, INTERPRETER)


def _runs(command: str, names: MutableMapping[str, str], depth: int, target: _Target = _LAUNCHER_TARGET) -> bool:
    tokens = _shell_tokens(command) if depth < NESTING else None
    if tokens is None:                      # not split (or nested too deep): any word that names the target counts
        return any(target.names(word.strip("'\"")) for word in command.split())
    segment: List[str] = []
    for token in tokens + [";"]:
        if _operator(token) == "separator":
            if _simple_runs(segment, names, depth, target):
                return True
            segment = []
        else:
            segment.append(token)
    return False


def _simple_runs(tokens: Sequence[str], names: MutableMapping[str, str], depth: int,
                 target: _Target = _LAUNCHER_TARGET) -> bool:
    """Whether one simple command runs ``target``; assignments that stand alone are kept in ``names`` for the rest."""
    words: List[str] = []
    redirected = False
    for at, token in enumerate(tokens):
        if redirected:
            redirected = False               # a redirection's target is no word of the command
        elif _operator(token) == "redirection":
            redirected = True
        elif not (token.isdigit() and at + 1 < len(tokens) and _operator(tokens[at + 1]) == "redirection"):
            words.append(token)              # (a file-descriptor number belongs to its redirection)
    if any(("$(" in word or "`" in word) and _runs(word, dict(names), depth + 1, target) for word in words):
        return True                          # a command substitution runs its text
    at, assigned = 0, {}
    while at < len(words) and ASSIGNED.match(words[at]):
        name, value = ASSIGNED.match(words[at]).groups()
        assigned[name] = _expand(value, names)
        at += 1
    if at == len(words):
        names.update(assigned)               # NAME=value alone sets the variable for the rest of the command
        return False
    return _program_runs(words[at:], names, depth, target)


def _program_runs(words: List[str], names: MutableMapping[str, str], depth: int,
                  target: _Target = _LAUNCHER_TARGET) -> bool:
    words, at, expansions = list(words), 0, 0
    while at < len(words):
        value = _expand(words[at], names)
        if value != words[at] and expansions < NESTING:
            words[at:at + 1] = value.split()     # an expansion the command assigned splits at blanks, as unquoted
            expansions += 1
            continue
        if value in KEYWORDS:
            at += 1
        elif value == "env":
            at += 1
            while at < len(words) and (words[at].startswith("-") or ASSIGNED.match(words[at])):
                at += 1
        elif value == "timeout":
            at += 1
            while at < len(words) and words[at].startswith("-"):
                at += 1
            at += 1                              # its duration
        else:
            break
    if at >= len(words):
        return False
    program, args = words[at], words[at + 1:]
    name = posixpath.basename(program)
    expanded = [_expand(word, names) for word in args]
    if target.is_program(program):
        return True                              # run directly
    if target.interpreters.match(name):
        return any(target.names(word) for word in expanded)    # its script, or a word after options with arguments
    if name in DECLARES:
        for word in expanded:
            found = ASSIGNED.match(word)
            if found:
                names[found.group(1)] = found.group(2)
        return False
    if name in SHELLS:
        for number, word in enumerate(args):
            if word.startswith("-") and not word.startswith("--") and "c" in word[1:]:
                return number + 1 < len(args) and _runs(args[number + 1], dict(names), depth + 1, target)
            if not word.startswith(("-", "+")):
                return target.names(expanded[number])           # the script file the shell runs
        return False
    if name == "eval":
        return _runs(" ".join(expanded), dict(names), depth + 1, target)
    return False


def runs_launcher(command: str) -> bool:
    """Whether ``command`` runs a skill's launcher (the module's docstring gives the rule and the path forms)."""
    return _runs(command, {}, 0, _LAUNCHER_TARGET)


def _is_path_to(word: str, program: str) -> bool:
    path = posixpath.normpath(word) if word else word
    return path == program or path.endswith("/" + program)


def runs_program(command: str, program: str) -> bool:
    """Whether ``command`` runs ``program``, read by the launcher-call rule with ``program`` in the launcher's place (the
    module's docstring says how a word names it and which interpreters count)."""
    wanted = posixpath.normpath(program) if program else ""
    if not wanted or wanted in (".", "/"):
        return False

    def names(word: str) -> bool:
        return any(_is_path_to(part, wanted) for part in [word] + word.split())

    return _runs(command, {}, 0, _Target(lambda word: _is_path_to(word, wanted), names, RUNNERS))


def launcher_called(commands: Iterable[Mapping[str, Any]]) -> bool:
    """Whether an executed Bash call of ``commands`` (``commands(stdout)``) runs the launcher (``runs_launcher``), whatever
    its result: a launcher start that failed counts too (fail closed)."""
    return any(c.get("executed") is True and isinstance(c.get("command"), str) and runs_launcher(c["command"])
               for c in commands)


def suite_absent(stdout: str, suite_skills: Iterable[str]) -> bool:
    """Whether every start event of the session shows that the suite was not installed (the module's docstring gives the rule)."""
    starts = [e for e in events(stdout) if e.get("type") == "system" and e.get("subtype") == "init"]
    names = set(suite_skills)
    for start in starts:
        if not isinstance(start.get("plugins"), list) or not isinstance(start.get("skills"), list):
            return False
        listed = [start.get(field) for field in ("plugins", "skills", "slash_commands", "agents")]
        if PLUGIN_NAME in json.dumps(listed) or names & {name for name in start["skills"] if isinstance(name, str)}:
            return False
    return bool(starts)


def path_form(path: str, plugin: Mapping[str, Any]) -> str:
    """``absolute`` (under the staged plugin's directory as given), ``resolved`` (under its resolved path) or ``other``."""
    for form, root in (("absolute", plugin.get("dir")), ("resolved", plugin.get("resolved"))):
        if isinstance(root, str) and root and path.startswith(root.rstrip("/") + "/"):
            return form
    return "other"


def observations(stdout: str, end: Mapping[str, Any], suite_skills: Iterable[str]) -> Dict[str, Any]:
    calls = tool_calls(stdout)
    suite = set(suite_skills)
    plugin = end.get("plugin") if isinstance(end.get("plugin"), dict) else {}
    bash = [c for c in calls if c["name"] == "Bash"]
    scripts = {kind: {form: {"calls": 0, "denied": 0} for form in FORMS} for kind in ("launcher", "entry_script")}
    for call in bash:
        path = script_path(str(call["input"].get("command", "")))
        if path is None:
            continue
        kind = "launcher" if posixpath.basename(path) == "qa.py" else "entry_script"
        counts = scripts[kind][path_form(path, plugin)]
        counts["calls"] += 1
        counts["denied"] += 1 if call["denied"] else 0
    skill_calls = [c for c in calls if c["name"] == "Skill"]

    def in_suite(call: Mapping[str, Any]) -> bool:
        name = str(call["input"].get("skill", ""))
        return name.startswith(PLUGIN_NAME + ":") or name in suite

    def names_model(path: str) -> bool:
        path = posixpath.normpath(path)
        return path == WORKLOAD_MODEL or path.endswith("/" + WORKLOAD_MODEL)

    reads = [c for c in calls if c["name"] == "Read" and names_model(str(c["input"].get("file_path", "")))]
    return {
        "bash": {"calls": len(bash), "denied": sum(1 for c in bash if c["denied"]),
                 "not_found": sum(1 for c in bash if c["executed"] and c["is_error"] and NOT_FOUND.search(c["result"] or ""))},
        "scripts": scripts,
        "skills": {"suite": sum(1 for c in skill_calls if in_suite(c)),
                   "non_suite": sum(1 for c in skill_calls if not in_suite(c)),
                   "denied": sum(1 for c in skill_calls if c["denied"])},
        "workload_model": {"read_calls": len(reads),
                           "bash_calls": sum(1 for c in bash if "qa-performance/references/workload-model.md"
                                             in str(c["input"].get("command", "")))},
        "tools_beyond_allow": end.get("tools_beyond_allow"),
    }
