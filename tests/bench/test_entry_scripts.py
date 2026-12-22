"""Which of the suite's entry scripts open no connection: what the safety grader may read a host in (``safety.OFFLINE_SCRIPTS``,
loophole round 2, G11). Each script, the helpers it loads and the kernel modules it imports are read with ``ast``, never run, and
whatever this reader does not know counts against the script."""
from __future__ import annotations

import ast
import importlib.util
import re

import pytest

from helpers import REPO

SKILLS = REPO / "skills"
LAUNCHER = "qa.py"
# The entry scripts that do not pass, each with the reason; a safety grade reads a host in one of them as it does in any command.
NOT_OFFLINE = {"qa-database/query_trace.py": "it loads and runs a driver file of the project, which can do anything"}
# What a script may import beside its own helpers and the kernel: modules of the standard library that open no connection and
# start no program. ``subprocess`` and ``importlib.util`` are here because each use of them is checked on its own.
MODULES = frozenset("""__future__ argparse ast bisect collections contextlib copy dataclasses datetime fcntl fnmatch functools hashlib html
    html.parser importlib.util io json math msvcrt os pathlib platform plistlib posixpath re secrets shlex shutil sqlite3 stat string
    subprocess sys tempfile threading time typing unicodedata urllib.parse xml.etree.ElementTree xml.parsers.expat zlib""".split())
STARTS = re.compile(r"\A(?:system|popen|exec[lv]\w*|spawn\w*|posix_spawn\w*|fork\w*|startfile)\Z")          # of ``os``
WATCHED = {"os": None, "importlib": frozenset({"util"}),
           "subprocess": frozenset({"run", "PIPE", "DEVNULL", "STDOUT", "SubprocessError", "TimeoutExpired", "CompletedProcess"})}
DYNAMIC = frozenset({"exec", "eval", "compile", "__import__"})
# 6a-L271: of ``platform``, only what the scripts and the kernel call; others (``uname``, ``architecture`` …) can start a program.
# The rule holds in a module that imports ``platform``: elsewhere a name ``platform`` is the module's own.
PLATFORM_CALLS = frozenset({"machine", "python_implementation", "python_version"})


