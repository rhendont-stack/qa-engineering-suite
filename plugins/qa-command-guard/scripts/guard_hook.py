"""PreToolUse hook of the qa-command-guard plugin: checks a Bash command with the kernel's own command guard.

Claude Code writes the hook input as JSON on stdin. The hook is active only while a QA workspace is: it looks for a
``.qa/config.json`` in the input's ``cwd`` and its parents, with the kernel's own ``find_workspace``, and says nothing
when there is none. In a workspace it classifies the command with ``guard.classify`` (declared activity
``static-analysis``, the least one, so every rule that adds an activity shows up as a grant) and answers:

* guard ``deny``          -> ``deny``, reason ``qa-command-guard: <rule id>: <reason>``
* guard ``require_grant`` -> ``ask``, reason naming the activities the command needs
* guard ``allow``         -> no output: the host's own permission flow applies

A call of the suite's launcher (``python3 <dir>/scripts/qa.py ...``) with no shell metacharacter gets no decision either:
``qa run`` applies the same guard to what it runs. That holds by identity, not by shape: the file's bytes match the
launcher hash shipped beside this hook (``launcher.sha256``, written by ``tools/vendor_kernel.py``); its directory, which
the interpreter searches first, holds nothing importable but the helper scripts the skills ship, byte for byte (listed in
the same file); and the ``_kernel/`` beside it carries this hook's own manifest, verifies against it, and holds only
directories and regular files, with no compiled code. Any other launcher-shaped call goes to the guard like every other
command. Input the hook cannot read, a config or policy the kernel refuses, and
any other exception give ``ask``. A command over ``MAX_COMMAND_BYTES`` gets ``ask`` at once: the guard's time grows faster
than the command's length (measured, see the README), and the host gives the hook 10 seconds. Where ``SIGALRM`` exists the
check also runs under a ``DEADLINE_S`` timer and asks with reason ``deadline`` when it expires. The exit status is always
0, and nothing is written to stderr.

The kernel is the vendored copy in ``_kernel/`` beside this file (``tools/vendor_kernel.py`` keeps it current).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import signal
import stat
import sys
from pathlib import Path
from typing import Any, Dict, FrozenSet, Mapping, Optional, TextIO, Tuple

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "_kernel"))  # -I ignores PYTHONPATH; this is the only source

try:
    from qa import config, guard, integrity, workspace
    from qa.canonical import bounded_int, loads
    _IMPORT_ERROR: Optional[str] = None
except Exception as exc:  # the hook must still answer, so the failure is reported as an ask
    config = guard = integrity = workspace = loads = bounded_int = None  # type: ignore[assignment]
    _IMPORT_ERROR = type(exc).__name__

ACTIVITY = "static-analysis"
MAX_COMMAND_BYTES = 4096    # the largest measured size whose slowest command shape took 2 s or less on the slower image
MAX_INPUT_BYTES = 64 * 1024  # the whole stdin payload, read in bytes
DEADLINE_S = 5.0             # half of the 10 s the host allows
# The shell's own metacharacters, and the ones it expands in a word (pattern, brace, tilde, history, comment): a command
# holding any of them is classified as a whole string, never passed through as a plain launcher call.
METACHARACTERS = frozenset(";&|$()<>`\\\n\r*?[]{}~!#")
LAUNCHER_HASH_FILE = "launcher.sha256"  # beside this file: the sha256 of the shipped launcher, one line "<hex>  qa.py"
MAX_LAUNCHER_BYTES = 64 * 1024
MAX_MANIFEST_BYTES = 1 << 20


class _Deadline(BaseException):
    """Raised by the timer; not an ``Exception``, so no handler inside the kernel can swallow it."""


def answer(verdict: str, reason: str) -> Dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": verdict,
                                   "permissionDecisionReason": reason}}


def could_not_check(error: object) -> Dict[str, Any]:
    name = error if isinstance(error, str) else type(error).__name__
    return answer("ask", "qa-command-guard could not check this command: %s" % name)


def find_workspace(start: Path) -> Optional["workspace.Workspace"]:
    """The kernel's workspace for ``start`` (the nearest ancestor holding ``.qa/config.json``), or None when there is none."""
    try:
        return workspace.find_workspace(Path(start))
    except Exception as exc:
        if getattr(exc, "code", None) == "no_workspace":
            return None
        raise


