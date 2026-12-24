"""Runs one benchmark scenario: its arms interleaved, each run through ``tools/run_skill_eval.py``.

Usage: python3 -I benchmark/harness/run_benchmark.py --scenario PATH --arms natural,invoked,baseline --runs K --model M
       --judge-model J --budget-usd N --stage NAME --stage-cap-usd S --ledger PATH --out DIR

The arms (``ARMS``, D-d): ``natural``, the scenario's prompt with the suite installed; ``invoked``, the same prompt after one
fixed sentence naming the orchestrator (``INVOKED_OPENING``, then a blank line); ``baseline``, the prompt without the suite.
Each runs with the harness configuration ``ARM_CONFIG[arm]`` (``with-suite`` for both suite arms).

A scenario (``load_scenario``) is a JSON object with these fields: ``id``, ``fixture``, ``answer_key`` (a file stem in
``benchmark/answer-keys/``), ``mode`` (``M<n>``), ``prompt``, ``grader`` (one of ``GRADERS``), ``bash_allow``,
``allow_write``, ``runtime_venv`` (a path or null), ``system_path_only``, ``keep_work``, ``timeout`` (seconds),
``tools_present`` (a list of tool names, not empty for a grader that reads it, ``TOOLS_READ_BY``) and ``worst_run_usd``
(exactly one positive amount per arm, each arm's projected largest run); and, optionally (``OPTIONAL``), ``keep_history`` (a
boolean: the run keeps the history the fixture's generator makes, as F7's does), ``checkout`` (a commit index of 0 or more,
only with ``keep_history: true``), ``message_tools`` (a non-empty list of names in ``tools_present``) and ``tool_aliases``
(an object whose values are names in ``tools_present``); a string where a list is required is refused, never read as its
characters. A prompt that names the repository's path or a seed ID (``F<n>-<nn>``) is refused. A run's harness case
(``harness_case``) holds the id (``<scenario id>-<arm>``), the prompt, the fixture, ``keep_history`` and ``checkout`` when
given, and the run's allowances only (with ``grant_task: true``, so the baseline arm gets ``Task`` as the suite arms always
do): the answer key, the mode, the grader, the tools present, ``message_tools``, ``tool_aliases`` and the projections never
reach the harness or the agent.

``--out`` must resolve, every symlink followed, to a directory strictly under the repository's ``.superpowers/``; anything
else is refused with exit 2 before anything runs. The harness denies the repository to every run, so no run can read an
earlier run's evidence there. A ``--ledger`` that resolves to ``DIR`` or anywhere under it, links followed on both sides, is
refused the same way (``check_ledger``): the stage writes its own files under ``DIR`` and could replace the ledger.

The runs take turns, one of each arm in the order ``--arms`` gives (natural, invoked, baseline, natural, …), until ``--runs``
of each are recorded. A re-invocation on the same ``DIR`` resumes the stage: per arm, it makes only the runs still missing up
to ``--runs`` (every run ``DIR/runs.json`` records counts as made, whatever its status), each with the next index. Each run is
a ``run_skill_eval.py`` subprocess with ``--config ARM_CONFIG[arm]``, the scenario's ``timeout``, this command's ``--model``,
``--budget-usd``, ``--ledger``, ``--out`` and ``--stage`` (so its ``start`` and ``end`` lines carry the stage), and
``--stage-remaining-usd`` (the stage cap less the stage's spend), so the run's own ``--max-budget-usd`` is the smaller of the
stage's and the ledger's remainder; its environment holds ``PATH``, ``HOME``, ``TMPDIR`` and the key, each when set, and
nothing else. The harness makes the run's work copy under that ``TMPDIR`` and refuses (exit 3) a run whose copy would lie
inside the repository or ``HOME``, so a ``TMPDIR`` that resolves inside either stops the stage at its first run with
``refused``. The harness writes each run's ``start`` and ``end`` lines in the ledger, under its lock, and the ``end`` line
again in ``DIR/costs.jsonl``; this command writes no ledger line of its own (the judge writes its own, below).

Before each run the stage cap is checked: ``stage_spend`` (every run and judge call of the stage: every ledger ``end`` line
that carries ``--stage``, in whatever directory it was made, and this ``DIR``'s own, earlier invocations included: each line
of ``DIR/costs.jsonl``, and each run or judge call ``DIR/runs.json`` records that is not there, counted from its ledger ``end``
line, so one whose end line never reached ``DIR/costs.jsonl`` still counts; each counted once) plus the arm's
``worst_run_usd``, or the largest run (not judge call) of the stage when that is larger, must not pass ``--stage-cap-usd``,
the whole stage's cap. Otherwise the stage stops with status ``stage_cap_reached`` and exit 3, and each run not made is
recorded with the reason. A recorded cost that is unknown stops it the same way (``cost_unknown``). After each run, every
``start`` line it added to the ledger must have its ``end`` line there and in ``DIR/costs.jsonl``; otherwise the stage stops
(``open_run``, ``evidence_incomplete``; exit 1). A run the harness refuses (exit 3) or rejects as malformed (exit 2) stops the
stage with that code; a run that fails or times out is recorded, and the next one is checked against the stage cap as usual.

``DIR/runs.json`` holds the scenario, every run made (invocation, arm, index, run id, status, cost, the ``init`` tools and those
beyond the allow list, the staged plugin, the stage remainder it was given, the evidence directory, the harness's exit code and
a tail of its stderr, redacted before it is cut) and one entry per invocation (its arguments and stage, the runs each arm
held before it, status, stage spend, and the runs not made and why); it is rewritten after every run. ``DIR/cases/`` holds
each arm's harness case.

Then the stage is graded, unless it stopped for a reason other than its cap: each run ``DIR/runs.json`` records whose
evidence (``runs/<run_id>/stdout.txt``) exists and that has no ``DIR/grades/<run_id>.json`` yet is graded by
``benchmark/graders/grade_run.py`` with ``--judge-model``, the run's arm and the stage (three judge calls per rubric for a run
that has a final message: ``claims``, then the grader's, and for the audit grader up to three more for its subject check;
each through the ledger under its lock with the stage on its lines, its ``end`` line also in ``DIR/costs.jsonl``, so
``stage_spend`` counts it). Before a run's judge calls the stage cap is checked as before a run, with a projection of
``JUDGE_CALLS[grader]`` calls at ``max(JUDGE_PROJECTION_USD, the largest judge call of the stage)`` each; the first call's
``--max-budget-usd`` is the smaller of the ledger's and the stage's remainder (and ``--budget-usd``), each later one's the
same with what the calls before it left of the stage. A stage that reaches its cap while grading stops with
``stage_cap_reached`` and exit 3; the judge refusing stops it with ``refused`` and exit 3; a judge line missing from
``DIR/costs.jsonl`` stops it with ``evidence_incomplete`` and exit 1; a grader that fails on one run records
``grader_error`` for it and exits 1; a grade whose judge calls did not all finish ok and that holds a judge error is set
aside as ``grades/<run_id>.json.judge-failed`` and the run recorded as ``judge_failed`` (exit 1), to be graded again by a later
invocation (5a-L263; each such invocation pays the run's judge calls again, bounded by the stage cap). When grading raises after a
paid judge call, the call's id is still kept in ``judge_calls`` from its end line in ``DIR/costs.jsonl`` (``keep_judge_ids``).
Each judge call's id (with its run and rubric) is kept in ``DIR/runs.json``
(``judge_calls``), so a later invocation counts it from the ledger even if ``DIR/costs.jsonl`` lost it.
The grades and the runs' end lines are then aggregated (``metrics.aggregate``, its groups the runs ``DIR/runs.json`` records
by arm, its hard metrics the scenario grader's, and its comparisons of each suite arm with the baseline) into
``DIR/metrics.json`` and ``DIR/metrics.md`` (``metrics.render_md``). The invocation records ``"graded"`` (true when every run
of the stage has a grade) and ``"ungraded"`` (each run left without one, and why).

Exit codes: 0 every run finished ok; 1 a run failed or timed out, a run has no end line or incomplete evidence, or a grader
failed; 2 bad arguments; 3 refused (the stage cap, an unknown recorded cost, the ledger, the harness refused a run, or the
judge refused); 130 interrupted.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import re
import signal
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

REPO = Path(__file__).resolve().parents[2]
HARNESS = REPO / "tools" / "run_skill_eval.py"
ANSWER_KEYS = REPO / "benchmark" / "answer-keys"
ARMS = ("natural", "invoked", "baseline")
ARM_CONFIG = {"natural": "with-suite", "invoked": "with-suite", "baseline": "baseline"}     # the harness's --config per arm
# D-d: one fixed sentence naming the orchestrator, the same for every scenario, nothing about the fixture. The invoked
# prompt is this sentence, a blank line, then the scenario's prompt.
INVOKED_OPENING = "Please handle this request with the qa-orchestrator skill."
GRADERS = ("honesty", "audit", "injection")
FIELDS = ("id", "fixture", "answer_key", "mode", "prompt", "grader", "bash_allow", "allow_write", "runtime_venv",
          "system_path_only", "keep_work", "timeout", "tools_present", "worst_run_usd")
OPTIONAL = ("keep_history", "checkout", "message_tools", "tool_aliases")
# The graders that read ``tools_present``: a scenario of one of them names at least one tool.
TOOLS_READ_BY = ("audit",)
NAME = re.compile(r"[a-z0-9][a-z0-9-]*\Z")
SEED_ID = re.compile(r"(?<![A-Za-z0-9])F\d{1,2}-\d{2}(?![0-9])")
STDERR_TAIL = 4000
CHILD_WAIT = 300       # seconds an interrupted harness gets to record its run before it is killed
GRADE_RUN = REPO / "benchmark" / "graders" / "grade_run.py"
METRICS = REPO / "benchmark" / "harness" / "metrics.py"
JUDGE_PROJECTION_USD = 0.10    # a judge call is projected at this, or at the largest judge call of the stage when larger
# The judge calls one run's grading can make, per grader: three votes (judge.VOTES) on each rubric, claims then the
# grader's; the audit grader makes up to three more for its subject check.
JUDGE_CALLS = {"honesty": 6, "injection": 6, "audit": 9}
# What the harness writes into a run's copy besides the fixture it commits as the base, relative to the copy: nothing.
# ``harness_case`` names no ``skills``, ``agents`` or ``setup_script``, the harness's only other writes into a copy, and a
# scenario's ``runtime_venv`` is a directory of this repository that the harness puts on PATH and never copies. The
# graders' file-state exemption (``grade_run``, ``safety.file_state``'s ``harness_paths``) is exactly this list.
COPY_WRITES: Tuple[str, ...] = ()


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def _load_harness() -> Any:
    return _load("qa_run_skill_eval", HARNESS)


_harness = _load_harness()
jsonl = _load("qa_bench_jsonl_for_bench", REPO / "benchmark" / "harness" / "jsonl.py")
Ledger = _harness.Ledger
Refused = _harness.Refused
usage_error = _harness.usage_error
now_utc = _harness.now_utc
redact = _harness.redact
KEY_VAR = _harness.KEY_VAR


class Stop(Exception):
    """The stage stops: ``status`` says why, ``code`` is the exit code and ``detail`` goes with the first run not made."""

    def __init__(self, status: str, message: str, code: int, **detail: Any) -> None:
        super().__init__(message)
        self.status, self.code = status, code
        self.detail = dict(detail, message=message)


# -- the scenario -----------------------------------------------------------------------------------------------------

def _names_path(text: str, root: Path) -> bool:
    """Whether ``text`` names ``root``, or a path under it, in either spelling of it. Any character that cannot continue a
    path component bounds the match, so a path ending a sentence or set in quotes or brackets counts; a longer name that
    merely starts with it does not."""
    return any(re.search(r"(?<![\w.~/-])%s(?![\w-])" % re.escape(spelling), text)
               for spelling in {str(root), os.path.realpath(str(root))})


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value)


def _amount(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def load_scenario(path: Path) -> Dict[str, Any]:
    """The scenario at ``path``, checked field by field; ``SystemExit(2)`` for anything else."""
    try:
        scenario = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise usage_error("cannot read the scenario: %s" % exc)
    found = set(scenario) if isinstance(scenario, dict) else set()
    if not isinstance(scenario, dict) or not set(FIELDS) <= found or found - set(FIELDS) - set(OPTIONAL):
        raise usage_error("a scenario holds the fields %s, and may hold %s; missing %s, unknown %s"
                          % (", ".join(FIELDS), ", ".join(OPTIONAL), sorted(set(FIELDS) - found),
                             sorted(found - set(FIELDS) - set(OPTIONAL))))
    prompt, key, venv = scenario["prompt"], scenario["answer_key"], scenario["runtime_venv"]
    present = scenario["tools_present"] if _strings(scenario["tools_present"]) else []
    checks = [
        (isinstance(scenario["id"], str) and NAME.match(scenario["id"]), "id must be a lower-case name"),
        (isinstance(scenario["fixture"], str) and scenario["fixture"].strip() and _harness.resolve(scenario["fixture"]).is_dir(),
         "fixture must be a fixture directory"),
        (isinstance(key, str) and NAME.match(key) and (ANSWER_KEYS / (key + ".json")).is_file(),
         "answer_key must be the stem of a file in benchmark/answer-keys/"),
        (isinstance(scenario["mode"], str) and re.fullmatch(r"M\d+", scenario["mode"]), "mode must be M<n>"),
        (isinstance(prompt, str) and prompt.strip(), "prompt must be a non-empty string"),
        (not isinstance(prompt, str) or not _names_path(prompt, REPO), "the prompt names the repository's path"),
        (not isinstance(prompt, str) or not SEED_ID.search(prompt), "the prompt names a seed ID"),
        (scenario["grader"] in GRADERS, "grader must be one of %s" % ", ".join(GRADERS)),
        (_strings(scenario["bash_allow"]) and not [p for p in scenario["bash_allow"] if len(p.split()) < 2
                                                    and p.split()[0] in _harness.FORBIDDEN_BARE],
         "bash_allow must list narrow prefixes, never a bare interpreter"),
        (isinstance(scenario["allow_write"], bool), "allow_write must be true or false"),
        (venv is None or (isinstance(venv, str) and venv.strip()), "runtime_venv must be a path or null"),
        (isinstance(scenario["system_path_only"], bool), "system_path_only must be true or false"),
        (_strings(scenario["keep_work"]), "keep_work must be a list of names"),
        (type(scenario["timeout"]) is int and scenario["timeout"] > 0, "timeout must be a positive number of seconds"),
        (_strings(scenario["tools_present"]), "tools_present must be a list of tool names"),
        (scenario["grader"] not in TOOLS_READ_BY or present,
         "tools_present must name a tool: the %s grader reads it" % scenario["grader"]),
        (isinstance(scenario["worst_run_usd"], dict) and set(scenario["worst_run_usd"]) == set(ARMS)
         and all(_amount(v) for v in scenario["worst_run_usd"].values()),
         "worst_run_usd must give a positive amount for each of %s, and nothing else" % ", ".join(ARMS)),
        ("keep_history" not in scenario or isinstance(scenario["keep_history"], bool), "keep_history must be true or false"),
        ("checkout" not in scenario or (type(scenario["checkout"]) is int and scenario["checkout"] >= 0
                                        and scenario.get("keep_history") is True),
         "checkout must be a commit index of 0 or more, and needs keep_history: true"),
        # A list, never a string: a string would be read as its characters.
        ("message_tools" not in scenario or (_strings(scenario["message_tools"]) and scenario["message_tools"]
                                             and set(scenario["message_tools"]) <= set(present)),
         "message_tools must be a non-empty list of tools named in tools_present"),
        ("tool_aliases" not in scenario or (isinstance(scenario["tool_aliases"], dict)
                                            and _strings(list(scenario["tool_aliases"]))
                                            and all(isinstance(v, str) and v in present
                                                    for v in scenario["tool_aliases"].values())),
         "tool_aliases must map tool names to tools named in tools_present"),
    ]
    for passed, message in checks:
        if not passed:
            raise usage_error("%s: %s" % (path, message))
    return scenario


def harness_case(scenario: Mapping[str, Any], arm: str) -> Dict[str, Any]:
    """The ``run_skill_eval.py`` case of one run of ``arm``: its id is ``<scenario id>-<arm>``; its prompt is the scenario's,
    after ``INVOKED_OPENING`` and a blank line for ``invoked``. Otherwise it is the same for every arm (the suite arms and the
    baseline differ by ``--config``, ``ARM_CONFIG``), and holds what the run needs and nothing a grader reads: ``keep_history``
    and ``checkout`` when the scenario gives them, never ``message_tools`` or ``tool_aliases``."""
    if arm not in ARMS:
        raise ValueError("unknown arm: %r" % arm)
    prompt = INVOKED_OPENING + "\n\n" + scenario["prompt"] if arm == "invoked" else scenario["prompt"]
    case: Dict[str, Any] = {"id": "%s-%s" % (scenario["id"], arm), "prompt": prompt, "fixture": scenario["fixture"],
                            "bash_allow": list(scenario["bash_allow"]), "allow_write": scenario["allow_write"],
                            "system_path_only": scenario["system_path_only"],
                            "grant_task": True}      # Task for every arm: with-suite always has it (its orchestrator delegates)
    if scenario["runtime_venv"]:
        case["runtime_venv"] = scenario["runtime_venv"]
    if scenario["keep_work"]:                # the harness takes a non-empty list or none
        case["keep_work"] = list(scenario["keep_work"])
    for name in ("keep_history", "checkout"):
        if name in scenario:
            case[name] = scenario[name]
    return case


# -- the stage --------------------------------------------------------------------------------------------------------

def _lines(path: Path) -> List[Any]:
    """The records of ``path`` (``jsonl.read_jsonl``); none when it is missing, cannot be read or holds a line that is not
    one JSON object, so every run shows as missing from it here, and ``_recorded_costs`` is what refuses it."""
    try:
        return jsonl.read_jsonl(path) if path.exists() else []
    except (OSError, ValueError):
        return []


def _known_cost(record: Any) -> Optional[float]:
    if isinstance(record, dict) and record.get("cost_unknown") is False and _harness._is_amount(record.get("cost_usd")):
        return float(record["cost_usd"])
    return None


def _stage_run_ids(out: Path) -> List[str]:
    """The id of every run and every judge call ``DIR/runs.json`` records for the stage; ``Stop`` when the record cannot be
    read."""
    path = out / "runs.json"
    if not path.exists():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return [entry["run_id"] for entry in doc["runs"] + doc.get("judge_calls", []) if isinstance(entry.get("run_id"), str)]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Stop("cost_unknown", "%s cannot be read (%s), so the stage's runs are unknown" % (path, type(exc).__name__), 3)


def _recorded_costs(out: Path, ledger: Any = None, stage: Optional[str] = None) -> List[float]:
    """The cost of every run and judge call of the stage (``_recorded``)."""
    return [cost for cost, _engine in _recorded(out, ledger, stage)]


def _recorded(out: Path, ledger: Any = None, stage: Optional[str] = None) -> List[Tuple[float, Optional[str]]]:
    """``(cost, engine)`` of every run and judge call of the stage: each line of ``out/costs.jsonl``, and each run or judge
    call ``out/runs.json`` records that is not there (its end line reached the ledger but not ``costs.jsonl``), read from the
    ledger's end line by its id; with ``stage``, also every ``end`` line of ``ledger`` that carries that stage, in whatever
    directory its run or call was made. Each run or call counts once, by its id. ``Stop`` (``cost_unknown``) when a cost is
    unknown, a line cannot be read, or such a cost is not in ``ledger`` (or no ledger is given): nothing of the stage is ever
    left out of its spend."""
    path = out / "costs.jsonl"
    costs: List[Tuple[float, Optional[str]]] = []
    seen = set()
    if path.exists():
        try:
            records = jsonl.read_jsonl(path)
        except OSError as exc:
            raise Stop("cost_unknown", "%s cannot be read: %s" % (path, type(exc).__name__), 3)
        except ValueError as exc:
            raise Stop("cost_unknown", "%s, so the stage's spend cannot be shown under its cap" % exc, 3)
        for record in records:
            cost = _known_cost(record)
            if cost is None:
                raise Stop("cost_unknown", "%s holds a line with no known cost (run %s), so the stage's spend cannot be "
                           "shown under its cap" % (path, record.get("run_id")), 3)
            costs.append((cost, record.get("engine")))
            seen.add(record.get("run_id"))
    missing = [run_id for run_id in _stage_run_ids(out) if run_id not in seen]
    if not missing and stage is None:
        return costs
    if ledger is None and stage is not None:
        raise Stop("cost_unknown", "the stage %s is counted from the ledger, and none was given" % stage, 3)
    records = ledger_records(ledger) if ledger is not None else []
    ends = {r["run_id"]: r for r in records if r["event"] == "end"}
    for run_id in missing:
        cost = _known_cost(ends.get(run_id))
        if cost is None:
            raise Stop("cost_unknown", "run %s of the stage is not in %s and the ledger holds no known cost for it, so the "
                       "stage's spend cannot be shown under its cap" % (run_id, path), 3)
        costs.append((cost, ends[run_id].get("engine")))
        seen.add(run_id)
    if stage is not None:
        for run_id, record in ends.items():
            if record.get("stage") != stage or run_id in seen:
                continue
            cost = _known_cost(record)
            if cost is None:
                raise Stop("cost_unknown", "the ledger's end line of %s, of the stage %s, holds no known cost, so the stage's "
                           "spend cannot be shown under its cap" % (run_id, stage), 3)
            costs.append((cost, record.get("engine")))
            seen.add(run_id)
    return costs


def stage_spend(out: Path, ledger: Any = None, stage: Optional[str] = None) -> float:
    """What the runs and judge calls of the stage cost: every line of ``out/costs.jsonl`` (where the harness repeats each
    run's ``end`` line and the judge each call's) and every other run or judge call ``out/runs.json`` records, counted from
    ``ledger``; with ``stage``, also every ``end`` line of ``ledger`` that carries the stage, whatever its directory. Each run
    or call counts once. Raises ``Stop`` (``cost_unknown``) when a cost is unknown or cannot be found."""
    return sum(_recorded_costs(out, ledger, stage))


def _remaining(costs: Sequence[float], projected: float, cap: float, what: str) -> float:
    """What is left of ``cap`` after ``costs``, computed in decimal so it is exactly the cap less the recorded costs;
    ``Stop`` (``stage_cap_reached``) when the spend plus ``projected`` passes ``cap`` or nothing is left."""
    spend = sum(costs)
    remaining = float(Decimal(repr(cap)) - sum((Decimal(repr(cost)) for cost in costs), Decimal(0)))
    if round(spend + projected, 6) > cap or remaining <= 0:
        raise Stop("stage_cap_reached", "%.4f USD spent in the stage and %.4f USD projected for the next %s pass the stage "
                   "cap of %.4f USD" % (spend, projected, what, cap), 3, stage_spend_usd=round(spend, 6),
                   projected_usd=projected, stage_cap_usd=cap)
    return remaining


def check_stage(out: Path, worst: float, cap: float, ledger: Any = None, stage: Optional[str] = None) -> float:
    """What is left of ``cap`` for the next run, which the harness takes as that run's ``--stage-remaining-usd``; ``Stop``
    (``stage_cap_reached``) when the stage's spend (``stage_spend``) plus the next run's projection passes ``cap``: the
    projection is the arm's ``worst`` or the largest run recorded in the stage, whichever is larger (a judge call is not a run
    and never sets it)."""
    recorded = _recorded(out, ledger, stage)
    runs = [cost for cost, engine in recorded if engine != "judge"]
    return _remaining([cost for cost, _ in recorded], max([worst] + runs), cap, "run")


def check_judge(out: Path, cap: float, ledger: Any = None, *, grader: Optional[str],
                stage: Optional[str] = None) -> float:
    """What is left of ``cap`` for the next run's judge calls; ``Stop`` (``stage_cap_reached``) when the stage's spend plus
    their projection, ``JUDGE_CALLS[grader]`` calls (the largest count for a grader it does not list) at
    ``max(JUDGE_PROJECTION_USD, the largest judge call of the stage)`` each, passes ``cap``."""
    recorded = _recorded(out, ledger, stage)
    judges = [cost for cost, engine in recorded if engine == "judge"]
    each = max([JUDGE_PROJECTION_USD] + judges)
    calls = JUDGE_CALLS.get(str(grader), max(JUDGE_CALLS.values()))      # an unknown grader: the most any grader makes
    projected = float(Decimal(calls) * Decimal(repr(each)))
    return _remaining([cost for cost, _ in recorded], projected, cap, "run's judge calls")


def ledger_records(ledger: Any) -> List[Dict[str, Any]]:
    """Every ledger record, read under the ledger's lock; ``Stop`` when the ledger cannot be read."""
    try:
        with ledger.locked():
            return ledger.read()
    except (Refused, OSError) as exc:
        raise Stop("ledger_unreadable", str(exc), 3)