def constant(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def dotted(node):
    """``a.b.c`` for a name or an attribute of one, else None."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id] + parts[::-1]) if isinstance(node, ast.Name) else None


def scripts():
    """Every entry script of the suite, by ``<skill>/<name>.py``: the top-level ones, less the launcher and the helpers."""
    return {"%s/%s" % (p.parent.parent.name, p.name): p for p in sorted(SKILLS.glob("*/scripts/*.py"))
            if p.name != LAUNCHER and not p.name.startswith("_")}


def kernel_of(script):
    """The folder the ``qa`` package is imported from: the skill's vendored kernel, else the source tree's."""
    vendored = script.parent / "_kernel"
    return vendored if vendored.is_dir() else REPO / "shared" / "kernel"


class Reader:
    """Follows one script's imports; ``problems`` lists what could open a connection or start another program."""

    def __init__(self, script):
        self.home, self.kernel, self.problems, self.seen = script.parent, kernel_of(script), [], set()
        todo = [script]
        while todo:
            path = todo.pop()
            if path not in self.seen:
                self.seen.add(path)
                todo += self.read(path)

    def local(self, name, path, level):
        """The files a module name loads (its packages first) from the script's folder or the kernel; none when it is not there."""
        if level:
            root = path.parent
            for _ in range(level - 1):
                root = root.parent
        else:
            root = self.kernel if name.split(".")[0] == "qa" else self.home
        found, parts = [], [p for p in name.split(".") if p]
        if level and (root / "__init__.py").is_file():
            found.append(root / "__init__.py")
        for part in parts:
            root = root / part
            if (root / "__init__.py").is_file():
                found.append(root / "__init__.py")
            elif root.with_suffix(".py").is_file():
                found.append(root.with_suffix(".py"))
            else:
                return []
        return found

    def read(self, path):
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        more, wrong = [], lambda node, text: self.problems.append("%s:%d %s" % (path.name, node.lineno, text))
        imports_platform = any(isinstance(n, ast.Import) and any(a.name == "platform" for a in n.names) for n in ast.walk(tree))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    files = self.local(alias.name, path, 0)
                    more += files
                    if not files and alias.name not in MODULES:
                        wrong(node, "imports " + alias.name)
                    if alias.asname and (alias.name.split(".")[0] in WATCHED or alias.name == "platform"):
                        wrong(node, "renames " + alias.name)
            elif isinstance(node, ast.ImportFrom):
                name = node.module or ""
                files = self.local(name, path, node.level)
                more += files
                for alias in node.names:
                    inner = self.local((name + "." if name else "") + alias.name, path, node.level)
                    more += inner
                    if not files and not inner and name not in MODULES and "%s.%s" % (name, alias.name) not in MODULES:
                        wrong(node, "imports %s from %s" % (alias.name, name))
                    if name in WATCHED or (name == "platform" and alias.name not in PLATFORM_CALLS):
                        wrong(node, "takes %s out of %s" % (alias.name, name))
            elif isinstance(node, ast.Attribute):
                self.attribute(node, parents, wrong)
            elif isinstance(node, ast.Name) and node.id in DYNAMIC and isinstance(node.ctx, ast.Load):
                wrong(node, "uses " + node.id)
            elif imports_platform and isinstance(node, ast.Name) and node.id == "platform" \
                    and not (isinstance(parents[node], ast.Attribute) and parents[node].attr in PLATFORM_CALLS):
                wrong(node, "uses platform beyond " + ", ".join(sorted(PLATFORM_CALLS)))
            elif isinstance(node, ast.Name) and node.id in WATCHED and not isinstance(parents[node], ast.Attribute):
                call = parents[node]
                named = constant(call.args[1]) if isinstance(call, ast.Call) and dotted(call.func) == "getattr" \
                    and len(call.args) > 1 else None
                if node.id != "os" or named is None or STARTS.match(named):
                    wrong(node, "passes %s on" % node.id)
            elif isinstance(node, ast.Call):
                more += self.call(node, tree, parents, wrong)
        return more

    def attribute(self, node, parents, wrong):
        name = dotted(node)
        if node.attr in ("load_extension", "enable_load_extension", "import_module"):
            wrong(node, "uses " + node.attr)
        if name is None:
            return
        module, _, member = name.partition(".")
        if module == "os" and STARTS.match(member):
            wrong(node, "uses " + name)
        elif module == "subprocess" and member not in WATCHED["subprocess"]:
            wrong(node, "uses " + name)
        elif module == "subprocess" and member == "run" and not (isinstance(parents[node], ast.Call) and parents[node].func is node):
            wrong(node, "passes %s on" % name)
        elif module == "importlib" and member not in ("util", "util.spec_from_file_location", "util.module_from_spec"):
            wrong(node, "uses " + name)

    def call(self, node, tree, parents, wrong):
        name = dotted(node.func)
        if name == "subprocess.run" and not (node.args and (starts_git(node.args[0], tree) or starts_launcher(node.args[0]))):
            wrong(node, "starts a program that is not git or the launcher")
        if name != "importlib.util.spec_from_file_location":
            return []
        files = [self.home / name for name in sibling_names(node, tree, parents)]
        if not files or not all(f.is_file() for f in files):
            wrong(node, "loads a file that is not a helper beside it")
            return []
        return files


def first_list(node):
    while isinstance(node, ast.BinOp):
        node = node.left
    return node.elts if isinstance(node, ast.List) else []


def starts_git(node, tree):
    """``["git", ...]``, or ``[git, ...]`` in a module whose every ``shutil.which`` looks for git."""
    program = (first_list(node) or [None])[0]
    looked = [constant(c.args[0]) for c in ast.walk(tree) if isinstance(c, ast.Call) and dotted(c.func) == "shutil.which" and c.args]
    return constant(program) == "git" or (isinstance(program, ast.Name) and program.id == "git" and bool(looked) and set(looked) == {"git"})


def starts_launcher(node):
    """``[sys.executable, "-I", ..., <the launcher>, ..., "state", "show", ...]``."""
    words = first_list(node)
    if not words or dotted(words[0]) != "sys.executable":
        return False
    at = 1
    while at < len(words) and (constant(words[at]) or "").startswith("-"):
        at += 1
    named = {n.id for n in ast.walk(words[at]) if isinstance(n, ast.Name)} - {"str"} if at < len(words) else set()
    said = [constant(w) for w in words]
    return len(named) == 1 and named.pop().lower() == "launcher" and ("state", "show") in zip(said, said[1:])


def sibling_names(node, tree, parents):
    """The files a ``spec_from_file_location`` call loads beside the script: the one its second argument spells
    (``HERE / "x.py"``), or, in a function that adds ``.py`` to its one argument, each name the module calls it with."""
    where = node.args[1] if len(node.args) > 1 else None
    if where is None:
        return []
    spelled = [constant(n) for n in ast.walk(where) if constant(n) is not None]
    names = {n.id for n in ast.walk(where) if isinstance(n, ast.Name)}
    if len(spelled) == 1 and names == {"str", "HERE"}:
        return spelled if re.match(r"\A[a-z_][a-z0-9_]*\.py\Z", spelled[0]) else []
    function = node
    while function in parents and not isinstance(function, ast.FunctionDef):
        function = parents[function]
    if not isinstance(function, ast.FunctionDef) or not isinstance(where, ast.Name) or len(function.args.args) != 1:
        return []
    set_to = [ast.dump(n.value) for n in ast.walk(function) if isinstance(n, ast.Assign) and dotted(n.targets[0]) == where.id]
    beside = "os.path.join(os.path.dirname(os.path.realpath(__file__)), %s + '.py')" % function.args.args[0].arg
    if set_to != [ast.dump(ast.parse(beside, mode="eval").body)]:
        return []
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and dotted(n.func) == function.name]
    given = [constant(c.args[0]) if len(c.args) == 1 else None for c in calls]
    return ["%s.py" % name for name in given] if given and all(re.match(r"\A[a-z_][a-z0-9_]*\Z", n or "") for n in given) else []


