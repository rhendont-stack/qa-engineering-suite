"""The commands of the public pages run as written, their ``/plugin`` lines name what the marketplace holds, and their links resolve.

A page's ``bash`` blocks run in order, as in one terminal: each block starts in the directory the one before it left, with a new,
empty home directory. A block that needs the network, a host or a user's data carries ``<!-- not run here: <reason> -->`` right
above it. Where a later block needs what such a block would have fetched, ``STAND_INS`` puts it there from this tree, at the
address the block names: a clone, or the release's files as ``tools/build_release.py`` makes them."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys

import pytest

import doc_pages
from helpers import REPO

GUARD_README = "plugins/qa-command-guard/README.md"
PAGES = ("README.md", "docs/install.md", "CONTRIBUTING.md", GUARD_README)
LINKED_PAGES = PAGES + ("docs/verification.md", "docs/known-limits.md", "SECURITY.md", "CHANGELOG.md")
MARKETPLACE = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
ENTRIES = {entry["name"] for entry in MARKETPLACE["plugins"]}
REPOSITORY = MARKETPLACE["plugins"][0]["repository"]
SOURCE = REPOSITORY.replace("https://github.com/", "")
TAG = "v" + MARKETPLACE["plugins"][0]["version"]
# The only programs that excuse a block from running, so that the comment cannot hide a block that could run.
CANNOT_RUN = re.compile(r"^\s*(claude |curl |git clone |git -C \S+ (pull|fetch|checkout) |\S+ -m pip install |\S+ -m pytest )", re.M)
LEFT_OUT = (".git", ".superpowers", ".venv*", ".tools", ".qa", ".private-terms", "__pycache__", ".pytest_cache")
needs_git = pytest.mark.skipif(shutil.which("git") is None or shutil.which("bash") is None, reason="git or bash is not installed")


def page(name):
    return (REPO / name).read_text(encoding="utf-8")


def sh(args, cwd, home, **more):
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run([str(a) for a in args], cwd=str(cwd), env=dict(env, **more), stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def commit(root, home):
    for args in (["init", "-q"], ["add", "--force", "--all"], ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "c"]):
        done = sh(["git"] + args, root, home)
        assert done.returncode == 0, done.stdout


@pytest.fixture(scope="module")
def suite(tmp_path_factory):
    """This tree as one commit, and the files of a release built from it."""
    base = tmp_path_factory.mktemp("suite")
    home, clone, release = base / "home", base / "clone", base / "release"
    home.mkdir()
    shutil.copytree(str(REPO), str(clone), symlinks=True, ignore=shutil.ignore_patterns(*LEFT_OUT))
    commit(clone, home)
    release.mkdir()
    built = sh([sys.executable, "-I", REPO / "tools" / "build_release.py", "--root", clone, "--commit", "HEAD", "--out", release], base, home)
    assert built.returncode == 0, built.stdout
    return {"clone": clone, "release": release}


def clone_stand_in(words, cwd, suite):
    options = dict(zip(words[2:-2:2], words[3:-2:2]))
    assert words[-2] == REPOSITORY and options in ({}, {"--branch": TAG}), words
    shutil.copytree(str(suite["clone"]), str(cwd / words[-1]), symlinks=True)


def curl_stand_in(words, cwd, suite):
    prefix = "%s/releases/download/%s/" % (REPOSITORY, TAG)
    urls = [word for word in words[1:] if not word.startswith("-")]
    assert urls and all(url.startswith(prefix) for url in urls), words
    for url in urls:
        shutil.copy(str(suite["release"] / url[len(prefix):]), str(cwd))      # a name the release does not hold fails here


STAND_INS = {("git", "clone"): clone_stand_in, ("curl", "-fLO"): curl_stand_in}


def start(name, base, suite):
    """(the directory a page's commands start in, the home directory)"""
    home, project = base / "home", base / "project"
    home.mkdir()
    if name == "CONTRIBUTING.md":
        shutil.copytree(str(suite["clone"]), str(project), symlinks=True)
        return project, home
    project.mkdir()
    (project / "test_app.py").write_text("def test_one():\n    assert 1 + 1 == 2\n")
    commit(project, home)
    return project, home


@needs_git
@pytest.mark.parametrize("name", PAGES)
def test_every_documented_command_runs(name, suite, tmp_path, record_property):
    cwd, home = start(name, tmp_path, suite)
    here, ran, not_run = tmp_path / "cwd", 0, []
    for block in doc_pages.blocks(page(name)):
        if block.language != "bash":
            continue
        at = "%s:%d" % (name, block.line)
        reason = block.not_run
        if reason is None and "sha256sum" in block.code and sys.platform == "darwin":
            reason = "the page gives this block for Linux"           # macOS has a sha256sum of its own, with other options
        if reason is not None:
            not_run.append("%s: %s" % (at, reason))
            for line in block.code.splitlines():
                words = shlex.split(line)
                if tuple(words[:2]) in STAND_INS:
                    STAND_INS[tuple(words[:2])](words, cwd, suite)
            continue
        done = sh(["bash", "-e", "-c", block.code + 'pwd > "$QA_DOC_CWD"\n'], cwd, home, QA_DOC_CWD=str(here))
        assert done.returncode == 0, "%s exits %d:\n%s\n%s" % (at, done.returncode, block.code, done.stdout.decode("utf-8", "replace"))
        cwd, ran = type(cwd)(here.read_text(encoding="utf-8").strip()), ran + 1
    record_property("not_run", not_run)
    print("%s: %d block(s) ran, %d not run here" % (name, ran, len(not_run)))
    print("\n".join(not_run))
    if name == "docs/install.md":                                    # the page installs by copy and from an archive, then removes both
        assert ran >= 8 and list((home / ".claude" / "skills").iterdir()) == []


def test_only_a_block_that_cannot_run_here_says_so():
    for name in PAGES:
        for block in doc_pages.blocks(page(name)):
            at = "%s:%d" % (name, block.line)
            assert block.language in ("bash", "text"), at + ": a command goes in a bash block, a line typed in the host in a text block"
            if block.language == "text":
                assert [line for line in block.code.splitlines() if line and not line.startswith("/")] == [], at
            if block.not_run is not None:
                assert block.language == "bash" and CANNOT_RUN.search(block.code), at
            elif block.language == "bash":
                assert not CANNOT_RUN.search(block.code), at + " needs the network, a host or this test suite: say so above it"


# ------------------------------------------------------------------------------------------- plugin commands

def plugin_problem(line):
    """What is wrong with a ``/plugin ...`` or ``claude plugin ...`` line, or None. ``update`` and ``details`` of a plugin exist only in the shell."""
    words = shlex.split(line)
    shell = words[0] == "claude"
    rest = words[2:] if shell else words[1:]
    qualified = {"%s@%s" % (entry, MARKETPLACE["name"]) for entry in ENTRIES}
    if rest in ([], ["list"], ["marketplace", "list"]) or (shell and rest == ["eval"]):      # the last names a feature of the CLI
        return None
    if rest[0] == "marketplace" and len(rest) == 3:
        known = {"add": {SOURCE, "%s#%s" % (SOURCE, TAG)}, "update": {MARKETPLACE["name"]}, "remove": {MARKETPLACE["name"]}}
        return None if rest[2] in known.get(rest[1], ()) else "not this marketplace"
    if rest[0] == "install" and rest[2:3] == ["--marketplace"] and len(rest) == 4:
        return None if rest[1] in ENTRIES and rest[3] in (SOURCE, "%s#%s" % (SOURCE, TAG)) else "no such entry or marketplace"
    verbs = ("install", "uninstall", "enable", "disable") + (("update", "details") if shell else ())
    if rest[0] in verbs and len(rest) == 2:
        return None if rest[1] in qualified else "no such entry"
    return "not a plugin command these pages use"


def plugin_lines(text):
    spans = re.findall(r"`((?:/plugin|claude plugin)\b[^`]*)`", doc_pages.prose(text))
    lines = [line for block in doc_pages.blocks(text) for line in block.code.splitlines()]
    return spans + [line for line in lines if re.match(r"(/plugin|claude plugin)\b", line)]


def test_documented_plugin_commands_name_real_entries():
    lines = {name: plugin_lines(page(name)) for name in PAGES}
    assert [(name, line, plugin_problem(line)) for name in PAGES for line in lines[name] if plugin_problem(line)] == []
    named = " ".join(line for name in PAGES for line in lines[name])
    assert [entry for entry in ENTRIES if "install %s@" % entry not in named] == []
    assert lines["README.md"] and lines[GUARD_README] and len(lines["docs/install.md"]) >= 10


@pytest.mark.parametrize("line", [
    "/plugin install qa-suite@qa-engineering-suite", "/plugin install qa-core@somewhere", "/plugin install qa-core",
    "/plugin update qa-core@qa-engineering-suite", "/plugin marketplace add someone/qa-engineering-suite",
    "/plugin marketplace add %s#v9.9.9" % SOURCE, "claude plugin marketplace remove qa-core", "claude plugin upgrade qa-core@qa-engineering-suite",
    "/plugin install qa-core --marketplace someone/else"])
def test_the_plugin_check_finds_a_wrong_line(line):
    assert plugin_problem(line) is not None


# ------------------------------------------------------------------------------------------- links

def test_links_of_the_public_pages_resolve():
    broken, read = [], 0
    for name in LINKED_PAGES:
        for _, target in doc_pages.LINK.findall(doc_pages.prose(page(name))):
            if re.match(r"[a-z]+:", target):
                continue
            read += 1
            path, _, anchor = target.partition("#")
            file = (REPO / name).parent / path if path else REPO / name
            if not file.exists() or (anchor and anchor not in doc_pages.sections(file.read_text(encoding="utf-8"))):
                broken.append("%s: %s" % (name, target))
    assert broken == [] and read > 50
