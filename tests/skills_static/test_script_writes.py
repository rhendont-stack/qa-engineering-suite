"""Skill scripts write only through an exclusive-create helper.

An AST scan of ``skills/*/scripts/*.py`` (the vendored ``_kernel/`` copies and the ``qa.py`` launcher are not skill scripts).
A write call is ``open`` with a mode that holds ``w``, ``a``, ``x`` or ``+``, ``.write_text``, ``.write_bytes`` or ``os.open``
with ``O_CREAT``. It passes only inside a function whose name starts with ``write_`` and whose body uses ``os.O_EXCL``, or as a
call to the kernel's atomic write (``write_atomic``). Anything else is listed by path and line, or named in ``ALLOWED`` with its
reason. The exclusive helpers are copies only where a script must run as a single file in a container, and the copies of one
family are the same text (FND-063). The readers of project files hold the limits their siblings hold (FND-072).
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
from typing import Dict, Iterator, List, Optional, Tuple

import pytest

from helpers import REPO

SCRIPT_FILES = sorted(p for p in (REPO / "skills").glob("*/scripts/*.py") if p.name != "qa.py")

# (path relative to the repository, enclosing function) -> why the write is not through the exclusive helper.
ALLOWED: Dict[Tuple[str, str], str] = {
    ("skills/qa-codebase-intelligence/scripts/write_map.py", "write"):
        "appends one line to its writes log through a no-follow open: an append-only file, which a replacing write would lose",
}


def functions_with_parents(tree: ast.AST) -> Iterator[Tuple[ast.AST, Optional[ast.AST]]]:
    """Every node with its nearest enclosing function (None at module level)."""
    def visit(node: ast.AST, function: Optional[ast.AST]) -> Iterator[Tuple[ast.AST, Optional[ast.AST]]]:
        yield node, function
        inner = node if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else function
        for child in ast.iter_child_nodes(node):
            yield from visit(child, inner)
    yield from visit(tree, None)


def mode_text(call: ast.Call, position: int) -> Optional[str]:
    node = call.args[position] if len(call.args) > position else None
    for keyword in call.keywords:
        if keyword.arg == "mode":
            node = keyword.value
    if node is None:
        return ""                                          # the default mode reads
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def names_in(node: ast.AST) -> List[str]:
    return [n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)] + [n.id for n in ast.walk(node) if isinstance(n, ast.Name)]


def is_write_call(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Attribute):
        if func.attr in ("write_text", "write_bytes"):
            return True
        if func.attr == "open":
            if isinstance(func.value, ast.Name) and func.value.id == "os":
                return len(call.args) > 1 and "O_CREAT" in names_in(call.args[1])
            mode = mode_text(call, 0)                      # Path.open(mode)
            return mode is None or any(c in mode for c in "wax+")
        return False
    if isinstance(func, ast.Name) and func.id == "open":
        mode = mode_text(call, 1)
        return mode is None or any(c in mode for c in "wax+")   # a mode that is not a literal cannot be shown to read
    return False


def is_atomic_call(call: ast.Call) -> bool:
    func = call.func
    return (isinstance(func, ast.Attribute) and func.attr == "write_atomic") or (isinstance(func, ast.Name) and func.id == "write_atomic")


def offending_calls(path) -> List[Tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node, function in functions_with_parents(tree):
        if not isinstance(node, ast.Call) or not is_write_call(node) or is_atomic_call(node):
            continue
        name = function.name if function is not None else "<module>"
        exclusive = function is not None and name.startswith("write_") and "O_EXCL" in names_in(function)
        if not exclusive:
            found.append((node.lineno, name))
    return found


def test_skill_scripts_write_only_through_the_exclusive_helper():
    assert len(SCRIPT_FILES) > 20, "the scan found no skill scripts"
    offences = []
    for path in SCRIPT_FILES:
        rel = path.relative_to(REPO).as_posix()
        for line, function in offending_calls(path):
            if (rel, function) not in ALLOWED:
                offences.append("%s:%d (in %s)" % (rel, line, function))
    assert not offences, "writes outside a write_* function that uses os.O_EXCL, or the kernel's write_atomic:\n" + "\n".join(offences)


def test_every_allowed_write_still_exists():
    seen = {(p.relative_to(REPO).as_posix(), function) for p in SCRIPT_FILES for _, function in offending_calls(p)}
    assert set(ALLOWED) <= seen, sorted(set(ALLOWED) - seen)
    assert all(reason.strip() for reason in ALLOWED.values())


def test_the_scan_recognises_each_write_form(tmp_path):
    source = (
        "import os\n"
        "def helper(p, d):\n"
        "    open(p, 'w')\n"                                   # 3
        "    open(p, mode='a')\n"                              # 4
        "    p.write_text(d)\n"                                # 5
        "    p.write_bytes(d)\n"                               # 6
        "    os.open(p, os.O_WRONLY | os.O_CREAT)\n"           # 7
        "    p.open('r+')\n"                                   # 8
        "    open(p)\n    open(p, 'rb')\n    os.open(p, os.O_RDONLY)\n"
        "def write_new(p, d):\n"
        "    os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL)\n"
        "def write_loose(p, d):\n"
        "    os.open(p, os.O_WRONLY | os.O_CREAT)\n"           # 15: a write_ name without O_EXCL
        "def other(p, d):\n"
        "    workspace.write_atomic(p, d)\n"
    )
    script = tmp_path / "s.py"
    script.write_text(source, encoding="utf-8")
    assert offending_calls(script) == [(3, "helper"), (4, "helper"), (5, "helper"), (6, "helper"), (7, "helper"), (8, "helper"),
                                       (15, "write_loose")]


# --------------------------------------------------------------------------- one text per copied helper (FND-063)

# A script that a container run copies in as a single file cannot import the kernel, so it holds its own no-link write. Each
# family is one text: a fix to one copy must land in all of them.
COPIED = (
    (("_no_link_on_the_way", "write_new"),
     ("qa-frontend/scripts/static_ui_scan.py", "qa-mobile/scripts/mobile_static.py", "qa-release/scripts/release_check.py",
      "qa-release/scripts/workflow_scan.py", "qa-security/scripts/unicode_scan.py")),
    (("_no_link_between", "report_path", "write_report", "write_new"),
     ("qa-database/scripts/migration_roundtrip.py", "qa-database/scripts/query_trace.py")),
)
# (script, function) -> why its exclusive create is neither one of the copies nor the kernel's write.
OWN_WRITE = {
    ("qa-api-testing/scripts/endpoint_inventory.py", "write_new"):
        "keeps a file or link that is already there; the kernel's write_atomic replaces it",
}


def definitions(path) -> Dict[str, str]:
    source = path.read_text(encoding="utf-8")
    return {node.name: ast.get_source_segment(source, node) for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)}


def test_no_link_write_copies_are_identical_or_use_the_kernel():
    """FND-063: a skill script that creates files itself is one of the listed copies, word for word the same as the others of
    its family; every other script writes through the vendored kernel's ``write_atomic``."""
    known = set(OWN_WRITE)
    for names, scripts in COPIED:
        texts = [definitions(REPO / "skills" / script) for script in scripts]
        for name in names:
            assert all(name in found for found in texts), name
            assert len({found[name] for found in texts}) == 1, "the copies of %s differ in %s" % (name, ", ".join(scripts))
            known |= {(script, name) for script in scripts}
    own = {(path.relative_to(REPO / "skills").as_posix(), function.name) for path in SCRIPT_FILES
           for node, function in functions_with_parents(ast.parse(path.read_text(encoding="utf-8")))
           if function is not None and isinstance(node, ast.Attribute) and node.attr == "O_EXCL"}
    assert own <= known, "exclusive creates that are neither a pinned copy nor the kernel's write: %s" % sorted(own - known)
    assert set(OWN_WRITE) <= own


