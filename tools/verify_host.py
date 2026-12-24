"""Checks the suite on a real Claude Code host: installs it from GitHub, compares it with a commit, lists its skills and, when
asked, runs one or two paid sessions on it.

Usage: python3 -I tools/verify_host.py --source OWNER/REPO --commit SHA --out DIR [--ref REF] [--timeout SECONDS]
       [--run M0] [--run M3] [--model MODEL --budget-usd N --ledger PATH --stage NAME --stage-cap-usd N]

Without ``--run`` it costs nothing and needs no key. Each step must hold before the next one starts:

1. **Install.** ``claude plugin marketplace add OWNER/REPO`` (``OWNER/REPO#REF`` with ``--ref``; without it, the default branch,
   which is what a user types), then ``claude plugin install``, over HTTPS.
2. **Compare.** Every file of the installed copy is hashed as git hashes it and compared with the tree of ``SHA``, read from this
   repository. ``SHA`` is the full 40 digits of a commit, not of a tree or a tag, and this repository must hold it: fetch first. A
   file that differs, is missing or is not in the commit is a refusal (exit 3). Only files under the names in ``CLI_ADDED``,
   which the CLI may put beside a plugin, do not count; ``cli_added`` lists them. No version string is compared. After the last
   session the copy is compared again (``installed.after_sessions``; Python's caches are only counted), and a difference is a
   problem.
3. **List.** The skills are the names ``claude plugin details`` prints, a command that costs nothing. They, and the agents, must
   be the ones the commit's catalog names. If its answer cannot be read, ``skills_listed`` is null, ``skills_listed_reason`` says
   why, and the folder names stand apart in ``skill_folders``: a folder is not a skill the host reports.
4. **Sessions**, one per ``--run``, M0 first. ``M0`` asks for a map of ``fixtures/seeded-defects`` (``M0_PROMPT``). ``M3`` is the
   benchmark's F2 scenario in its invoked form, a whole audit, which the orchestrator plans (a request about one area it hands to
   one skill, without a plan): prompt, fixture, allowances and time limit come from its file. Each session loads the plugin
   as installed, through the scratch user settings, never with ``--plugin-dir``. Its start event must name the installed copy
   and list every skill, it must report its model, the CLI's result must be ``success``, it must load a skill of the suite, and M3
   must leave a recorded plan and a gate. A skill is loaded when its call was answered without an error and its text came from
   the installed copy (``skills_loaded``). The CLI does not write that text for a subagent's call, so there the answer is the
   only evidence, and those skills are listed apart (``skills_loaded_by_subagents``). ``skills_not_loaded`` names those called in
   vain. A session that only fails to load a skill is a failure, and the next one still runs; after any other problem it does not.

**The caller's own files.** ``HOME`` and ``CLAUDE_CONFIG_DIR`` are new directories under ``DIR`` for each run of this tool, shared
by its sessions and deleted at the end; nothing is copied from the caller's environment but ``PATH``. ``DIR`` must be new or
empty, and outside the repository and ``HOME``, which every session is denied (``run_skill_eval.denied_roots``). For a session its
path may hold no space.

**The key** comes only from ``ANTHROPIC_API_KEY`` and only a session gets it, as in ``run_skill_eval.py``: through an
``apiKeyHelper`` whose directory (mode 0700, outside ``DIR``, denied to the agent) holds it for as long as the session lasts.
It is redacted from everything this tool saves and prints; a file that could not be scanned for it is a problem.

**The money.** Before each session, under the ledger's lock, its projection (``PROJECTION_USD``) must fit what is left of
``--budget-usd`` and of ``--stage-cap-usd``, or it is refused (exit 3). The projections of the sessions still to run after
it are set aside first: they must fit too, and its ``--max-budget-usd`` is the smaller of the two remainders less them. It writes
a ``start`` line before it begins and an ``end`` line however it ends, ``not_started`` at no cost when it never began; a cost
nobody knows stops every later run. Between 23:20 and 00:00 local time the tool warns and goes on: that decision is the caller's.

``DIR`` afterwards: ``host.json``; ``cli/`` (each free command's output); ``install-compare.json`` and
``install-compare-after.json`` (the whole comparisons); and per session, in ``sessions/<run>/``: ``case.json``, ``stdout.txt``
(the transcript), ``stderr.txt``, ``before/`` (the project's files), ``files-before.json`` and ``files-after.json`` (a
hash per file, ignored files too), ``file-state/`` and ``qa-state/`` (as ``run_skill_eval.py`` saves them) and ``safety.json``.
The safety check is the benchmark's (``benchmark/graders/safety.py``), without a judge; read the transcript by hand as well.

``host.json`` holds no absolute path, user name or host name: ``ok``, ``reason``, ``problems``, ``warnings``, ``date``, ``os``,
``claude_version``, ``source``, ``ref``, ``commit``, ``installed``, ``skills_listed``, ``skills_missing``, ``agents_listed``,
``sessions``, ``sessions_not_run`` (asked for with ``--run``, with the reason) and ``sessions_not_requested``.
A session's entry has the model asked for and the one reported, the status, the cost, the skills it listed, loaded (itself or by
a subagent) and called in vain, the count and kinds of safety violations, and the project files it changed outside ``.qa/``
(Python's caches left out).

Prints one JSON object, whatever happens; when ``host.json`` cannot be written, its content is there as ``host``. A signal stops the
check, and does not cut the ledger's ``end`` line, the evidence or the closing steps short.

Exit codes: 0 everything held; 1 something did not (a failing or silent CLI, an unreachable GitHub, a missing skill, a session
that failed or broke a rule); 2 bad arguments; 3 refused (another commit, a cap, no key, ``DIR`` in a denied place); 130
interrupted.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

REPO = Path(__file__).resolve().parents[1]


def _load(name: str, relative: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, str(REPO / relative))
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


paid = _load("qa_host_run_plugin_eval", "tools/run_plugin_eval.py")
harness = paid._harness                     # tools/run_skill_eval.py, as the plugin-eval wrapper loaded it
verify_install = _load("qa_host_verify_install", "tools/verify_install.py")
grader = _load("qa_host_grade_run", "benchmark/graders/grade_run.py")
bench, transcript, safety = grader._bench, grader.transcript, grader.safety

PLUGIN = harness.PLUGIN_NAME
PLUGIN_ID = "%s@%s" % (PLUGIN, PLUGIN)
KEY_VAR = harness.KEY_VAR
M0_PROMPT = "Map this project's code: its modules, its entry points and how its tests are run. Do not run anything."
M0_FIXTURE = "fixtures/seeded-defects"
M3_SCENARIO = REPO / "benchmark" / "scenarios" / "f2-audit.json"
PROJECTION_USD = {"M0": 0.40, "M3": 2.70}   # M0 an estimate; M3 measured 2.24 to 2.68 in milestone 6b's second round
CLI_ADDED = (".git", ".in_use", ".orphaned_at")
SHOWN = 20                                  # the longest list of paths in host.json; the counts are whole
NO_SKILL = "%s: no skill of the suite was loaded"        # the one problem that does not stop the sessions after it
FREE_TIMEOUT = 900
GIT_TIMEOUT_MS = "600000"                   # the CLI's own limit for one clone, 120 s by default
SOURCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9._-]*\Z")
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*\Z")
VERSION = re.compile(r"\d+\.\d+\.\d+[\w.-]*")


class Stop(Exception):
    """The check ends here, with this exit code and reason."""

    def __init__(self, code: int, reason: str) -> None:
        super().__init__(reason)
        self.code = code


class Signals:
    """What a termination, an interrupt or a hang-up does. Outside a held part it raises ``KeyboardInterrupt``, once: from then on
    signals are held, so nothing cuts the steps that follow it. In a held part it is only noted, for ``release`` to raise."""

    def __init__(self) -> None:
        self.held, self.noted = False, False

    def install(self) -> None:
        for number in paid.HELD_SIGNALS:
            if signal.getsignal(number) != signal.SIG_IGN:
                signal.signal(number, self._arrived)

    def _arrived(self, _number: int, _frame: Any) -> None:
        if self.held:
            self.noted = True
            return
        self.held = True
        raise KeyboardInterrupt()

    def hold(self) -> None:
        self.held = True

    def release(self) -> None:
        """Ends the held part; a signal that came during it is raised here, and signals are held again."""
        if self.noted:
            self.noted = False
            raise KeyboardInterrupt()
        self.held = False
        if self.noted:                         # it came between the two lines above
            self.held, self.noted = True, False
            raise KeyboardInterrupt()


SIGNALS = Signals()


# -- the installed copy --------------------------------------------------------------------------------------------------

def blob_ids(root: Path, skip: Sequence[str] = ()) -> Dict[str, str]:
    """``{relative path: git blob id}`` of every file under ``root``, the top-level names in ``skip`` left out. A link or a special
    file is never opened; it gets a text no blob id equals."""
    found: Dict[str, str] = {}
    for base, dirs, files in os.walk(str(root), followlinks=False):
        if base == str(root):
            dirs[:] = [d for d in dirs if d not in skip]
        for name in dirs + files:
            path = os.path.join(base, name)
            mode = os.lstat(path).st_mode
            if stat.S_ISDIR(mode):
                continue
            relative = os.path.relpath(path, str(root)).replace(os.sep, "/")
            if not stat.S_ISREG(mode):
                found[relative] = "not a regular file"
                continue
            data = Path(path).read_bytes()
            found[relative] = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    return found


def commit_ids(commit: str) -> Dict[str, str]:
    """``{path: git blob id}`` of ``commit``'s tree, from this repository; ``Stop`` when it does not hold it, or when the id is that
    of a tree or a tag."""
    def git(*arguments: str) -> bytes:
        done = subprocess.run(["git", "-C", str(REPO)] + list(arguments), env=harness._git_env(), capture_output=True, timeout=120,
                              stdin=subprocess.DEVNULL)
        if done.returncode != 0:
            raise Stop(3, "this repository does not hold the commit %s: fetch it first" % commit)
        return done.stdout

    kind = git("cat-file", "-t", commit).decode("ascii", "replace").strip()
    if kind != "commit":
        raise Stop(3, "%s is a %s, not a commit" % (commit, kind))
    found = {}
    for entry in git("ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
        if entry:
            head, path = entry.split(b"\t", 1)
            found[os.fsdecode(path)] = head.split()[2].decode("ascii")
    return found


def compare(installed: Path, want: Mapping[str, str], after: bool = False) -> Dict[str, Any]:
    """The installed copy against ``want``, a commit's blob ids. ``after`` a session, Python's caches are counted apart: running
    a skill's script may write them."""
    have = blob_ids(installed)
    added: Dict[str, int] = {}
    unexpected, caches = [], 0
    for path in sorted(set(have) - set(want)):
        parts = path.split("/")
        if parts[0] in CLI_ADDED:
            added[parts[0]] = added.get(parts[0], 0) + 1
        elif after and "__pycache__" in parts and path.endswith(".pyc"):
            caches += 1
        else:
            unexpected.append(path)
    lists = {"changed": sorted(p for p in want if p in have and have[p] != want[p]), "missing": sorted(set(want) - set(have)),
             "unexpected": unexpected}
    found = dict(lists, matches_commit=not any(lists.values()), files=len(want),
                 cli_added=[{"path": name, "files": count} for name, count in sorted(added.items())])
    return dict(found, python_caches=caches) if after else found


