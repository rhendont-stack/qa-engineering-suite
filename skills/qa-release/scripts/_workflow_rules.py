"""The six rules of ``workflow_scan.py``, applied to the nodes ``_workflow_yaml.py`` read. A rule reads only what the reader
read. ``scan_workflow`` takes the script's ``test_command_end`` as an argument, because that helper is copied word for word
into ``release_check.py`` and so stays in ``workflow_scan.py``. ``workflow_scan.py`` loads this module from its own folder
and ``--copy-to-work`` copies it beside the script."""
from __future__ import annotations

import re
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True  # no compiled code beside the launcher or in _kernel/: the guard hook's pass-through needs none
import _workflow_yaml  # noqa: F401  (loaded first, so a missing sibling is one clear error)
from _workflow_yaml import Mapping, Node, Scalar, Sequence_

RULES: Dict[str, Dict[str, Any]] = {
    "unpinned-action": {"cwe": ["CWE-829"], "text": "An action or reusable workflow is referenced by a tag or branch, not a commit SHA"},
    "pr-target-head-checkout": {"cwe": ["CWE-829"],
                                "text": "A pull_request_target or workflow_run workflow checks out the pull request's code"},
    "expression-in-run": {"cwe": ["CWE-94"], "text": "An expression another person controls is written into a run script"},
    "tests-allowed-to-fail": {"cwe": [], "text": "A failing test run does not fail the job"},
    "secret-echoed": {"cwe": ["CWE-532"], "text": "A secret is written to the job log"},
    "excessive-permissions": {"cwe": ["CWE-250"], "text": "The job token gets more permissions than the jobs need"},
}
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
HEAD_REF = re.compile(r"github\.event\.pull_request\.head\.|github\.head_ref|github\.event\.workflow_run\.head_|refs/pull/")
PR_CHECKOUT = re.compile(r"\bgh\s+pr\s+checkout\b|refs/pull/")
FETCH_WORD = re.compile(r"\bfetch\b")
PULL_PATH = re.compile(r"\bpull/")
UNSAFE_CONTEXT = re.compile(r"\bgithub\.event\.[\w.\-\[\]'\"*]+|\bgithub\.head_ref\b|\binputs\.[\w\-]+")
SAFE_FIELD = re.compile(r"(?:^|[._])(?:number|id|sha|ids|count|created_at|updated_at|run_attempt|run_number)$")
MASKED = re.compile(r"\|\|\s*(?:true\b|:(?=\s|$|;)|exit\s+0\b)")
PRINTS = re.compile(r"(?:^|[;&|(`]\s*|\$\(\s*)(?:echo|printf)\b")
PRINT_STOP = re.compile(r"[;&|](?![|&])")
VARIABLE = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
DUMPS = re.compile(r"(?:^|[;&|(]\s*)(?:printenv|env)\s*(?:$|[;&|)>])")
SECRETS_WORD = re.compile(r"\bsecrets\.")
PRIVILEGED_TRIGGERS = ("pull_request_target", "workflow_run")


def result(rule: str, uri: str, line: int, message: str, approximate: bool = False, related: Optional[List[int]] = None) -> Dict[str, Any]:
    return {"rule": rule, "path": uri, "line": line, "message": message, "cwe": RULES[rule]["cwe"], "approximate": approximate,
            "related": related or []}


def scalar(node: Optional[Node]) -> Optional[Scalar]:
    return node if isinstance(node, Scalar) and node.value is not None else None


def mapping(node: Optional[Node]) -> Optional[Mapping]:
    return node if isinstance(node, Mapping) else None


def entries(node: Optional[Node]) -> List[Node]:
    return node.items if isinstance(node, Sequence_) else []


def triggers(doc: Mapping) -> Dict[str, int]:
    on = doc.get("on")
    line = doc.key_line("on") or 1
    if isinstance(on, Scalar) and on.value:
        return {on.value: on.line}
    if isinstance(on, Sequence_):
        return {item.value: item.line for item in on.items if isinstance(item, Scalar) and item.value}
    if isinstance(on, Mapping):
        return {name: key_line for name, key_line, _ in on.items}
    return {} if on is None else {"?": line}


def expressions(content: str) -> List[str]:
    """The text inside each ``${{ ... }}`` of a line, in order; each one closes at the first ``}}`` after its opener."""
    found = []
    position = 0
    while True:
        start = content.find("${{", position)
        if start < 0:
            return found
        end = content.find("}}", start + 3)
        if end < 0:
            return found
        found.append(content[start + 3:end])
        position = end + 2