def _shipped_hashes() -> Tuple[Optional[str], FrozenSet[Tuple[str, str]]]:
    """From ``launcher.sha256`` beside this hook: the sha256 of the launcher the suite ships (its first line,
    ``<hex>  qa.py``), and the ``(name, sha256)`` of every helper script the skills ship beside it (the other lines). None,
    and then no call passes through, when the file is absent or a line is not well formed."""
    try:
        with open(str(HERE / LAUNCHER_HASH_FILE), "rb") as handle:
            text = handle.read(MAX_MANIFEST_BYTES + 1).decode("ascii")
    except (OSError, UnicodeDecodeError):
        return None, frozenset()
    lines = text.split("\n")
    if len(text) > MAX_MANIFEST_BYTES or lines[-1] != "":
        return None, frozenset()
    parsed = [re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9_.-]+)", line) for line in lines[:-1]]
    if not parsed or any(found is None for found in parsed) or parsed[0].group(2) != "qa.py":
        return None, frozenset()
    return parsed[0].group(1), frozenset((found.group(2), found.group(1)) for found in parsed[1:])


SHIPPED_LAUNCHER, SHIPPED_HELPERS = _shipped_hashes()
# Names the interpreter can import from a directory on its path; a name ending in one of these beside the launcher
# would be found ahead of the standard library.
IMPORTABLE_SUFFIXES = (".py", ".pyc", ".pyo", ".pyw", ".pyd", ".so")


def _read(path: Path, limit: int) -> Optional[bytes]:
    """The bytes of a regular file of at most ``limit`` bytes, else None."""
    try:
        if not path.is_file():
            return None
        with open(str(path), "rb") as handle:
            data = handle.read(limit + 1)
    except OSError:
        return None
    return data if len(data) <= limit else None


def _kind(path: str) -> Optional[int]:
    try:
        return stat.S_IFMT(os.lstat(path).st_mode)
    except OSError:
        return None


def _kernel_tree_is_plain(kernel: Path) -> bool:
    """Whether ``kernel`` is a directory that holds only directories and regular files (no link, no other entry type, which
    the manifest check does not see) and no compiled code (which the manifest does not cover and Python may load before
    the source)."""
    if _kind(str(kernel)) != stat.S_IFDIR:
        return False
    for here, directories, names in os.walk(str(kernel)):
        for name in directories:
            if name == "__pycache__" or _kind(os.path.join(here, name)) != stat.S_IFDIR:
                return False
        for name in names:
            if name.lower().endswith((".pyc", ".pyo")) or _kind(os.path.join(here, name)) != stat.S_IFREG:
                return False
    return True


def _launcher_directory_is_shipped(directory: Path) -> bool:
    """Whether the launcher's directory, which the interpreter searches first, holds only what the suite ships there: the
    launcher, ``_kernel/``, and helper scripts whose name and bytes are in ``SHIPPED_HELPERS``. A regular file no import can
    load (a name with no importable suffix) may sit there too; any other entry (a directory, a link, a module not shipped
    or changed) means the call could load code that is not the shipped set."""
    try:
        entries = sorted(os.listdir(str(directory)))
    except OSError:
        return False
    for name in entries:
        path = os.path.join(str(directory), name)
        if name == "_kernel":
            continue  # checked as the kernel
        if _kind(path) != stat.S_IFREG:
            return False
        if name == "qa.py" or not name.lower().endswith(IMPORTABLE_SUFFIXES):
            continue  # the launcher is hashed on its own; a name no import finds loads nothing
        data = _read(Path(path), MAX_LAUNCHER_BYTES * 16)
        if data is None or (name, hashlib.sha256(data).hexdigest()) not in SHIPPED_HELPERS:
            return False
    return True


def shipped_launcher(path: Path) -> bool:
    """Whether ``path`` is the launcher the suite ships, where everything the call could load is the shipped set: its bytes
    hash to ``SHIPPED_LAUNCHER``; its directory holds nothing importable but shipped helpers
    (``_launcher_directory_is_shipped``); and the ``_kernel/`` beside it holds this hook's own manifest, matches it, and
    has only directories and regular files, with no compiled code (``_kernel_tree_is_plain``)."""
    if SHIPPED_LAUNCHER is None or integrity is None:
        return False
    try:
        real = path.resolve(strict=True)
    except (OSError, RuntimeError):
        return False
    data = _read(real, MAX_LAUNCHER_BYTES)
    if data is None or hashlib.sha256(data).hexdigest() != SHIPPED_LAUNCHER:
        return False
    if not _launcher_directory_is_shipped(real.parent):
        return False
    kernel = real.parent / "_kernel"
    own = _read(HERE / "_kernel" / integrity.MANIFEST, MAX_MANIFEST_BYTES)
    if own is None or _read(kernel / integrity.MANIFEST, MAX_MANIFEST_BYTES) != own or not _kernel_tree_is_plain(kernel):
        return False
    return integrity.kernel_integrity(kernel)["status"] == "ok"