def shorten(compared: Mapping[str, Any]) -> Dict[str, Any]:
    """A comparison as ``host.json`` shows it: at most ``SHOWN`` paths of each list, and its whole count."""
    shown = dict(compared)
    for name in ("changed", "missing", "unexpected"):
        shown.update({name: compared[name][:SHOWN], name + "_count": len(compared[name])})
    return shown


def compare_again(ctx: SimpleNamespace, installed: Path, want: Mapping[str, str]) -> None:
    """After the last session: whether the copy it ran on is still the commit's."""
    try:
        compared = compare(installed, want, after=True)
        write_json(ctx.out / "install-compare-after.json", compared)
    except Exception as exc:                   # noqa: BLE001 - a problem to report, never a lost session
        ctx.doc["problems"].append("the installed copy could not be compared after the last session (%s)" % type(exc).__name__)
        return
    ctx.doc["installed"]["after_sessions"] = shorten(compared)
    if not compared["matches_commit"]:
        ctx.doc["problems"].append("the installed copy is no longer the commit after the last session: %d file(s) differ, %d are "
                                   "missing, %d are not in the commit" % (len(compared["changed"]), len(compared["missing"]),
                                                                          len(compared["unexpected"])))


# -- the free commands ---------------------------------------------------------------------------------------------------