def secret_expression(text: str) -> bool:
    """Whether a ``${{`` opener is followed by ``secrets.`` before the next ``}``. The first opener of a stretch with no ``}``
    is searched to that stretch's end, which covers every later opener in it."""
    position = 0
    while True:
        start = text.find("${{", position)
        if start < 0:
            return False
        close = text.find("}", start + 3)
        end = len(text) if close < 0 else close
        if SECRETS_WORD.search(text, start + 3, end):
            return True
        if close < 0:
            return False
        position = close + 1


def fetches_pr(content: str) -> bool:
    """``gh pr checkout``, a ``refs/pull/`` reference, or a ``fetch`` with ``pull/`` after it on the line."""
    if PR_CHECKOUT.search(content):
        return True
    fetch = FETCH_WORD.search(content)
    return bool(fetch and PULL_PATH.search(content, fetch.end()))


def secret_env(*scopes: Optional[Node]) -> Dict[str, int]:
    """Variables set from ``secrets`` in the given ``env`` mappings, outermost first (an inner scope overrides)."""
    names: Dict[str, int] = {}
    for scope in scopes:
        env = mapping(scope)
        if env is None:
            continue
        for name, line, value in env.items:
            text = scalar(value)
            if text is not None and secret_expression(text.value or ""):
                names[name] = line
            else:
                names.pop(name, None)
    return names


def is_true(node: Optional[Node]) -> Optional[int]:
    text = scalar(node)
    return text.line if text is not None and text.style == "plain" and text.value.lower() == "true" else None


def expression_problems(text: Scalar) -> List[Tuple[int, str]]:
    found = []
    for line, content in text.lines:
        for inside in expressions(content):
            for read in UNSAFE_CONTEXT.findall(inside):
                if read.startswith("github.event.") and SAFE_FIELD.search(read.rstrip(".")):
                    continue
                found.append((line, read))
                break
    return found


def step_rules(uri: str, step: Mapping, scopes: Tuple[Optional[Node], ...], privileged: Dict[str, int],
               results: List[Dict[str, Any]], test_command_end: Callable[[str], Optional[int]]) -> bool:
    """The rules that read one step (``scopes``: the workflow's and the job's ``env``); whether it runs a test command."""
    uses = scalar(step.get("uses"))
    if uses is not None:
        unpinned(uri, uses, results)
    run = scalar(step.get("run"))
    with_ = mapping(step.get("with"))
    if uses is not None and privileged and re.match(r"actions/checkout@", uses.value or "") and with_ is not None:
        for name in ("ref", "repository"):
            value = scalar(with_.get(name))
            if value is not None and HEAD_REF.search(value.value or ""):
                trigger, line = sorted(privileged.items(), key=lambda item: item[1])[0]
                results.append(result("pr-target-head-checkout", uri, value.line,
                                      "a %s workflow (trigger at line %d) checks out the pull request's code: %s reads %s"
                                      % (trigger, line, name, value.value), related=[line]))
                break
    scripts = [run] if run is not None else []
    if uses is not None and re.match(r"actions/github-script@", uses.value or "") and with_ is not None and scalar(with_.get("script")):
        scripts.append(scalar(with_.get("script")))   # type: ignore[arg-type]
    for script in scripts:
        for line, read in expression_problems(script):
            results.append(result("expression-in-run", uri, line, "the expression ${{ %s }} is written into the script before the "
                                                                  "shell reads it" % read))
    tests = False
    if run is not None:
        env = secret_env(*(scopes + (step.get("env"),)))
        reported_fetch = False
        for line, content in run.lines:
            end = test_command_end(content)
            if end is not None:
                tests = True
                if MASKED.search(content, end):
                    results.append(result("tests-allowed-to-fail", uri, line, "the test command's failure is masked on its line"))
            if privileged and not reported_fetch and fetches_pr(content):
                trigger, trigger_line = sorted(privileged.items(), key=lambda item: item[1])[0]
                results.append(result("pr-target-head-checkout", uri, line, "a %s workflow (trigger at line %d) fetches or checks "
                                                                            "out a pull request in a run script" % (trigger, trigger_line),
                                      related=[trigger_line]))
                reported_fetch = True
            echoed = secret_printed(content, env)
            if echoed:
                results.append(result("secret-echoed", uri, line, echoed))
        flag = is_true(step.get("continue-on-error"))
        if tests and flag is not None:
            results.append(result("tests-allowed-to-fail", uri, flag, "continue-on-error is true on a step that runs the tests"))
    return tests