# --------------------------------------------------------------------------- limits on what the scripts read (FND-072)

MIB = 1 << 20
DEEP_JSON = "[" * 200000 + "]" * 200000


def skill_script(cwd, script, *args, stdin=None):
    """``(exit code, the JSON answer, stderr)``; a reader that waits on a special file ends the test at its timeout."""
    done = subprocess.run([sys.executable, "-I", "-B", str(REPO / "skills" / script)] + [str(a) for a in args], cwd=str(cwd), input=stdin,
                          capture_output=True, text=True, timeout=60, env={"PATH": os.environ["PATH"], "HOME": str(cwd)})
    assert "Traceback" not in done.stderr, done.stderr[-800:]
    return done.returncode, json.loads(done.stdout), done.stderr


def sized(path, size, head=b"", fill=b" "):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(head + fill * (size - len(head)))
    return path


def refused(cwd, script, *args, says, stdin=None):
    code, body, _ = skill_script(cwd, script, *args, stdin=stdin)
    text = json.dumps(body)
    assert code == 2 and body["ok"] is False and says in text, (code, text[:400])


def squawk_limits(root):
    script, out = "qa-database/scripts/squawk_to_sarif.py", ("--out", ".qa/work/database/s.sarif")
    sized(root / "at.json", 8 * MIB, b"[]")
    assert skill_script(root, script, "--input", "at.json", *out)[0] == 0
    sized(root / "over.json", 8 * MIB + 1, b"[]")
    refused(root, script, "--input", "over.json", *out, says="8 MiB")
    (root / "deep.json").write_text(DEEP_JSON, encoding="utf-8")
    refused(root, script, "--input", "deep.json", *out, says="nested too deeply")
    os.mkfifo(str(root / "pipe.json"))
    refused(root, script, "--input", "pipe.json", *out, says="no file")