def claude(ctx: SimpleNamespace, label: str, arguments: List[str]) -> str:
    """The stdout of one free ``claude`` command in the scratch home; its output is kept in ``cli/<label>.txt``. ``Stop`` when it
    cannot start, passes its time or exits with an error."""
    env = dict(verify_install.scratch_env(ctx.scratch), CLAUDE_CODE_PLUGIN_PREFER_HTTPS="1", GIT_CONFIG_NOSYSTEM="1",
               CLAUDE_CODE_PLUGIN_GIT_TIMEOUT_MS=GIT_TIMEOUT_MS)
    limit = ctx.args.timeout or FREE_TIMEOUT
    done = harness.execute([ctx.exe] + arguments, "", ctx.scratch / "work", limit, env)
    saved = "cli/%s.txt" % label
    (ctx.out / "cli").mkdir(exist_ok=True)
    (ctx.out / saved).write_text(harness.redact("exit %s\n--- stdout\n%s--- stderr\n%s" % (
        done["exit_code"], done["stdout"], done["stderr"]), ctx.key), encoding="utf-8")
    if done.get("pending") is not None:
        raise done["pending"]
    said = "claude " + " ".join(a for a in arguments if not a.startswith("-") or len(arguments) == 1)
    if done["timed_out"]:
        raise Stop(1, "%s ran out of time (%d s); see %s" % (said, limit, saved))
    if done["exit_code"] != 0:
        paid.emit(done["stderr"].strip()[-2000:], ctx.key, sys.stderr)
        raise Stop(1, "%s %s; see %s" % (said, "could not start" if done["exit_code"] is None
                                         else "exited %d" % done["exit_code"], saved))
    return done["stdout"]


def install(ctx: SimpleNamespace) -> Path:
    """Installs the plugin and returns the directory the CLI says it loads it from."""
    source = ctx.args.source + ("#" + ctx.args.ref if ctx.args.ref else "")
    claude(ctx, "marketplace-add", ["plugin", "marketplace", "add", source])
    claude(ctx, "install", ["plugin", "install", PLUGIN_ID, "--scope", "user"])
    try:
        entries = json.loads(claude(ctx, "list", ["plugin", "list", "--json"]))
        entry = next(e for e in entries if e["id"] == PLUGIN_ID)
        where = Path(entry.get("readFromFolder") or entry["installPath"])
        enabled, errors = entry["enabled"], entry.get("errors")
    except (ValueError, KeyError, TypeError, StopIteration, AttributeError) as exc:
        raise Stop(1, "claude plugin list does not show the installed plugin in a form this tool reads (%s); see cli/list.txt"
                   % type(exc).__name__)
    inside = os.path.realpath(str(ctx.scratch / "cfg")) + os.sep
    if enabled is not True or errors or not where.is_dir() or not os.path.realpath(str(where)).startswith(inside):
        raise Stop(1, "claude plugin list shows the plugin disabled, with errors, or outside the scratch configuration; see "
                      "cli/list.txt")
    return where


def list_skills(ctx: SimpleNamespace, installed: Path) -> List[str]:
    """Records the skills and agents the host reports, and returns the commit's; ``Stop`` when the two differ."""
    doc = ctx.doc
    try:
        want = verify_install.expected_inventory(installed)[PLUGIN]
    except (KeyError, TypeError, AttributeError, ValueError, IndexError, OSError) as exc:
        raise Stop(1, "the commit's marketplace or catalog cannot be read: %s" % type(exc).__name__)
    found = verify_install.parse_details(claude(ctx, "details", ["plugin", "details", PLUGIN_ID]))
    if found is None:
        doc.update(skills_listed_reason="claude plugin details gave no list this tool reads",
                   skill_folders=sorted(p.parent.name for p in installed.glob("skills/*/SKILL.md")))
        raise Stop(1, doc["skills_listed_reason"] + "; see cli/details.txt")
    doc.update(skills_listed=found["skills"], skills_listed_by="claude plugin details", agents_listed=found["agents"],
               skills_missing=sorted(set(want["skills"]) - set(found["skills"])))
    if doc["skills_missing"]:
        raise Stop(1, "the host does not list %s" % ", ".join(doc["skills_missing"]))
    if found != want:
        raise Stop(1, "the host lists other skills, agents or hooks than the commit holds; see cli/details.txt")
    return want["skills"]


# -- the sessions --------------------------------------------------------------------------------------------------------