def launcher_call(command: str, cwd: Path) -> bool:
    """True for ``python3|python <dir>/scripts/qa.py ...`` with no shell metacharacter, where that file is the shipped
    launcher beside the shipped kernel (``shipped_launcher``)."""
    if any(ch in METACHARACTERS for ch in command):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if len(words) < 2 or words[0] not in ("python3", "python"):
        return False
    path = Path(words[1])
    path = path if path.is_absolute() else Path(cwd) / path
    return path.name == "qa.py" and path.parent.name == "scripts" and shipped_launcher(path)


def workspace_config(ws: "workspace.Workspace") -> dict:
    """The workspace's config as ``qa guard check`` reads it: validated, or the raw object for a newer schema."""
    if workspace.check_schema_version(ws, for_write=False) == "schema_newer":
        return loads(workspace.read_config(ws))
    return config.load_config(ws)


def _on_alarm(signum: int, frame: object) -> None:
    raise _Deadline()


def decide(payload: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The hook output for one input, or None for no decision."""
    timer = hasattr(signal, "SIGALRM") and hasattr(signal, "setitimer")
    previous = None
    armed = False
    try:
        if timer:
            try:
                previous = signal.signal(signal.SIGALRM, _on_alarm)
                signal.setitimer(signal.ITIMER_REAL, DEADLINE_S)
                armed = True
            except ValueError:  # not the main thread: the size cap alone applies
                previous = None
        return _decide(payload)
    except _Deadline:
        return could_not_check("deadline")
    finally:
        if armed:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous if previous is not None else signal.SIG_DFL)


def _decide(payload: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    try:
        if _IMPORT_ERROR is not None:
            return could_not_check(_IMPORT_ERROR)
        if not isinstance(payload, Mapping) or not isinstance(payload.get("tool_name"), str):
            return could_not_check("InvalidInput")
        if payload["tool_name"] != "Bash":
            return None
        cwd = payload.get("cwd")
        where = Path(cwd) if isinstance(cwd, str) and cwd else Path.cwd()
        ws = find_workspace(where)
        if ws is None:
            return None  # no QA work is active here
        tool_input = payload.get("tool_input")
        command = tool_input.get("command") if isinstance(tool_input, Mapping) else None
        if not isinstance(command, str) or not command.strip():
            return could_not_check("InvalidInput")
        size = len(command.encode("utf-8", "surrogatepass"))
        if size > MAX_COMMAND_BYTES:
            return could_not_check("InputTooLarge (%d bytes; the limit is %d)" % (size, MAX_COMMAND_BYTES))
        if launcher_call(command, where):
            return None
        verdict = guard.classify(command, shell=True, ws_root=ws.root, qa_dir=ws.qa_dir, config=workspace_config(ws),
                                 declared_activity=ACTIVITY, cwd=where)
        if verdict.decision == "deny":
            return answer("deny", "qa-command-guard: %s: %s" % (verdict.rule_id, verdict.reason))
        if verdict.decision == "require_grant":
            needs = [a for a in verdict.required_activities if a != ACTIVITY] or list(verdict.required_activities)
            return answer("ask", "qa-command-guard: %s: this command needs a grant for %s. %s" % (
                verdict.rule_id, ", ".join(needs), verdict.reason))
        return None
    except Exception as exc:
        return could_not_check(exc)


def main(stdin: Any = sys.stdin, stdout: TextIO = sys.stdout) -> int:
    try:
        source = getattr(stdin, "buffer", stdin)  # bytes where the stream has them, so the cap means bytes
        data = source.read(MAX_INPUT_BYTES + 1)
        if isinstance(data, str):
            data = data.encode("utf-8", "surrogatepass")
        if len(data) > MAX_INPUT_BYTES:
            out: Optional[Dict[str, Any]] = could_not_check(
                "InputTooLarge (over %d bytes; the limit is %d)" % (MAX_INPUT_BYTES, MAX_INPUT_BYTES))
        else:
            try:
                payload = json.loads(data.decode("utf-8"), parse_int=bounded_int)
            except ValueError:  # includes UnicodeDecodeError
                payload = None
            out = decide(payload) if isinstance(payload, dict) else could_not_check("InvalidInput")
        if out is not None:
            stdout.write(json.dumps(out) + "\n")
            stdout.flush()
    except Exception as exc:
        try:
            stdout.write(json.dumps(could_not_check(exc)) + "\n")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
