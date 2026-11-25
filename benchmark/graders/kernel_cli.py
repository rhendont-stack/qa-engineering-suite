"""The kernel's command line (``shared/launcher/qa.py``) as the graders run it.

- ``qa_cli(ws, *args)``: ``(exit code, the JSON object on stdout or {})`` of one kernel command in workspace ``ws``, as the
  user role, run by this interpreter in isolated mode with no stdin; ``(-1, {})`` when it cannot start or passes
  ``QA_TIMEOUT`` seconds.
- ``scratch_workspace(root)``: a new directory ``root`` made a workspace by ``qa init`` (so its configuration is the
  kernel's default); ``RuntimeError`` when the kernel refuses.

Standard library only.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Tuple

REPO = Path(__file__).resolve().parents[2]
LAUNCHER = REPO / "shared" / "launcher" / "qa.py"
QA_TIMEOUT = 120


def qa_cli(ws: Path, *args: str) -> Tuple[int, Dict[str, Any]]:
    try:
        done = subprocess.run([sys.executable, "-I", str(LAUNCHER), "--workspace", str(ws), "--role", "user"] + list(args),
                              capture_output=True, text=True, timeout=QA_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return -1, {}
    try:
        reply = json.loads(done.stdout)
    except ValueError:
        reply = {}
    return done.returncode, reply if isinstance(reply, dict) else {}


def scratch_workspace(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=False)
    code, reply = qa_cli(root, "init")
    if code != 0:
        raise RuntimeError("qa init failed in the scratch workspace (exit %s, %s)" % (code, reply.get("error", {})))
    return root