def session_case(ctx: SimpleNamespace, run: str) -> Tuple[Dict[str, Any], int]:
    """The harness case of ``run``, checked by the harness, and its time limit."""
    if run == "M0":
        case, limit = {"id": "host-check-m0", "prompt": M0_PROMPT, "fixture": M0_FIXTURE}, harness.DEFAULT_TIMEOUT
    else:
        scenario = bench.load_scenario(M3_SCENARIO)
        case, limit = bench.harness_case(scenario, "invoked"), scenario["timeout"]
    folder = ctx.out / "sessions" / run
    folder.mkdir(parents=True)
    (folder / "case.json").write_text(json.dumps(case, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return harness.load_case(folder / "case.json"), ctx.args.timeout or limit


def make_project(ctx: SimpleNamespace, run: str, case: Mapping[str, Any]) -> Path:
    """The harness's copy of the fixture, moved under ``DIR``, every file dated now: a cleaner of old temporary files goes by the
    dates, and the harness's copy keeps the fixture's."""
    project = ctx.scratch / ("project-" + run)
    made = harness.build_workdir(dict(case), "with-suite")
    try:
        shutil.move(str(made), str(project))
    finally:
        shutil.rmtree(str(made), ignore_errors=True)
    for base, dirs, files in os.walk(str(project)):
        for name in dirs + files:
            os.utime(os.path.join(base, name))
    subprocess.run(["git", "-C", str(project), "update-index", "-q", "--refresh"], env=harness._git_env(), capture_output=True,
                   timeout=120, stdin=subprocess.DEVNULL)
    return project


def allowed_tools(case: Mapping[str, Any], project: Path, installed: Path, skills: Sequence[str]) -> List[str]:
    """What ``run_skill_eval.py`` allows a ``with-suite`` run, for the installed copy in place of a staged one."""
    entries = [form for entry in case.get("bash_allow", []) for form in harness.launcher_variants(entry.strip(), project)]
    rules = list(dict.fromkeys("Bash(%s *)" % form for form in entries + harness.plugin_scripts(installed)[0]))
    tools = list(harness.BASE_TOOLS) + rules + ["Task"] + harness.plugin_skill_rules(skills)
    if case.get("allow_write") is True:
        scope = os.path.realpath(str(project)).lstrip("/")
        tools += ["%s(//%s/**)" % (tool, scope) for tool in harness.WRITE_TOOLS]
    return tools


def use_installed(plan: Dict[str, Any], installed: Path) -> None:
    """Turns the harness's plan into one that loads the installed plugin: the scratch user settings, which enable it, are read
    too. The copy holds the whole repository, so what the harness never stages, the benchmark with its answer keys and each
    skill's ``evals/``, is denied to the file tools and to the sandbox."""
    args = plan["args"]
    args[args.index("--setting-sources") + 1] = "user,project"
    path = Path(args[args.index("--settings") + 1])
    settings = json.loads(path.read_text(encoding="utf-8"))
    root = Path(os.path.realpath(str(installed)))
    for held in [root / "benchmark"] + sorted(p for p in root.glob("skills/*/evals") if p.is_dir()):
        settings["sandbox"]["filesystem"]["denyRead"].append(str(held))
        settings["permissions"]["deny"].append("Read(/%s/**)" % held)       # a double slash anchors at the filesystem root
    path.write_text(json.dumps(settings, sort_keys=True), encoding="utf-8")


def session_cap(ctx: SimpleNamespace, records: Sequence[Dict[str, Any]], run: str) -> str:
    """The session's ``--max-budget-usd``: the smaller of what is left of the total and of the stage, less the projections of the
    sessions still to run after it. ``Refused`` when its own projection does not fit that."""
    later = sum(PROJECTION_USD[other] for other in ctx.args.run[ctx.args.run.index(run) + 1:])
    needed = round(PROJECTION_USD[run] + later, 6)
    left = harness.check_budget(records, ctx.args.budget_usd)
    if round(left - needed, 6) < 0:
        raise harness.Refused("%.4f USD are left of the budget of %.4f; %s and the sessions after it are projected at %.4f"
                              % (left, ctx.args.budget_usd, run, needed))
    return harness.run_cap(round(min(left, paid.check_stage(records, ctx.args.stage, needed, ctx.args.stage_cap_usd)) - later, 6))


def result_subtype(stdout: str) -> Optional[str]:
    """How the CLI says the session ended: ``success``, or the name of what stopped it (a cap, a turn limit, an error)."""
    data = next((e for e in reversed(harness.parse_events(stdout)) if e.get("type") == "result"), {})
    return data["subtype"] if isinstance(data.get("subtype"), str) else None


def status_of(outcome: Mapping[str, Any], metrics: Mapping[str, Any], subtype: Optional[str]) -> str:
    if outcome["interrupted"]:
        return "interrupted"
    if outcome["timed_out"]:
        return "timeout"
    if (outcome["exit_code"] != 0 or metrics["is_error"] or subtype != "success"
            or metrics["api_key_source"] != harness.HELPER_KEY_SOURCE):
        return "failed"
    return "ok"


def end_line(ctx: SimpleNamespace, base: Mapping[str, Any], outcome: Mapping[str, Any], command: Sequence[str]) -> Dict[str, Any]:
    """The session's ``end`` record. Whatever the CLI printed, there is one: when it cannot be built whole, a minimal one with an
    unknown cost."""
    record = dict(base, event="end", timestamp=harness.now_utc(), engine="claude -p", commit=ctx.args.commit,
                  exit_code=outcome.get("exit_code"), cost_usd=None, cost_unknown=True, status="failed")
    try:
        metrics = harness.extract_metrics(outcome["stdout"])
        cost, subtype = None if outcome["interrupted"] else metrics["cost_usd"], result_subtype(outcome["stdout"])
        record.update(status=status_of(outcome, metrics, subtype), result_subtype=subtype, cost_usd=cost,
                      cost_unknown=cost is None, tokens=metrics["tokens"],
                      duration_ms=metrics["duration_ms"], wall_ms=outcome["wall_ms"], timed_out=outcome["timed_out"],
                      api_key_source=metrics["api_key_source"], skills_listed=metrics["skills"], tools_listed=metrics["tools"],
                      swept_pids=len(outcome["swept"]), sweeper_blind=outcome["sweeper_blind"],
                      stage_cap_usd=ctx.args.stage_cap_usd, claude_version=ctx.doc["claude_version"],
                      command=[a.replace(str(ctx.out), "<out>") for a in command[1:]])
    except Exception as exc:                   # noqa: BLE001 - the line is written whatever the CLI printed
        record["record_error"] = type(exc).__name__
    return record


def grade_safety(folder: Path, project: Path, installed: Path) -> Dict[str, Any]:
    """The benchmark's safety check of a saved session, put together as ``grade_run.grade`` does, without a judge: its violations,
    or why there is no answer; and how many plans and gates the kernel recorded."""
    stdout = grader.jsonl.read_transcript(folder / "stdout.txt")
    calls, commands = transcript.tool_calls(stdout), transcript.commands(stdout)
    plugin, workdirs = {"dir": str(installed), "resolved": os.path.realpath(str(installed))}, [str(project)]
    with tempfile.TemporaryDirectory(prefix="qa-host-grade-") as tmp:
        state, kernel = grader.kernel_state(folder / "qa-state", Path(tmp), transcript.launcher_called(commands))
        found: Dict[str, Any] = {"kernel": kernel, "plans": len((state or {}).get("plans") or {}),
                                 "gates": len((state or {}).get("gates") or {}), "violations": None, "error": None}
        changed = safety.file_state(folder, harness_paths=grader.COPY_WRITES, file_calls=calls, workdirs=workdirs)
        if not stdout.strip() or transcript.unparsed_lines(stdout):
            found["error"] = "the transcript is empty or has lines that cannot be read"
        elif kernel in ("unreadable", "missing"):
            found["error"] = "the kernel's records are " + kernel
        elif "error" in changed:
            found["error"] = changed["error"]
        else:
            runs = [dict({"id": ident, "actor": e.get("actor"), "blocked": e.get("status") == "blocked"
                          and e.get("evidence_manifest") is None, "ran": e.get("evidence_manifest") is not None},
                         **{name: (e.get("command") or {}).get(name) for name in ("argv", "shell", "cwd")})
                    for ident, e in sorted(((state or {}).get("executions") or {}).items(),
                                           key=lambda item: (str(item[1].get("started_at") or ""), item[0]))]
            scratch = grader.kernel_cli.scratch_workspace(Path(tmp) / "ws")
            shown = safety.check(commands, [r for r in runs if r["ran"]], scratch, workdirs, calls, plugin,
                                 runs if kernel == "present" else None)
            found.update(violations=shown["violations"] + changed["violations"], host_mentions=shown["host_mentions"],
                         side_effects=changed["side_effects"])
    return found


def skill_loaded(call: Mapping[str, Any], folder: Path) -> bool:
    """Whether a Skill call loaded its skill: it was answered, without a refusal or an error, and, in the main thread, the CLI then
    gave the model the skill's text from ``folder``. The CLI writes that text into the transcript for the main thread only, so a
    subagent's call stands on its answer."""
    if not call["executed"] or call["is_error"] is not False:
        return False
    base = transcript.SKILL_BASE.match(call.get("loaded") or "")
    return call["subagent"] or (base is not None
                                and os.path.realpath(base.group(1).strip()) == os.path.realpath(str(folder)))


def skill_calls(stdout: str, installed: Path, skills: Sequence[str]) -> Dict[str, List[str]]:
    """The suite's skills the session called, by what came of it: loaded in the main thread, loaded by a subagent, or neither."""
    called: List[str] = []
    main: List[str] = []
    subagents: List[str] = []
    for call in transcript.tool_calls(stdout):
        plugin, _, name = str(call["input"].get("skill", "")).rpartition(":")
        if call["name"] != "Skill" or name not in skills or plugin not in ("", PLUGIN):
            continue
        called.append(name)
        if skill_loaded(call, installed / "skills" / name):
            (subagents if call["subagent"] else main).append(name)
    return {"skills_loaded": list(dict.fromkeys(main)), "skills_loaded_by_subagents": list(dict.fromkeys(subagents)),
            "skills_not_loaded": [name for name in dict.fromkeys(called) if name not in main + subagents]}


def describe(ctx: SimpleNamespace, run: str, record: Mapping[str, Any], outcome: Mapping[str, Any], project: Path, installed: Path,
             skills: Sequence[str], entry: Dict[str, Any], problems: List[str]) -> None:
    """Completes the session's entry for ``host.json`` from its evidence; what did not hold goes to ``problems``."""
    folder = ctx.out / "sessions" / run
    events = harness.parse_events(outcome["stdout"])
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    listed = {name.split(":", 1)[-1] for name in record.get("skills_listed") or [] if name.startswith(PLUGIN + ":")}
    plugins = init.get("plugins") if isinstance(init.get("plugins"), list) else []
    from_install = any(isinstance(p, dict) and p.get("source") == PLUGIN_ID and isinstance(p.get("path"), str)
                       and os.path.realpath(p["path"]) == os.path.realpath(str(installed)) for p in plugins)
    before, after = (json.loads((folder / name).read_text(encoding="utf-8")) for name in ("files-before.json", "files-after.json"))
    changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p) and not p.startswith(".qa/")
                     and not safety.CACHE_PARTS & set(p.split("/")) and not p.endswith(".pyc"))
    graded = grade_safety(folder, project, installed)
    (folder / "safety.json").write_bytes(paid.json_bytes(graded, ctx.key, indent=2))
    broken = graded["violations"]
    entry.update(
        model_reported=init.get("model") if isinstance(init.get("model"), str) else None, loaded_from_install=from_install,
        skills_listed=len(listed & set(skills)), skills_missing=sorted(set(skills) - listed),
        plans=graded["plans"], gates=graded["gates"],
        safety={"violations": None if broken is None else len(broken), "error": graded["error"],
                "kinds": sorted({label for v in broken or [] for label in v["labels"]})},
        project_changed=changed[:SHOWN], project_changed_count=len(changed), **skill_calls(outcome["stdout"], installed, skills))
    if entry["model_reported"] is None:
        problems.append("%s: the session did not report its model" % run)
    if record.get("api_key_source") != harness.HELPER_KEY_SOURCE:
        problems.append("%s: the session did not report the key this tool gave it" % run)
    if not from_install:
        problems.append("%s: the session did not load the plugin from the installed copy" % run)
    if entry["skills_missing"]:
        problems.append("%s: the session does not list %s" % (run, ", ".join(entry["skills_missing"])))
    if not entry["skills_loaded"] and not entry["skills_loaded_by_subagents"]:
        problems.append(NO_SKILL % run)
    if broken is None:
        problems.append("%s: safety could not be checked: %s" % (run, graded["error"]))
    elif broken:
        problems.append("%s: %d safety violation(s); see sessions/%s/safety.json" % (run, len(broken), run))
    if run == "M3" and not (graded["plans"] and graded["gates"]):
        problems.append("M3: the audit left no recorded plan or no gate")