def secret_printed(content: str, env: Dict[str, int]) -> Optional[str]:
    """What a print command on the line writes to the log from a secret, or None. A print command runs from ``echo`` or
    ``printf`` to the next command separator; a later print word inside that command is part of it and is not read again."""
    covered = -1
    for match in PRINTS.finditer(content):
        if match.start() < covered:
            continue
        stop = PRINT_STOP.search(content, match.end())
        covered = stop.start() if stop else len(content)
        command = content[match.start():covered]
        if secret_expression(command):
            return "a secrets expression is printed to the log"
        named = {braced or bare for braced, bare in VARIABLE.findall(command)}
        for name in env:
            if name in named:
                return "the variable %s, set from a secret, is printed to the log" % name
    if env and DUMPS.search(content):
        return "the whole environment, which holds %s set from a secret, is printed to the log" % ", ".join(sorted(env))
    return None


def unpinned(uri: str, uses: Scalar, results: List[Dict[str, Any]]) -> None:
    ref = uses.value or ""
    if ref.startswith("./") or ref.startswith("../"):
        return
    if ref.startswith("docker://"):
        if not DIGEST.search(ref):
            results.append(result("unpinned-action", uri, uses.line, "the container image %s is not pinned by an @sha256 digest" % ref[9:]))
        return
    name, _, version = ref.rpartition("@")
    if not name:
        results.append(result("unpinned-action", uri, uses.line, "%s names no version at all" % ref))
    elif not SHA.fullmatch(version):
        results.append(result("unpinned-action", uri, uses.line, "%s is referenced by %s, a tag or branch that can be moved, not by a "
                                                                 "full commit SHA" % (name, version)))


def permission_rules(uri: str, doc: Mapping, jobs: Optional[Mapping], privileged: Dict[str, int], results: List[Dict[str, Any]]) -> None:
    def writes(node: Optional[Node]) -> List[Tuple[str, int]]:
        perms = mapping(node)
        if perms is None:
            return []
        return [(name, value.line) for name, _l, value in perms.items if scalar(value) and scalar(value).value == "write"]  # type: ignore[union-attr]

    top = doc.get("permissions")
    if scalar(top) is not None and scalar(top).value in ("write-all",):   # type: ignore[union-attr]
        results.append(result("excessive-permissions", uri, top.line, "permissions: write-all gives every job every write scope"))  # type: ignore[union-attr]
    for name, line in writes(top):
        why = "in a %s workflow" % "/".join(sorted(privileged)) if privileged else "at the workflow level, so every job gets it"
        results.append(result("excessive-permissions", uri, line, "the %s write scope is granted %s" % (name, why)))
    if jobs is None:
        return
    for job_name, job_line, job in jobs.items:
        job_map = mapping(job)
        if job_map is None:
            continue
        own = job_map.get("permissions")
        if scalar(own) is not None and scalar(own).value == "write-all":   # type: ignore[union-attr]
            results.append(result("excessive-permissions", uri, own.line, "permissions: write-all gives job %s every write scope" % job_name))  # type: ignore[union-attr]
        if privileged:
            for name, line in writes(own):
                results.append(result("excessive-permissions", uri, line, "the %s write scope is granted in a %s workflow"
                                      % (name, "/".join(sorted(privileged)))))
        if top is None and own is None and job_map.get("uses") is None:
            results.append(result("excessive-permissions", uri, job_line, "job %s declares no permissions and the workflow none, so "
                                                                         "it gets the repository's default token permissions" % job_name,
                                  approximate=True))


def scan_workflow(uri: str, doc: Node, results: List[Dict[str, Any]], test_command_end: Callable[[str], Optional[int]]) -> None:
    if not isinstance(doc, Mapping):
        return
    privileged = {name: line for name, line in triggers(doc).items() if name in PRIVILEGED_TRIGGERS}
    jobs = mapping(doc.get("jobs"))
    permission_rules(uri, doc, jobs, privileged, results)
    for _name, _line, job in (jobs.items if jobs is not None else []):
        job_map = mapping(job)
        if job_map is None:
            continue
        uses = scalar(job_map.get("uses"))
        if uses is not None:
            unpinned(uri, uses, results)
        runs_tests = False
        for step in entries(job_map.get("steps")):
            step_map = mapping(step)
            if step_map is not None:
                runs_tests = step_rules(uri, step_map, (doc.get("env"), job_map.get("env")), privileged, results,
                                       test_command_end) or runs_tests
        flag = is_true(job_map.get("continue-on-error"))
        if runs_tests and flag is not None:
            results.append(result("tests-allowed-to-fail", uri, flag, "continue-on-error is true on a job that runs the tests"))

