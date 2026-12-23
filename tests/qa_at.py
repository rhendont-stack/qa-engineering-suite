"""Runs the ``qa`` launcher with the kernel's clock fixed, for the tests only (``qa_cli(..., now=...)``).

Usage: python3 tests/qa_at.py TIME LAUNCHER [args], with TIME as ``datetime.fromisoformat`` reads it, offset included.

``qa.ids.now_utc`` is the only place the kernel reads the date from; it gives TIME here. The launcher then runs as ``__main__``
in this process, with its own arguments, output and exit code. The kernel itself reads no test variable.
"""
from __future__ import annotations

import runpy
import sys
from datetime import datetime, timezone
from pathlib import Path

now = datetime.fromisoformat(sys.argv[1]).astimezone(timezone.utc)
sys.argv = sys.argv[2:]
sys.dont_write_bytecode = True
sys.path[0] = str(Path(sys.argv[0]).resolve().parents[1] / "kernel")   # this folder is no part of the launcher's path

import qa.ids  # noqa: E402

qa.ids.now_utc = lambda: now
runpy.run_path(sys.argv[0], run_name="__main__")