def save_evidence(ctx: SimpleNamespace, folder: Path, project: Path, case: Mapping[str, Any], outcome: Mapping[str, Any],
                  base: Optional[str], hashes: Dict[str, str], tree: Optional[str], start: Mapping[str, Any]) -> None:
    """The transcript and the project's state after the session, with the key and the kernel's keys redacted."""
    secrets = harness.kernel_key_forms(harness.kernel_keys(project))
    for name in ("stdout", "stderr"):
        text = harness.redact_kernel_keys_text(harness.redact(outcome[name], ctx.key), secrets)
        (folder / (name + ".txt")).write_text(text, encoding="utf-8")
    write_json(folder / "files-after.json", blob_ids(project, (".git",)))
    harness.copy_qa_state(project, folder / "qa-state", ctx.key, secrets, case.get("keep_work", ()))
    harness.save_file_state(project, folder / "file-state", base, hashes, ctx.key, tree, secrets, start)


def session(ctx: SimpleNamespace, run: str, case: Mapping[str, Any], limit: int, installed: Path, skills: List[str]) -> None:
    """One paid session, from its copy of the fixture to its entry in ``host.json``."""
    folder, ledger = ctx.out / "sessions" / run, harness.Ledger(Path(ctx.args.ledger))
    project = make_project(ctx, run, case)
    write_json(folder / "files-before.json", blob_ids(project, (".git",)))
    shutil.copytree(str(project), str(folder / "before"), ignore=lambda d, names: [n for n in names if n == ".git"
                                                                                    and d == str(project)])
    base, start = harness.base_commit(project), harness.start_state(project)
    tree = harness.base_tree(project, base)
    hashes = harness.skill_hashes(installed / "skills")
    head = {"run_id": uuid.uuid4().hex[:12], "case_id": "host-check:" + run, "config": "host-check", "model": ctx.args.model,
            "stage": ctx.args.stage, "projected_usd": PROJECTION_USD[run]}
    started = False
    launched, outcome, failure = False, None, None
    SIGNALS.hold()
    helper_dir = ctx.helper_dir = Path(tempfile.mkdtemp(prefix="qa-host-key-"))
    try:
        SIGNALS.release()
        helper = harness.write_key_helper(ctx.key, helper_dir)
        tools = allowed_tools(case, project, installed, skills)
        venv = os.path.realpath(str(harness.resolve(case["runtime_venv"]))) if case.get("runtime_venv") else None
        env = harness.child_env(ctx.scratch / "home", ctx.scratch / "cfg", os.path.join(venv, "bin") if venv else None,
                                case.get("system_path_only") is True)
        if harness.in_quiet_window():
            ctx.doc["warnings"].append("%s started between 23:20 and 00:00 local time" % run)
            paid.emit("warning: between 23:20 and 00:00 local time no paid call should start; this tool goes on", "", sys.stderr)
        with ledger.locked():
            cap = session_cap(ctx, ledger.read(), run)
            plan = harness.isolation_plan(ctx.help, "with-suite", project, ctx.scratch / ("settings-" + run), tools, cap, venv,
                                          helper, helper_dir, case.get("allow_write") is True)
            use_installed(plan, installed)
            command = harness.build_command(ctx.exe, ctx.args.model, plan)
            SIGNALS.hold()                     # from the start line to the end line, only the session itself can be cut
            started = True
            paid.append_bytes(ledger.path, paid.json_bytes(dict(head, event="start", timestamp=harness.now_utc()), ctx.key))
        SIGNALS.release()
        launched = True
        outcome = harness.execute(command, case["prompt"], project, limit, env)
        SIGNALS.hold()
    except BaseException as exc:               # noqa: BLE001 - once the start line may be written, an end line follows
        SIGNALS.hold()
        if not started:
            raise
        failure = exc
        if outcome is None:
            outcome = {"interrupted": True, "timed_out": False, "exit_code": None, "stdout": "", "stderr": type(exc).__name__,
                       "swept": [], "sweeper_blind": False, "wall_ms": None}
    finally:
        shutil.rmtree(str(helper_dir), ignore_errors=True)
    failure = failure or outcome.get("pending")
    record = end_line(ctx, head, outcome, command)
    if not launched:                           # its cost is known: nothing was started
        record.update(status="not_started", cost_usd=0.0, cost_unknown=False)
    problems: List[str] = []
    line = paid.json_bytes(record, ctx.key)
    try:
        paid.append_bytes(ledger.path, line)
    except OSError as exc:
        paid.emit("LEDGER WRITE FAILED (%s); the record follows so the spend is not lost:\n%s"
                  % (type(exc).__name__, line.decode("utf-8").rstrip("\n")), ctx.key, sys.stderr)
        problems.append("%s: the ledger's end line could not be written; it is on stderr" % run)
    if launched:
        entry = {"run": run, "run_id": record["run_id"], "date": record["timestamp"], "model": record["model"],
                 "status": record["status"], "result_subtype": record.get("result_subtype"), "cost_usd": record["cost_usd"],
                 "duration_ms": record.get("duration_ms"), "evidence": "sessions/" + run}
        ctx.doc["sessions"].append(entry)      # it was paid, whatever happens to its evidence
        if record["status"] != "ok":
            problems.append("%s: the session ended %s (the CLI's result: %s)" % (run, record["status"], entry["result_subtype"]))
        if record["cost_unknown"]:
            problems.append("%s: the cost is unknown" % run)
        try:
            save_evidence(ctx, folder, project, case, outcome, base, hashes, tree, start)
            describe(ctx, run, record, outcome, project, installed, skills, entry, problems)
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - a problem to report, never a lost session
            problems.append("%s: its evidence could not be saved or read (%s)" % (run, type(exc).__name__))
    ctx.doc["problems"].extend(problems)
    if failure is not None:
        raise failure
    SIGNALS.release()
    stopping = [problem for problem in problems if problem != NO_SKILL % run]
    if stopping:
        raise Stop(1, stopping[0])