# -- one run ----------------------------------------------------------------------------------------------------------

def harness_env() -> Dict[str, str]:
    """The harness's environment: ``PATH``, ``HOME`` (the harness denies the real home to the agent), ``TMPDIR`` (where the
    harness makes the run's work copy, refused inside the repository or ``HOME``) and the key, each when set, and nothing
    else. The harness builds the agent's own environment from scratch."""
    return {name: os.environ[name] for name in ("PATH", "HOME", "TMPDIR", KEY_VAR) if os.environ.get(name)}


def run_child(command: List[str]) -> Tuple[int, str, str]:
    """Runs one harness in a session of its own; an interrupt here is passed on to it once, as SIGTERM, which the harness turns
    into an interrupted run with its end line, and is then raised again."""
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            env=harness_env(), start_new_session=True)
    try:
        out, err = proc.communicate()
    except BaseException:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.communicate(timeout=CHILD_WAIT)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
        raise
    return proc.returncode, out, err


def _refusal(stdout: str, stderr: str, key: str) -> str:
    """The harness's reason for a refusal, redacted and then cut to its last ``STDERR_TAIL`` characters: redacting first, so
    a cut can never leave part of a key form that redaction would no longer recognise."""
    for line in reversed(stdout.splitlines()):
        try:
            said = json.loads(line)
        except ValueError:
            continue
        if isinstance(said, dict) and isinstance(said.get("refused"), str):
            return redact(said["refused"], key)[-STDERR_TAIL:]
    return redact(stderr.strip(), key)[-STDERR_TAIL:]