def schema_limits(root):
    folder = root / "db"
    folder.mkdir()
    (folder / "0001_a.sql").write_text("CREATE TABLE a (id INTEGER PRIMARY KEY);\n", encoding="utf-8")
    sized(folder / "0002_b.sql", 2 * MIB + 1, b"CREATE TABLE b (id INTEGER PRIMARY KEY);\n")
    sized(folder / "0003_c.sql", 2 * MIB, b"CREATE TABLE c (id INTEGER PRIMARY KEY);\n")
    os.mkfifo(str(folder / "0004_d.sql"))
    (folder / "0005_e.sql").write_bytes(b"-- caf\xe9\nCREATE TABLE e (id INTEGER PRIMARY KEY);\n")
    sized(root / "lib" / "big.py", 2 * MIB + 1, fill=b"#")
    os.mkfifo(str(root / "lib" / "pipe.py"))
    code, body, _ = skill_script(root, "qa-database/scripts/schema_model.py", "--migrations", "db", "--code", "lib")
    assert (code, body["files"], body["tables"]) == (0, 3, 3), body
    assert [(u["location"], u["text"], u["why"]) for u in body["unreadable"]] == [
        ("db/0002_b.sql:1", "", "not read: over 2 MiB"), ("db/0004_d.sql:1", "", "not read: not a regular file"),
        ("lib/big.py:1", "", "not read: over 2 MiB"), ("lib/pipe.py:1", "", "not read: not a regular file")]


def weak_words_limits(root):
    script = "qa-requirements/scripts/weak_words.py"
    sized(root / "at.md", 2 * MIB, b"It should be fast.\n", b"x")
    code, body, _ = skill_script(root, script, "at.md")
    assert code == 0 and body["counts"]["total"] == 2
    sized(root / "over.md", 2 * MIB + 1, b"It should be fast.\n", b"x")
    refused(root, script, "over.md", says="too_large")
    os.mkfifo(str(root / "pipe.md"))
    refused(root, script, "pipe.md", says="not a regular file")


def weakening_limits(root):
    script = "qa-regression-guard/scripts/test_weakening_scan.py"
    sized(root / "at.diff", 4 * MIB, fill=b"\n")
    assert skill_script(root, script, "--diff", "at.diff")[0] == 0
    sized(root / "over.diff", 4 * MIB + 1, fill=b"\n")
    refused(root, script, "--diff", "over.diff", says="diff_too_large")
    os.mkfifo(str(root / "pipe.diff"))
    refused(root, script, "--diff", "pipe.diff", says="not a regular file")


def write_map_limits(root):
    script = "qa-codebase-intelligence/scripts/write_map.py"
    sized(root / "over.json", 16 * MIB + 1, b"{}")
    refused(root, script, "validate", "over.json", says="16 MiB")
    refused(root, script, "write", "--draft", "-", stdin="{}" + " " * (16 * MIB), says="16 MiB")
    (root / "deep.json").write_text(DEEP_JSON, encoding="utf-8")
    refused(root, script, "validate", "deep.json", says="nested too deeply")
    os.mkfifo(str(root / "pipe.json"))
    refused(root, script, "write", "--draft", "pipe.json", says="not a regular file")
    sized(root / ".qa" / "map" / "codebase-map.json", 16 * MIB + 1, b"{}")
    code, body, _ = skill_script(root, script, "status")
    assert (code, body["fresh"], body["reason"]) == (0, False, "map_invalid"), body


def endpoint_limits(root):
    script, out = "qa-api-testing/scripts/endpoint_inventory.py", (".qa/work/api/inventory.json")
    (root / "deep.yaml").write_text("".join("%sk:\n" % (" " * n) for n in range(1500)) + "paths:\n  /a:\n    get:\n      responses: {}\n",
                                    encoding="utf-8")
    code, body, _ = skill_script(root, script, "scan", "--spec", "deep.yaml")
    listed = json.loads((root / out).read_text(encoding="utf-8"))["unreadable"]
    assert code == 0 and body["documented"] == 1 and any("nested deeper than 64 levels" in u.get("why", "") for u in listed), (body, listed[:3])
    (root / "level.yaml").write_text("".join("%sk:\n" % (" " * n) for n in range(60)), encoding="utf-8")
    assert skill_script(root, script, "scan", "--spec", "level.yaml")[1]["unreadable"] == 0
    (root / "deep.json").write_text('{"paths": ' + DEEP_JSON + "}", encoding="utf-8")
    code, body, _ = skill_script(root, script, "scan", "--spec", "deep.json")
    assert (code, body["ok"], body["unreadable"]) == (1, False, 1), body
    (root / "flow.yaml").write_text("paths: {}\nx-a: {\"a\": " + DEEP_JSON + "}\n", encoding="utf-8")
    code, body, _ = skill_script(root, script, "scan", "--spec", "flow.yaml")
    assert (code, body["unreadable"]) == (0, 1), body
    mark = ("mark", "--operation", "GET /a", "--status", "not_run", "--reason", "x")
    (root / out).write_text(DEEP_JSON, encoding="utf-8")
    refused(root, script, *mark, says="cannot be read")
    sized(root / out, 16 * MIB + 1, b"{}")
    refused(root, script, *mark, says="cannot be read")