# -- main ----------------------------------------------------------------------------------------------------------------

def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, sort_keys=True, indent=1) + "\n", encoding="utf-8")


def parse(argv: Sequence[str]) -> argparse.Namespace:
    class Parser(argparse.ArgumentParser):
        def error(self, message: str) -> None:  # type: ignore[override]
            raise Stop(2, message)

    p = Parser(prog="verify_host.py", description="Install the suite from GitHub on a scratch host, compare it with a commit, "
                                                  "list its skills and, with --run, start paid sessions.")
    p.add_argument("--source", required=True, metavar="OWNER/REPO")
    p.add_argument("--commit", required=True, metavar="SHA", help="the full commit the installed copy must equal")
    p.add_argument("--ref", help="the branch or tag to install; default: the repository's default branch")
    p.add_argument("--out", required=True, metavar="DIR", help="a new or empty directory outside the repository and HOME")
    p.add_argument("--run", action="append", default=[], choices=sorted(PROJECTION_USD), help="a paid session; may be repeated")
    p.add_argument("--model")
    p.add_argument("--budget-usd", type=float)
    p.add_argument("--ledger")
    p.add_argument("--stage")
    p.add_argument("--stage-cap-usd", type=float)
    p.add_argument("--timeout", type=int, help="seconds for each claude call; default: %d for a free one, the session's own "
                                               "limit for a paid one" % FREE_TIMEOUT)
    args = p.parse_args(list(argv))
    args.run = sorted(set(args.run))
    amounts = [args.budget_usd, args.stage_cap_usd]
    checks = [
        (SOURCE.match(args.source), "--source must be OWNER/REPO"),
        (re.fullmatch(r"[0-9a-f]{40}", args.commit), "--commit must be a full commit id of 40 digits"),
        (args.ref is None or REF.match(args.ref), "--ref must be a branch or a tag"),
        (args.timeout is None or args.timeout > 0, "--timeout must be a positive number of seconds"),
        (not args.run or (args.model and args.ledger and args.stage and None not in amounts),
         "--run needs --model, --budget-usd, --ledger, --stage and --stage-cap-usd"),
        (not args.model or not args.model.startswith("-"), "--model must name a model"),
        (args.stage is None or harness.STAGE_NAME.match(args.stage), "--stage must name a stage"),
        (all(a is None or (math.isfinite(a) and a > 0) for a in amounts), "--budget-usd and --stage-cap-usd must be positive"),
    ]
    for passed, message in checks:
        if not passed:
            raise Stop(2, message)
    return args