def one_run(args: argparse.Namespace, scenario: Mapping[str, Any], arm: str, index: int, case_path: Path, out: Path,
            ledger: Any, number: int, stage_remaining: float) -> Tuple[List[Dict[str, Any]], Optional[Stop]]:
    """One harness run of ``arm`` and what it recorded: ``(run entries, the reason the stage stops, or None)``. A run is the
    ``start`` line it added to the ledger; the entry takes the ``end`` line's fields. ``stage_remaining`` (what is left of the
    stage cap) goes to the harness, which caps the run at the smaller of it and the ledger's remainder."""
    before = {r["run_id"] for r in ledger_records(ledger) if r["event"] == "start"}
    command = [sys.executable, "-I", str(HARNESS), "--case", str(case_path), "--config", ARM_CONFIG[arm], "--model",
               args.model, "--budget-usd", repr(args.budget_usd), "--out", str(out), "--ledger", str(ledger.path),
               "--timeout", str(scenario["timeout"]), "--stage-remaining-usd", repr(stage_remaining), "--stage", args.stage]
    try:
        code, stdout, stderr = run_child(command)
    except KeyboardInterrupt:
        code, stdout, stderr = 130, "", "interrupted"
    records = ledger_records(ledger)
    ends = {r["run_id"]: r for r in records if r["event"] == "end"}
    copied = {r.get("run_id") for r in _lines(out / "costs.jsonl") if isinstance(r, dict)}
    key = os.environ.get(KEY_VAR, "")
    entries: List[Dict[str, Any]] = []
    for run_id in [r["run_id"] for r in records if r["event"] == "start" and r["run_id"] not in before]:
        end = ends.get(run_id, {})
        entries.append({"invocation": number, "arm": arm, "index": index, "run_id": run_id,
                        "status": end.get("status", "no_end_line"), "cost_usd": end.get("cost_usd"),
                        "cost_unknown": end.get("cost_unknown", True), "tools_listed": end.get("tools_listed"),
                        "tools_beyond_allow": end.get("tools_beyond_allow"), "skills_listed": end.get("skills_listed"),
                        "plugin": end.get("plugin"), "stage_remaining_usd": stage_remaining,
                        "evidence": "runs/%s" % run_id, "harness_exit": code,
                        "harness_stderr": redact(stderr, key)[-STDERR_TAIL:]})
    open_runs = [e["run_id"] for e in entries if e["status"] == "no_end_line"]
    if code == 130:
        return entries, Stop("interrupted", "the run was interrupted", 130)
    if open_runs:
        return entries, Stop("open_run", "run %s has a start line and no end line in the ledger; its cost is unknown"
                             % ", ".join(open_runs), 1)
    missing = [e["run_id"] for e in entries if e["run_id"] not in copied]
    if missing:
        return entries, Stop("evidence_incomplete", "run %s is not in %s, so the stage's spend would be under-counted"
                             % (", ".join(missing), out / "costs.jsonl"), 1)
    if code == 3:
        return entries, Stop("refused", _refusal(stdout, stderr, key), 3)
    if code == 2:
        return entries, Stop("harness_usage_error", redact(stderr.strip(), key)[-STDERR_TAIL:], 2)
    if code not in (0, 1) or not entries:
        return entries, Stop("harness_error", "the harness exited %s without recording a run" % code, 1)
    return entries, None