@pytest.mark.parametrize("check", [squawk_limits, schema_limits, weak_words_limits, weakening_limits, write_map_limits, endpoint_limits],
                         ids=lambda check: check.__name__)
def test_readers_of_project_files_apply_size_type_and_depth_limits(tmp_path, check):
    """FND-072: each script that reads a file of the project ends at a size over its limit, a special file or nesting too deep
    in its own refusal, or names the file among what it did not read; never a traceback, a wait or a silent skip."""
    check(tmp_path)


# Two forms of source that Python's parser or its tree builder gives up on with something other than a SyntaxError.
DEEP_SOURCES = {"unary": "x = " + "-" * 20000 + "1\n", "chain": "x = a" + ".b" * 20000 + "\n"}


@pytest.mark.skipif(shutil.which("git") is None, reason="tool missing: git")
@pytest.mark.parametrize("form", sorted(DEEP_SOURCES))
def test_a_source_nested_too_deeply_to_parse_is_listed_and_the_scan_goes_on(tmp_path, form):
    """FND-072, the ``ast.parse`` callers: such a file is named as not parsed, and the other files are still read. The oldest
    supported interpreter parses the long chain, so for that form a script may also count the file; it never loses it."""
    def git(*args):
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
                       + list(args), check=True, capture_output=True, env=env)
    git("init", "-q")
    (tmp_path / "app.py").write_text("@app.get('/a')\ndef a():\n    return 'x', 200\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "one")
    (tmp_path / "test_deep.py").write_text(DEEP_SOURCES[form], encoding="utf-8")
    (tmp_path / "test_ok.py").write_text("import app\n\n\ndef test_a():\n    assert app.a()\n", encoding="utf-8")
    (tmp_path / "deep.py").write_text(DEEP_SOURCES[form], encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "two")
    def left_out(names):
        return names == ["deep.py", "test_deep.py"] or (form == "chain" and names == [])
    body = skill_script(tmp_path, "qa-mutation/scripts/test_smells.py")[1]
    named = [n["path"] for n in body["not_scanned"]]
    assert body["files_scanned"] + len(named) == 2 and (named == ["test_deep.py"] or (form == "chain" and named == []))
    body = skill_script(tmp_path, "qa-codebase-intelligence/scripts/import_graph.py")[1]
    named = [line.split(":", 1)[0] for line in body["limitations"] if ": not parsed (" in line]
    assert left_out(named) and sorted([m["path"] for m in body["modules"]] + named) == ["app.py", "deep.py", "test_deep.py", "test_ok.py"]
    body = skill_script(tmp_path, "qa-regression-guard/scripts/diff_impact.py", "--base", "HEAD~1")[1]
    assert left_out([n["path"] for n in body["not_scanned"]])
    (tmp_path / "openapi.json").write_text('{"paths": {}}', encoding="utf-8")
    body = skill_script(tmp_path, "qa-api-testing/scripts/endpoint_inventory.py", "scan", "--spec", "openapi.json")[1]
    assert body["routes_found"] == 1 and body["unreadable"] in ((1,) if form == "unary" else (0, 1))


def test_the_smell_scan_names_a_test_file_it_does_not_read(tmp_path):
    """FND-072: a test file over 1 MiB, or one that is not a regular file, is listed as not scanned."""
    sized(tmp_path / "test_big.py", MIB + 1, fill=b"#")
    sized(tmp_path / "test_edge.py", MIB, fill=b"#")
    os.mkfifo(str(tmp_path / "test_pipe.py"))
    body = skill_script(tmp_path, "qa-mutation/scripts/test_smells.py")[1]
    assert body["files_scanned"] == 1
    assert body["not_scanned"] == [{"path": "test_big.py", "why": "not read (over 1 MiB)"},
                                   {"path": "test_pipe.py", "why": "not read (not a regular file)"}]