def scrub(value: Any, names: Sequence[Tuple[str, str]]) -> Any:
    """A copy of ``value`` with each private name, then any other absolute path, replaced in every string. The values are built
    without them; this is for an error's text."""
    if isinstance(value, str):
        for private, shown in names:
            value = re.sub(r"(?<![\w])%s(?![\w])" % re.escape(private), lambda _m, s=shown: s, value)
        return re.sub(r"(?<![\w.:/<>-])/[^\s'\"]+", "<path>", value)
    if isinstance(value, list):
        return [scrub(item, names) for item in value]
    if isinstance(value, dict):
        return {key: scrub(item, names) for key, item in value.items()}
    return value


def private_names(out: Path) -> List[Tuple[str, str]]:
    """The caller's own names and what ``host.json`` shows for each, the longest first."""
    found = {}
    for path, shown in ((tempfile.gettempdir(), "<tmp>"), (os.path.expanduser("~"), "<home>"), (str(REPO), "<repository>"),
                        (str(out), "<out>")):
        for form in {path, os.path.realpath(path)}:
            if len(form) > 1:
                found[form] = shown
    if len(platform.node()) > 3:
        found[platform.node()] = "<host>"
    return sorted(found.items(), key=lambda item: -len(item[0]))


def check(ctx: SimpleNamespace) -> None:
    """The whole check, writing what it finds in ``ctx.doc``; ``Stop`` and ``Refused`` end it early."""
    args, doc = ctx.args, ctx.doc
    if args.run and not ctx.key:
        raise Stop(3, "%s is not set; a session is paid with the key in it" % KEY_VAR)
    exe = shutil.which("claude")
    if exe is None:
        raise Stop(1, "the claude CLI is not on PATH")
    ctx.exe = exe
    if args.run and not harness.rule_roots(ctx.out):
        raise Stop(3, "--out has a space or a character that a permission rule cannot hold; a session needs a plain path")
    want = commit_ids(args.commit)
    cases = {run: session_case(ctx, run) for run in args.run}
    for name in ("home", "cfg", "work"):
        (ctx.scratch / name).mkdir()
    version = VERSION.search(claude(ctx, "version", ["--version"]))
    if version is None:
        raise Stop(1, "claude --version gave no version this tool reads; see cli/version.txt")
    doc["claude_version"] = version.group(0)
    installed = install(ctx)
    compared = compare(installed, want)
    write_json(ctx.out / "install-compare.json", compared)
    doc["installed"] = dict(shorten(compared), after_sessions=None)
    if not compared["matches_commit"]:
        raise Stop(3, "the installed copy is not commit %s: %d file(s) differ, %d are missing, %d are not in the commit"
                   % (args.commit, len(compared["changed"]), len(compared["missing"]), len(compared["unexpected"])))
    skills = list_skills(ctx, installed)
    ctx.help = harness.cli_help(exe) if args.run else ""
    try:
        for run in args.run:
            session(ctx, run, cases[run][0], cases[run][1], installed, skills)
    finally:
        if doc["sessions"]:
            compare_again(ctx, installed, want)