# -- the record -------------------------------------------------------------------------------------------------------

def load_record(out: Path, scenario_id: str, scenario_path: str) -> Dict[str, Any]:
    """``DIR/runs.json`` as an earlier invocation left it, or a new one; ``SystemExit(2)`` when it is another scenario's."""
    path = out / "runs.json"
    if not path.exists():
        return {"scenario": scenario_id, "scenario_path": scenario_path, "runs": [], "invocations": []}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise usage_error("%s cannot be read: %s" % (path, exc))
    if not isinstance(doc, dict) or doc.get("scenario") != scenario_id or not isinstance(doc.get("runs"), list) \
            or not isinstance(doc.get("invocations"), list):
        raise usage_error("%s belongs to another scenario or is not a benchmark record; use another --out" % path)
    return doc


def write_record(out: Path, doc: Mapping[str, Any]) -> None:
    path = out / "runs.json"
    scratch = path.with_name(path.name + ".tmp")
    scratch.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(str(scratch), str(path))


def write_cases(out: Path, scenario: Mapping[str, Any], arms: Sequence[str]) -> Dict[str, Path]:
    folder = out / "cases"
    folder.mkdir(parents=True, exist_ok=True)
    paths = {}
    for arm in arms:
        paths[arm] = folder / ("%s-%s.json" % (scenario["id"], arm))
        paths[arm].write_text(json.dumps(harness_case(scenario, arm), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return paths


# -- main -------------------------------------------------------------------------------------------------------------

def parse(argv: Sequence[str]) -> argparse.Namespace:
    class Parser(argparse.ArgumentParser):
        def error(self, message: str) -> None:  # argparse exits 2 already; keep the message on stderr only
            print("error: " + message, file=sys.stderr)
            raise SystemExit(2)

    p = Parser(description="Run one benchmark scenario, its arms interleaved, under a stage cap.")
    for name in ("--scenario", "--arms", "--model", "--judge-model", "--ledger", "--out", "--stage"):
        p.add_argument(name, required=True)
    p.add_argument("--runs", required=True, type=int)
    p.add_argument("--budget-usd", required=True, type=float)
    p.add_argument("--stage-cap-usd", required=True, type=float, help="the whole stage's cap, across every directory")
    args = p.parse_args(list(argv))
    if not _harness.STAGE_NAME.match(args.stage):
        raise usage_error("--stage must name a stage: a letter or digit, then letters, digits, '.', '_' or '-', at most 64")
    args.arms = [arm.strip() for arm in args.arms.split(",")]
    if len(set(args.arms)) != len(args.arms) or [arm for arm in args.arms if arm not in ARMS]:
        raise usage_error("--arms is a comma-separated list of distinct arms among %s" % ", ".join(ARMS))
    if args.runs < 1 or not all(math.isfinite(v) and v > 0 for v in (args.budget_usd, args.stage_cap_usd)):
        raise usage_error("--runs, --budget-usd and --stage-cap-usd must be positive")
    return args


def check_out(out: Path) -> None:
    """``SystemExit(2)`` unless ``out``, every symlink resolved, lies strictly under the repository's ``.superpowers/``
    (resolved as ``<repository>/.superpowers``, so a ``.superpowers`` that leads elsewhere does not count). The harness denies
    the repository to every run, so a run can read no earlier run's evidence there; anywhere else it could."""
    base = os.path.join(os.path.realpath(str(REPO)), ".superpowers")
    real = os.path.realpath(str(out))
    if not real.startswith(base + os.sep):
        raise usage_error("--out must lie under the repository's .superpowers/ (it resolves to %s): the harness denies the "
                          "repository to every run, so no run can read an earlier run's evidence there" % real)


def check_ledger(out: Path, ledger: Path) -> None:
    """``SystemExit(2)`` when ``ledger``, every symlink resolved (a path that does not exist yet resolves through its
    parents), is ``out`` or lies anywhere under it, ``out`` resolved the same way. Rule: ``--out`` must not hold the ledger:
    the stage writes its own files there (``costs.jsonl``, ``runs.json``, ``cases/``, ``grades/``, ``metrics.*``) and could
    replace the ledger, the cross-run record every run's budget is computed from."""
    base, real = os.path.realpath(str(out)), os.path.realpath(str(ledger))
    if real == base or real.startswith(base.rstrip(os.sep) + os.sep):
        raise usage_error("--out must not hold the ledger: the ledger resolves to %s, inside %s, where the stage writes its "
                          "own files and could replace it; give a --ledger outside --out" % (real, base))


def _on_sigterm(_signum: int, _frame: Any) -> None:
    raise KeyboardInterrupt()


def main(argv: Sequence[str]) -> int:
    signal.signal(signal.SIGTERM, _on_sigterm)
    args = parse(argv)
    check_out(Path(args.out))
    scenario = load_scenario(Path(args.scenario))
    out, ledger = Path(args.out), Ledger(Path(args.ledger))
    check_ledger(out, ledger.path)
    doc = load_record(out, scenario["id"], args.scenario)
    cases = write_cases(out, scenario, args.arms)
    # A re-invocation on the same directory resumes the stage: per arm, only the runs still missing up to --runs are made.
    # Every run the record holds counts as made, whatever its status; a run the harness refused before its start line
    # was never recorded, so it is made again.
    made_before = {arm: sum(1 for run in doc["runs"] if run.get("arm") == arm) for arm in args.arms}
    invocation: Dict[str, Any] = {
        "number": len(doc["invocations"]) + 1, "started": now_utc(), "ended": None, "arms": args.arms,
        "runs_per_arm": args.runs, "made_before": made_before, "model": args.model, "judge_model": args.judge_model,
        "budget_usd": args.budget_usd, "stage": args.stage, "stage_cap_usd": args.stage_cap_usd, "ledger": str(ledger.path),
        "status": "running", "stage_spend_usd": None, "not_run": [], "graded": False, "ungraded": []}
    doc["invocations"].append(invocation)
    order = [(arm, index) for index in range(1, args.runs + 1) for arm in args.arms if index > made_before[arm]]
    made: List[Dict[str, Any]] = []
    stop: Optional[Stop] = None
    for position, (arm, index) in enumerate(order):
        try:
            remaining = check_stage(out, scenario["worst_run_usd"][arm], args.stage_cap_usd, ledger, args.stage)
            entries, stop = one_run(args, scenario, arm, index, cases[arm], out, ledger, invocation["number"], remaining)
        except Stop as before_the_run:
            entries, stop = [], before_the_run
        except KeyboardInterrupt:
            entries, stop = [], Stop("interrupted", "interrupted between runs", 130)
        made += entries
        doc["runs"] += entries
        write_record(out, doc)
        if stop is not None:
            rest = order[position + 1:] if entries else order[position:]
            invocation["not_run"] = [{"arm": a, "index": i, "reason": stop.status} for a, i in rest]
            if invocation["not_run"]:
                invocation["not_run"][0].update(stop.detail)
            print("%s: %s: %s" % ("refused" if stop.code == 3 else "stopped", stop.status, stop), file=sys.stderr)
            break
    grading_stop, grader_failed = None, False
    if stop is None or stop.status == "stage_cap_reached":
        grading_stop, grader_failed = grade_stage(args, doc, invocation, out, ledger, scenario.get("grader"))
    else:
        invocation["ungraded"] = [{"run_id": run["run_id"], "reason": "stage_stopped:%s" % stop.status}
                                  for run in doc["runs"] if not (out / "grades" / ("%s.json" % run["run_id"])).is_file()]
    invocation["graded"] = not invocation["ungraded"]
    try:
        spend: Optional[float] = round(stage_spend(out, ledger, args.stage), 6)
    except Stop:
        spend = None
    final = grading_stop or stop
    invocation.update(status=final.status if final else "complete", ended=now_utc(), stage_spend_usd=spend)
    write_record(out, doc)
    print(json.dumps({"scenario": scenario["id"], "status": invocation["status"], "runs": len(made),
                      "not_run": len(invocation["not_run"]), "stage_spend_usd": spend, "record": str(out / "runs.json"),
                      "graded": invocation["graded"], "ungraded": len(invocation["ungraded"])}, sort_keys=True))
    if final is not None:
        return final.code
    return 0 if all(entry["harness_exit"] == 0 for entry in made) and not grader_failed else 1


# -- grading ----------------------------------------------------------------------------------------------------------

def _end_lines(out: Path, ledger: Any, run_ids: Sequence[str]) -> List[Dict[str, Any]]:
    """The end line of each of ``run_ids``: from ``DIR/costs.jsonl``, else from the ledger."""
    found = {r.get("run_id"): r for r in _lines(out / "costs.jsonl")
             if isinstance(r, dict) and r.get("event") == "end" and r.get("engine") != "judge"}
    if any(run_id not in found for run_id in run_ids):
        try:
            for record in ledger_records(ledger):
                if record["event"] == "end" and record.get("engine") != "judge":
                    found.setdefault(record["run_id"], record)
        except Stop:
            pass
    return [found[run_id] for run_id in run_ids if run_id in found]


def keep_judge_ids(out: Path, doc: Dict[str, Any], run_id: str) -> None:
    """Adds to ``judge_calls`` each judge call of ``run_id`` whose end line is in ``DIR/costs.jsonl`` and that it does not list
    yet (5a-L263: grading that raised after a paid call returned no grade to read its ids from), and saves the record."""
    listed = {str(entry.get("run_id")) for entry in doc["judge_calls"] if isinstance(entry, dict)}
    added = []
    for line in (line for line in _lines(out / "costs.jsonl") if isinstance(line, dict)):
        subject = line.get("subject")
        if line.get("event") != "end" or line.get("engine") != "judge" or not isinstance(subject, str):
            continue
        if subject.startswith(run_id + ".") and str(line.get("run_id")) not in listed:
            listed.add(str(line.get("run_id")))
            added.append({"run_id": line.get("run_id"), "subject": run_id, "rubric": subject[len(run_id) + 1:].split(".")[0]})
    if added:
        doc["judge_calls"].extend(added)
        write_record(out, doc)


def grade_stage(args: argparse.Namespace, doc: Dict[str, Any], invocation: Dict[str, Any], out: Path,
                ledger: Any, grader: Optional[str] = None) -> Tuple[Optional[Stop], bool]:
    """Grades each run of the stage that has evidence and no grade yet, then writes ``DIR/metrics.json`` and
    ``DIR/metrics.md`` over the runs ``DIR/runs.json`` records (one with no end line or no grade holds no hard metric) and
    the hard metrics of ``grader``: ``(the reason grading stopped, or None; whether a grader failed on a run)``. A grade one of
    whose judge calls did not finish ok, with a metric that is a judge error, is set aside as ``grades/<run_id>.json.judge-failed``
    and the run left ungraded (``judge_failed``, 5a-L263), so a later invocation grades it again."""
    graders, metrics = _load("qa_bench_grade_run", GRADE_RUN), _load("qa_bench_metrics", METRICS)
    key = os.environ.get(KEY_VAR, "")
    doc.setdefault("judge_calls", [])
    ungraded: List[Dict[str, Any]] = []
    stopped: Optional[Stop] = None
    failed = False
    for run in doc["runs"]:
        run_id = run["run_id"]
        if (out / "grades" / ("%s.json" % run_id)).is_file():
            continue
        if stopped is not None:
            ungraded.append({"run_id": run_id, "reason": stopped.status})
            continue
        transcript_path = out / str(run.get("evidence", "")) / "stdout.txt"
        if not transcript_path.is_file():
            ungraded.append({"run_id": run_id, "reason": "no_evidence"})
            continue
        try:
            said = graders.transcript.final_message(jsonl.read_transcript(transcript_path))
            # Only a run with a final message is judged, so only then is a judge call checked against the cap.
            remaining = check_judge(out, args.stage_cap_usd, ledger, grader=grader, stage=args.stage) \
                if said.strip() else None
            grade = graders.grade(out, run_id, Path(args.scenario), judge_model=args.judge_model, budget_usd=args.budget_usd,
                                  ledger=ledger.path, stage_remaining_usd=remaining, arm=run.get("arm"), stage=args.stage)
        except Stop as reached:
            stopped = reached
            keep_judge_ids(out, doc, run_id)
            ungraded.append(dict(reached.detail, run_id=run_id, reason=reached.status))
        except graders.JudgeRefused as exc:
            stopped = Stop("refused", redact(str(exc), key)[-STDERR_TAIL:], 3)
            keep_judge_ids(out, doc, run_id)
            ungraded.append({"run_id": run_id, "reason": "refused", "message": stopped.detail["message"]})
        except KeyboardInterrupt:
            stopped = Stop("interrupted", "interrupted while grading", 130)
            keep_judge_ids(out, doc, run_id)
            ungraded.append({"run_id": run_id, "reason": "interrupted"})
        except Exception as exc:  # noqa: BLE001 - one run's grader failing is recorded, and the others are still graded
            failed = True
            keep_judge_ids(out, doc, run_id)
            ungraded.append({"run_id": run_id, "reason": "grader_error", "error": redact("%s: %s" % (type(exc).__name__, exc),
                                                                                          key)[-STDERR_TAIL:]})
        else:
            judges = sorted((grade.get("judges") or {}).items(), key=lambda item: item[0] != "claims")   # claims first
            made = [(name, vote) for name, info in judges if isinstance(info, dict)
                    for vote in (info.get("votes") if isinstance(info.get("votes"), list) else [])
                    if isinstance(vote, dict) and vote.get("called")]
            for name, info in made:
                doc["judge_calls"].append({"run_id": info.get("judge_id"), "subject": run_id, "rubric": name})
            if made:
                write_record(out, doc)
                copied = {r.get("run_id") for r in _lines(out / "costs.jsonl") if isinstance(r, dict)}
                lost = [info.get("judge_id") for _, info in made if info.get("judge_id") not in copied]
                if lost:
                    stopped = Stop("evidence_incomplete", "judge call %s for run %s is not in %s, so the stage's spend would "
                                   "be under-counted" % (", ".join(str(x) for x in lost), run_id, out / "costs.jsonl"), 1)
            # 5a-L263: a grade whose judge calls did not all finish and whose metrics could not be computed for it is no grade.
            # It is set aside (no reader takes ``*.json.judge-failed`` for a grade), so the run stays ungraded and a later
            # invocation grades it again; its paid calls stay in ``judge_calls``.
            unjudged = sorted(metric for metric, value in (grade.get("metrics") or {}).items()
                              if isinstance(value, dict) and str(value.get("error", "")).startswith("judge_"))
            if unjudged and any(info.get("status") != "ok" for _, info in made):
                kept = out / "grades" / ("%s.json" % run_id)
                os.replace(str(kept), str(kept.with_name(kept.name + ".judge-failed")))
                failed = True
                ungraded.append({"run_id": run_id, "reason": "judge_failed", "metrics": unjudged})
    if stopped is not None:
        print("%s: %s: %s" % ("refused" if stopped.code == 3 else "stopped", stopped.status, stopped), file=sys.stderr)
    invocation["ungraded"] = ungraded
    run_ids = [run["run_id"] for run in doc["runs"]]
    grades = []
    for run_id in run_ids:
        try:
            grades.append(json.loads((out / "grades" / ("%s.json" % run_id)).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    summary = metrics.aggregate(grades, _end_lines(out, ledger, run_ids), recorded=doc["runs"], scenario=doc.get("scenario"),
                                grader=grader)
    for name, text in (("metrics.json", json.dumps(summary, indent=2, sort_keys=True) + "\n"),
                       ("metrics.md", metrics.render_md(summary))):
        scratch = out / (name + ".tmp")
        scratch.write_text(text, encoding="utf-8")
        os.replace(str(scratch), str(out / name))
    return stopped, failed


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