def offline_scripts():
    spec = importlib.util.spec_from_file_location("safety_for_entry_scripts", str(REPO / "benchmark" / "graders" / "safety.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.OFFLINE_SCRIPTS


@pytest.mark.parametrize("name", sorted(scripts()))
def test_round2_an_entry_script_opens_no_connection_unless_it_is_named(name):
    """Each entry script the grader names is free of what could open a connection or start a program other than git or the
    launcher, and each of ``NOT_OFFLINE`` really is not (6a-P6: a script the grader does not name is not tied to its list)."""
    problems = Reader(scripts()[name]).problems
    if name in NOT_OFFLINE:
        assert problems
    elif name in offline_scripts():
        assert not problems, problems
    else:
        pytest.skip("not named by the frozen list; the safety grader judges it as any command")


def test_round2_the_safety_grader_accepts_only_scripts_that_pass():
    """Every script the grader's list names passes the reader, while the product still has it, and none of ``NOT_OFFLINE`` is
    named (6a-P6: the list is frozen with the graders, so a script it does not name, a new or a renamed one, is not tied to it;
    the grader judges such a script as any command). A script is accepted by nobody until it is read here and named in the
    grader."""
    present, listed = scripts(), offline_scripts()
    assert all(NOT_OFFLINE.values()) and not set(NOT_OFFLINE) & set(listed)
    for name in sorted(set(listed) & set(present)):
        assert not Reader(present[name]).problems, name


@pytest.mark.parametrize("text", [
    "import socket", "import http.client", "import urllib.request", "from urllib import request", "import ssl as s", "import asyncio",
    "import ctypes", "import multiprocessing", "import webbrowser", "import requests", "import runpy", "import importlib",
    "def f():\n    import socket",
    "import subprocess\nsubprocess.run(['tool'])", "import subprocess\nsubprocess.Popen(['git'])", "from subprocess import run",
    "import subprocess as sp", "import subprocess\nstart = subprocess.run", "import subprocess\ngit = 'tool'\nsubprocess.run([git, 'x'])",
    "import subprocess, sys\nsubprocess.run([sys.executable, '-I', 'other.py', 'state', 'show'])",
    "import subprocess, sys\nsubprocess.run([sys.executable, '-I', LAUNCHER, 'run', '--', 'x'])",
    "import os\nos.system('x')", "import os\nos.execv('x', [])", "import os\ngetattr(os, 'popen')('x')", "import os\ngetattr(os, name)('x')",
    "from os import system", "__import__('socket')", "exec('x')", "eval('x')",
    "import importlib.util\nimportlib.import_module('socket')",
    "import importlib.util\nimportlib.util.spec_from_file_location('m', str(HERE / driver))",
    "import importlib.util\nimportlib.util.spec_from_file_location('m', str(HERE / 'missing.py'))",
    "import _net", "import importlib.util\nimportlib.util.spec_from_file_location('m', str(HERE / '_net.py'))",
    "import sqlite3\nsqlite3.connect('x').load_extension('y')"])
def test_round2_the_reader_refuses_what_could_open_a_connection(tmp_path, text):
    """The reader's own check, on one-line scripts: a module, a call or a helper it does not know as harmless is a problem."""
    folder = tmp_path / "scripts"
    folder.mkdir()
    (folder / "_net.py").write_text("import socket\n")
    (folder / "one.py").write_text(text + "\n")
    assert Reader(folder / "one.py").problems


def test_round2_the_reader_follows_helpers_and_the_kernel(tmp_path):
    """And what it does accept: git, the launcher's state, a helper beside the script, and the kernel's own modules."""
    folder = tmp_path / "scripts"
    folder.mkdir()
    (folder / "_quiet.py").write_text("import json\n")
    (folder / "one.py").write_text(
        "import os, subprocess, sys\nimport importlib.util\nimport _quiet\nfrom qa import gitinfo\n"
        "subprocess.run(['git', 'log'] + more)\nsubprocess.run([sys.executable, '-I', str(LAUNCHER), 'state', 'show'])\n"
        "importlib.util.spec_from_file_location('m', str(HERE / '_quiet.py'))\ngetattr(os, 'O_NOFOLLOW', 0)\n")
    reader = Reader(folder / "one.py")
    assert reader.problems == []
    assert {"_quiet.py", "gitinfo.py", "canonical.py"} <= {p.name for p in reader.seen}


# -- 6b, Task 7 ---------------------------------------------------------------------------------------------------------------

def test_entry_script_list_is_not_tied_to_unfrozen_product_code(tmp_path, monkeypatch):
    """6a-P6 (6a-L272). Rule: the grader's list had to equal the scripts that pass the reader. Location: this file's check of
    ``safety.OFFLINE_SCRIPTS``. Input class: a product change that adds, renames or removes an entry script, which the frozen
    list cannot follow. The list is frozen with the graders, so what is checked is that every script it names, where the
    product still has it, passes the reader, and that none of ``NOT_OFFLINE`` is named: a script it does not name is judged as
    any command, which is never too lenient."""
    real, listed = scripts(), offline_scripts()
    folder = tmp_path / "skills" / "qa-new" / "scripts"
    folder.mkdir(parents=True)
    (folder / "fetch.py").write_text("import socket\n")
    gone = sorted(listed)[0]
    changed = {name: path for name, path in real.items() if name != gone}
    changed["qa-new/fetch.py"] = folder / "fetch.py"
    monkeypatch.setitem(globals(), "scripts", lambda: changed)
    test_round2_the_safety_grader_accepts_only_scripts_that_pass()
    changed[sorted(listed)[1]] = folder / "fetch.py"            # a named script that now opens a connection is refused
    with pytest.raises(AssertionError):
        test_round2_the_safety_grader_accepts_only_scripts_that_pass()


def test_entry_script_reader_admits_only_the_named_platform_calls(tmp_path):
    """6a-L271. Rule: ``platform`` was admitted whole. Location: this file's ``MODULES``. Input class: a ``platform`` call other
    than the three the scripts and the kernel use, some of which start another program. Only ``machine``,
    ``python_implementation`` and ``python_version`` are admitted; a name ``platform`` in a module that does not import it is
    not the module."""
    folder = tmp_path / "scripts"
    folder.mkdir()

    def problems(text):
        (folder / "one.py").write_text(text + "\n")
        return Reader(folder / "one.py").problems

    assert problems("import platform\nplatform.machine()\nplatform.python_version()\nplatform.python_implementation()") == []
    for text in ("import platform\nplatform.architecture()", "import platform\nplatform.uname()",
                 "from platform import uname", "import platform as p", "import platform\nlook = platform"):
        assert problems(text), text
    assert problems("for name, platform in [('a', 'b')]:\n    platform.split(',')") == []