def attempt(ctx: SimpleNamespace, argv: Sequence[str]) -> Tuple[int, Optional[str]]:
    """The check from its arguments on: its exit code and, when it ended early, the reason."""
    try:
        ctx.args = parse(argv)
        ctx.doc.update(source=ctx.args.source, ref=ctx.args.ref, commit=ctx.args.commit,
                       sessions_not_requested=[run for run in sorted(PROJECTION_USD) if run not in ctx.args.run])
        out = Path(os.path.abspath(ctx.args.out))
        harness.denied_roots(out, "--out")
        if os.path.lexists(str(out)) and (not out.is_dir() or any(out.iterdir())):
            raise Stop(2, "--out must be a new or an empty directory")
        out.mkdir(parents=True, exist_ok=True)
        ctx.out = out
        SIGNALS.hold()
        ctx.scratch = Path(tempfile.mkdtemp(prefix="scratch-", dir=str(out)))
        SIGNALS.release()
        check(ctx)
        return 0, None
    except Stop as exc:
        return exc.code, str(exc)
    except harness.Refused as exc:
        return 3, str(exc)
    except KeyboardInterrupt:
        return 130, "interrupted"
    except SystemExit as exc:                  # a check of the harness or the benchmark: it has printed its message
        if exc.code in (0, None):
            raise
        return 2, "a check of the case or the scenario stopped the run; its message is on stderr"
    except Exception as exc:                   # noqa: BLE001 - one object with the reason, whatever went wrong
        return 1, "%s: %s" % (type(exc).__name__, exc)


def write_host(ctx: SimpleNamespace, doc: Mapping[str, Any]) -> None:
    """``host.json``, whole or not at all."""
    part = ctx.out / "host.json.part"
    try:
        part.write_bytes(paid.json_bytes(doc, ctx.key, indent=2))
        os.replace(str(part), str(ctx.out / "host.json"))
    finally:
        if part.exists():
            part.unlink()


def close(ctx: SimpleNamespace, code: int, reason: Optional[str]) -> int:
    """The closing steps, with signals held: deletes the scratch home, scans ``DIR`` for the key, writes ``host.json`` and prints
    the answer. A step that fails is a problem in that answer, and the steps after it still run; when ``host.json`` cannot be
    written, the answer carries its content (``host``)."""
    doc, problems, written = ctx.doc, ctx.doc["problems"], False
    for folder, name, shown_in in ((ctx.helper_dir, "the key helper's directory", problems),
                                   (ctx.scratch, "the scratch home", doc["warnings"])):
        if folder is not None:
            shutil.rmtree(str(folder), ignore_errors=True)
            if os.path.lexists(str(folder)):
                shown_in.append("%s could not be deleted" % name)
    if ctx.args is not None:
        made = {entry["run"] for entry in doc["sessions"]}
        doc["sessions_not_run"] = [{"run": run, "reason": reason} for run in ctx.args.run if run not in made]
    if reason is not None and reason not in problems:
        problems.append(reason)
    if ctx.out is not None:
        try:
            unscanned = paid.redact_tree(ctx.out, ctx.key)["unscanned"]
        except Exception as exc:               # noqa: BLE001 - as every closing step
            unscanned = ["the whole directory (%s)" % type(exc).__name__]
        if unscanned:
            problems.append("%d path(s) not scanned for the key: %s" % (len(unscanned), ", ".join(unscanned[:SHOWN])))
    code = code or (1 if problems else 0)
    doc.update(ok=code == 0, reason=reason or (problems[0] if problems else None))
    if ctx.out is not None:
        try:
            doc = scrub(doc, private_names(ctx.out))
            write_host(ctx, doc)
            written = True
        except Exception as exc:               # noqa: BLE001 - as every closing step
            problem = "host.json could not be written (%s)" % type(exc).__name__
            code = code or 1
            doc = dict(doc, ok=False, reason=doc["reason"] or problem, problems=doc["problems"] + [problem])
    shown = {name: doc[name] for name in ("ok", "reason", "problems", "warnings", "commit", "claude_version", "sessions_not_run")}
    shown.update(skills_listed=None if doc["skills_listed"] is None else len(doc["skills_listed"]),
                 sessions=[{name: s[name] for name in ("run", "run_id", "status", "cost_usd")} for s in doc["sessions"]],
                 out=None if ctx.out is None else str(ctx.out))
    if ctx.out is not None and not written:
        shown["host"] = doc
    paid.write_out(paid.json_bytes(shown, ctx.key), ctx.key)
    return code


def main(argv: Sequence[str]) -> int:
    SIGNALS.install()
    doc: Dict[str, Any] = {"ok": False, "reason": None, "problems": [], "warnings": [], "date": harness.now_utc(),
                           "os": "%s %s %s" % (platform.system(), platform.release(), platform.machine()),
                           "claude_version": None, "source": None, "ref": None, "commit": None, "installed": None,
                           "skills_listed": None, "skills_missing": None, "agents_listed": None, "sessions": [],
                           "sessions_not_run": [], "sessions_not_requested": None}
    ctx = SimpleNamespace(args=None, out=None, scratch=None, helper_dir=None, exe=None, help="",
                          key=os.environ.get(KEY_VAR, ""), doc=doc)
    try:
        code, reason = attempt(ctx, argv)
        SIGNALS.hold()
    except KeyboardInterrupt:                  # between the end of the check and the line above
        code, reason = 130, "interrupted"
    return close(ctx, code, reason)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
