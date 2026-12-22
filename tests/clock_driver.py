"""Runs one of the repository's scripts with the local clock fixed, for the tests only (``helpers.pinned``).

Usage: python3 -I tests/clock_driver.py [--at H:M] SCRIPT [args]

``time.localtime()`` without an argument gives ``--at``, else ``QA_TEST_NOW``, else midday, so whether the quiet window
(``run_skill_eval.in_quiet_window``) is in force never depends on when the suite runs. The script runs as ``__main__`` in this
process, so its process id, signals and exit code are its own. A Python script it starts in turn (``sys.executable -I
SCRIPT``) is started through this driver with the same clock, named on the command line: the benchmark harness gives its
children an environment built from scratch. The scripts themselves read no test variable.
"""
from __future__ import annotations

import os
import runpy
import subprocess
import sys
import time

argv = sys.argv[1:]
clock = os.environ.get("QA_TEST_NOW", "12:00")
if argv[:1] == ["--at"]:
    clock, argv = argv[1], argv[2:]
hour, minute = (int(part) for part in clock.split(":"))
real_localtime, real_popen = time.localtime, subprocess.Popen
time.localtime = lambda *a: real_localtime(*a) if a else time.struct_time((2026, 1, 1, hour, minute, 0, 3, 1, 0))


class PinnedPopen(real_popen):
    def __init__(self, args, *rest, **given):
        if isinstance(args, list) and args[:2] == [sys.executable, "-I"] and str(args[2]).endswith(".py"):
            args = args[:2] + [os.path.abspath(__file__), "--at", clock] + args[2:]
        super().__init__(args, *rest, **given)


subprocess.Popen = PinnedPopen
sys.argv = argv
runpy.run_path(argv[0], run_name="__main__")
