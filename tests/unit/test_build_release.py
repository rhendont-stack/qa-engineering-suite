"""Tests for tools/build_release.py: one archive per released skill, built from a commit, and their checksum list.

Every repository here is made by the test, so nothing depends on the history of the checkout the tests run from: ``repo`` is a
small one with fixed content, ``suite`` holds this tree's own skills as one commit."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from helpers import REPO
from qa import catalog

TOOL = REPO / "tools" / "build_release.py"
MARKETPLACE = ".claude-plugin/marketplace.json"
SKILLS = sorted(path.parent.name for path in (REPO / "skills").glob("*/SKILL.md")
                if catalog.parse_frontmatter(path.read_text(encoding="utf-8"))["metadata"]["maturity"] != "held-back")
VERSION = json.loads((REPO / MARKETPLACE).read_text(encoding="utf-8"))["plugins"][0]["version"]
# The archives of ``repo``. They hold no compressed data and nothing of the machine, so every Python must make these bytes.
PINNED = {"qa-one-1.2.3-rc.4.zip": "cd9a4b050c96b28a6b9a2a4064d47a6acc71681a50e67c98d5fda0c7ffc074d6",
          "qa-two-1.2.3-rc.4.zip": "bae16ff74e5b03bab100150463797915e825853f5af7e802e71941c337fa4c8d"}
# Runs a script as ``python3 <script> <arguments>`` does, and stops it with exit 97 if it opens any file of the repository in
# argv[1]. It sees this process only, not one that the script starts.
GUARDED = ("import os, runpy, sys\n"
           "forbidden = os.path.realpath(sys.argv[1]) + os.sep\n"
           "def hook(event, args):\n"
           "    if event == 'open' and isinstance(args[0], (str, bytes)):\n"
           "        if os.path.abspath(os.fsdecode(args[0])).startswith(forbidden):\n"
           "            os.write(2, b'opened a file of the repository')\n"
           "            os._exit(97)\n"
           "sys.addaudithook(hook)\n"
           "sys.argv = sys.argv[2:]\n"
           "runpy.run_path(sys.argv[0], run_name='__main__')\n")

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def git(root, *args, data=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    done = subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid"] + list(args),
                          env=env, input=data, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return done.stdout.decode("utf-8").strip()


def commit(root):
    git(root, "add", "--force", "--all")
    git(root, "commit", "-q", "-m", "c")
    return git(root, "rev-parse", "HEAD")


def write(root, relative, text, mode=0o644):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    path.chmod(mode)
    return path


def write_skill(root, name, maturity="experimental"):
    write(root, "skills/%s/SKILL.md" % name, "---\nname: %s\nmetadata:\n  maturity: \"%s\"\n---\n\n# %s\n" % (name, maturity, name))


def write_versions(root, *versions):
    write(root, MARKETPLACE, json.dumps({"plugins": [{"name": "e%d" % i, "version": v} for i, v in enumerate(versions)]}))


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    write_versions(root, "1.2.3-rc.4", "1.2.3-rc.4")
    write(root, "LICENSE", "The licence.\n")
    write(root, "README.md", "Not in any archive.\n")
    write_skill(root, "qa-one")
    write(root, "skills/qa-one/scripts/qa.py", "print('one')\r\n")
    write(root, "skills/qa-one/scripts/run.sh", "#!/bin/sh\n", mode=0o755)
    write(root, "skills/qa-one/evals/cases.json", "{}\n")
    write_skill(root, "qa-two", maturity="stable")
    commit(root)
    return root


def run_tool(root, out, rev="HEAD", **env):
    done = subprocess.run([sys.executable, "-I", str(TOOL), "--root", str(root), "--commit", rev, "--out", str(out)],
                          env=dict(os.environ, **env), stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    assert done.stdout.count("\n") == 1, (done.returncode, done.stdout, done.stderr)
    return done.returncode, json.loads(done.stdout)


def build(root, out, rev="HEAD", **env):
    code, summary = run_tool(root, out, rev, **env)
    assert code == 0 and summary["ok"] is True, summary
    return summary


def refused(root, out, rev="HEAD"):
    """The error of a refusal that wrote nothing."""
    before = sorted(os.listdir(str(out))) if out.is_dir() else None
    code, summary = run_tool(root, out, rev)
    assert code == 3 and summary["ok"] is False, summary
    assert (sorted(os.listdir(str(out))) if out.is_dir() else None) == before
    return summary["error"]


def hashes(out):
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in Path(str(out)).glob("*.zip")}


def members(out, name):
    with zipfile.ZipFile(str(out / name)) as archive:
        return {info.filename: archive.read(info) for info in archive.infolist()}


@pytest.fixture(scope="module")
def suite(tmp_path_factory):
    """The archives of this tree's own skills: ``(the directory, the tool's summary)``."""
    root = tmp_path_factory.mktemp("suite") / "repo"
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "results")
    shutil.copytree(str(REPO / "skills"), str(root / "skills"), ignore=ignore)
    (root / ".claude-plugin").mkdir()
    for name in ("LICENSE", MARKETPLACE):
        shutil.copyfile(str(REPO / name), str(root / name))
    git(root, "init", "-q")
    commit(root)
    out = root.parent / "out"
    return out, build(root, out)


# --------------------------------------------------------------------------- the archives

def test_archives_are_byte_identical_on_every_build(repo, tmp_path):
    first = build(repo, tmp_path / "a")
    second = build(repo, tmp_path / "b", rev=first["commit"], TZ="Asia/Tokyo", LC_ALL="C", SOURCE_DATE_EPOCH="1700000000")
    assert sorted(first) == ["commit", "files", "held_back", "ok", "version"]
    assert first == second and first["commit"] == git(repo, "rev-parse", "HEAD")
    assert (tmp_path / "a" / "SHA256SUMS").read_bytes() == (tmp_path / "b" / "SHA256SUMS").read_bytes()
    assert hashes(tmp_path / "a") == hashes(tmp_path / "b") == PINNED


def test_archive_holds_the_skill_its_kernel_and_the_licence_only(suite):
    out, _ = suite
    assert sorted(hashes(out)) == ["%s-%s.zip" % (name, VERSION) for name in SKILLS]
    for skill in SKILLS:
        source = REPO / "skills" / skill
        want = {"%s/LICENSE" % skill: (REPO / "LICENSE").read_bytes()}
        for path in source.rglob("*"):
            parts = path.relative_to(source).parts
            if path.is_file() and parts[0] != "evals" and "__pycache__" not in parts and path.name != ".DS_Store":
                want["/".join((skill,) + parts)] = path.read_bytes()
        assert "%s/scripts/_kernel/MANIFEST.sha256" % skill in want
        with zipfile.ZipFile(str(out / ("%s-%s.zip" % (skill, VERSION)))) as archive:
            infos = archive.infolist()
            assert [info.filename for info in infos] == sorted(want)
            assert {info.filename: archive.read(info) for info in infos} == want
        for info in infos:
            assert stat.S_ISREG(info.external_attr >> 16) and info.compress_type == zipfile.ZIP_STORED
            assert not info.filename.endswith((".pyc", ".pyo")) and ".." not in info.filename.split("/")


@pytest.mark.parametrize("skill", SKILLS)
def test_a_skill_from_its_archive_runs_alone(suite, tmp_path, skill):
    out, _ = suite
    project = tmp_path / "project"
    project.mkdir()
    archive = out / ("%s-%s.zip" % (skill, VERSION))
    subprocess.run([sys.executable, "-I", "-m", "zipfile", "-e", str(archive), str(project / "skills")], check=True)
    assert os.listdir(str(project / "skills")) == [skill]
    launcher = project / "skills" / skill / "scripts" / "qa.py"
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(tmp_path)}
    for command in ([sys.executable], [sys.executable, "-c", GUARDED, str(REPO)]):
        for verb in ("init", "doctor"):
            done = subprocess.run(command + [str(launcher), verb], cwd=str(project), env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, universal_newlines=True)
            assert done.returncode == 0, (verb, done.stdout, done.stderr)
        report = json.loads(done.stdout)
        assert report["kernel"]["status"] == "ok" and report["kernel"]["source_checkout"] is False, report["kernel"]


def test_the_guard_of_the_test_above_fires(tmp_path):
    for opened, code in ((REPO / "LICENSE", 97), (write(tmp_path, "own.txt", "x"), 0)):
        script = write(tmp_path, "opens.py", "open(%r).close()\n" % str(opened))
        done = subprocess.run([sys.executable, "-c", GUARDED, str(REPO), str(script)], cwd=str(tmp_path), stderr=subprocess.PIPE)
        assert done.returncode == code, done.stderr


def test_checksums_match(suite):
    out, summary = suite
    lines = (out / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    listed = [re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9._-]+)", line).groups() for line in lines]
    assert {name: digest for digest, name in listed} == hashes(out) and len(listed) == len(SKILLS)
    assert [name for _, name in listed] == sorted(name for _, name in listed)
    assert [(item["sha256"], item["name"]) for item in summary["files"]] == listed
    for checker in (["sha256sum", "-c"], ["shasum", "-a", "256", "-c"]):
        if shutil.which(checker[0]):
            subprocess.run(checker + ["SHA256SUMS"], cwd=str(out), check=True, stdout=subprocess.DEVNULL)


@pytest.mark.skipif(shutil.which("unzip") is None, reason="unzip is not installed")
def test_unzip_opens_an_archive(repo, tmp_path):
    build(repo, tmp_path / "out")
    subprocess.run(["unzip", "-q", str(tmp_path / "out" / "qa-one-1.2.3-rc.4.zip"), "-d", str(tmp_path / "x")], check=True)
    assert os.access(str(tmp_path / "x" / "qa-one" / "scripts" / "run.sh"), os.X_OK)


def test_only_a_mode_git_records_is_executable(repo, tmp_path):
    build(repo, tmp_path / "out")
    with zipfile.ZipFile(str(tmp_path / "out" / "qa-one-1.2.3-rc.4.zip")) as archive:
        modes = {info.filename: stat.S_IMODE(info.external_attr >> 16) for info in archive.infolist()}
    assert modes == {"qa-one/LICENSE": 0o644, "qa-one/SKILL.md": 0o644, "qa-one/scripts/qa.py": 0o644, "qa-one/scripts/run.sh": 0o755}


# --------------------------------------------------------------------------- what is read

def test_the_commit_is_read_and_never_the_working_tree(repo, tmp_path):
    rev = git(repo, "rev-parse", "HEAD")
    build(repo, tmp_path / "a")
    write(repo, "skills/qa-one/SKILL.md", "changed\n")
    write(repo, "skills/qa-one/new.md", "new\n")
    (repo / "LICENSE").unlink()
    write_versions(repo, "9.9.9")
    build(repo, tmp_path / "b")
    write(repo, "LICENSE", "Another.\n")
    assert commit(repo) != rev
    build(repo, tmp_path / "c", rev=rev)
    assert hashes(tmp_path / "a") == hashes(tmp_path / "b") == hashes(tmp_path / "c")


def test_the_callers_git_environment_and_replaced_objects_change_nothing(repo, tmp_path):
    build(repo, tmp_path / "a")
    old = git(repo, "rev-parse", "HEAD:skills/qa-one/SKILL.md")
    git(repo, "replace", old, git(repo, "hash-object", "-w", "--stdin", data=b"another skill\n"))
    write(repo, ".git/info/attributes", "* export-ignore\n")
    build(repo, tmp_path / "b", GIT_DIR=str(tmp_path / "nowhere"), GIT_WORK_TREE="/")
    assert hashes(tmp_path / "a") == hashes(tmp_path / "b")


def test_an_object_the_repository_lacks_is_never_fetched(repo, tmp_path):
    """A partial clone: its configuration names a program that would fetch the missing object."""
    blob = git(repo, "rev-parse", "HEAD:LICENSE")
    fetched = tmp_path / "fetched"
    program = write(tmp_path, "fetch.sh", "#!/bin/sh\ntouch '%s'\nexit 1\n" % fetched, mode=0o755)
    for key, value in (("core.repositoryFormatVersion", "1"), ("extensions.partialClone", "origin"), ("remote.origin.promisor", "true"),
                       ("remote.origin.url", str(tmp_path / "origin")), ("remote.origin.uploadpack", str(program))):
        git(repo, "config", key, value)
    (repo / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    assert refused(repo, tmp_path / "out") == "git_failed"
    assert not fetched.exists()


def test_a_held_back_skill_gets_no_archive(repo, tmp_path):
    write_skill(repo, "qa-two", maturity="held-back")
    commit(repo)
    summary = build(repo, tmp_path / "out")
    assert summary["held_back"] == ["qa-two"] and [item["skill"] for item in summary["files"]] == ["qa-one"]
    assert sorted(os.listdir(str(tmp_path / "out"))) == ["SHA256SUMS", "qa-one-1.2.3-rc.4.zip"]


def test_a_skills_own_licence_is_kept(repo, tmp_path):
    write(repo, "skills/qa-one/LICENSE", "Its own.\n")
    commit(repo)
    build(repo, tmp_path / "out")
    assert members(tmp_path / "out", "qa-one-1.2.3-rc.4.zip")["qa-one/LICENSE"] == b"Its own.\n"
    assert members(tmp_path / "out", "qa-two-1.2.3-rc.4.zip")["qa-two/LICENSE"] == b"The licence.\n"


# --------------------------------------------------------------------------- what is refused

@pytest.mark.parametrize("rev", ["no-such-branch", "0" * 40, "HEAD:LICENSE", "HEAD^{tree}", "^HEAD", ""])
def test_an_unknown_commit_is_refused(repo, tmp_path, rev):
    assert refused(repo, tmp_path / "out", rev) == "unknown_commit"


@pytest.mark.parametrize("how", ["missing", "plain", "bad_configuration", pytest.param("another_user", marks=pytest.mark.skipif(
    os.getuid() != 0, reason="only root can give a repository to another user"))])
def test_a_repository_git_does_not_read_is_no_unknown_commit(repo, tmp_path, how):
    root = repo if how in ("bad_configuration", "another_user") else tmp_path / how
    if how == "plain":
        root.mkdir()
    elif how == "bad_configuration":
        write(repo, ".git/config", "[\n")
    elif how == "another_user":
        for path in [repo] + list(repo.rglob("*")):
            os.chown(str(path), 4242, 4242)
    assert refused(root, tmp_path / "out") == "unreadable_repository"


@pytest.mark.parametrize("args", [[], ["--commit", "HEAD"], ["--commit", "HEAD", "--out", "x", "more"], ["--commit", "--all", "--out", "x"]])
def test_bad_usage_is_one_json_object(args):
    done = subprocess.run([sys.executable, "-I", str(TOOL)] + args, stdout=subprocess.PIPE, universal_newlines=True)
    assert done.returncode == 2 and json.loads(done.stdout)["ok"] is False and json.loads(done.stdout)["error"] == "usage"


@pytest.mark.parametrize("how", ["link", "file", "submodule"])
def test_a_skills_entry_that_is_no_folder_is_refused(repo, tmp_path, how):
    shutil.rmtree(str(repo / "skills"))
    if how == "link":
        (repo / "skills").symlink_to("LICENSE")
    elif how == "file":
        write(repo, "skills", "x\n")
    old = commit(repo)
    if how == "submodule":
        git(repo, "update-index", "--add", "--cacheinfo", "160000,%s,skills" % old)
        git(repo, "commit", "-q", "-m", "c")
    assert refused(repo, tmp_path / "out") == "not_a_folder"


@pytest.mark.parametrize("name", ["scripts/link.py", "evals"])
def test_a_link_in_a_skill_is_refused(repo, tmp_path, name):
    shutil.rmtree(str(repo / "skills" / "qa-one" / "evals"))
    (repo / "skills" / "qa-one" / name).symlink_to("SKILL.md")
    commit(repo)
    assert refused(repo, tmp_path / "out") == "not_a_regular_file"


def test_a_submodule_in_a_skill_is_refused(repo, tmp_path):
    git(repo, "update-index", "--add", "--cacheinfo", "160000,%s,skills/qa-one/vendor" % git(repo, "rev-parse", "HEAD"))
    git(repo, "commit", "-q", "-m", "c")
    assert refused(repo, tmp_path / "out") == "not_a_regular_file"


@pytest.mark.parametrize("name", ["..", "a\\b", "C:x", "caf\u00e9", ".git", "a\nb"])
def test_a_path_that_is_not_plain_is_refused(repo, tmp_path, name):
    """The trees are written with ``mktree``, because ``git add`` takes some of these names from nobody."""
    blob = git(repo, "rev-parse", "HEAD:LICENSE")

    def tree(*entries):
        return git(repo, "mktree", "-z", data=b"".join(line.encode("utf-8") + b"\0" for line in entries))

    def kept(where):
        return [line for line in git(repo, "ls-tree", "-z", where).split("\0") if line]

    inner = tree("100644 blob %s\t%s" % (blob, name))
    skill = tree(*(kept("HEAD:skills/qa-one") + ["040000 tree %s\tzz" % inner]))
    skills = tree(*([line for line in kept("HEAD:skills") if not line.endswith("\tqa-one")] + ["040000 tree %s\tqa-one" % skill]))
    top = tree(*([line for line in kept("HEAD") if not line.endswith("\tskills")] + ["040000 tree %s\tskills" % skills]))
    assert refused(repo, tmp_path / "out", git(repo, "commit-tree", top, "-m", "c")) == "unsafe_path"


@pytest.mark.parametrize("names", [["qa-one/skill.md"], ["qa-one/Notes", "qa-one/notes/a.md"], ["qa-one/Docs/a.md", "qa-one/docs/b.md"],
                                   ["qa-one/LICENSE/a.md"], ["qa-one/license"], ["QA-one/SKILL.md"]])
def test_names_one_file_system_would_merge_are_refused(repo, tmp_path, names):
    """In one archive, with the licence it is given, and between two archives. Only the index holds them: a checkout may not."""
    for name in names:
        git(repo, "update-index", "--add", "--cacheinfo", "100644,%s,skills/%s" % (git(repo, "rev-parse", "HEAD:skills/qa-one/SKILL.md"), name))
    git(repo, "commit", "-q", "-m", "c")
    assert refused(repo, tmp_path / "out") == "unsafe_path"


@pytest.mark.parametrize("name", ["scripts/__pycache__/qa.py", "scripts/qa.pyc"])
def test_compiled_code_in_a_skill_is_refused(repo, tmp_path, name):
    write(repo, "skills/qa-one/" + name, "x")
    commit(repo)
    assert refused(repo, tmp_path / "out") == "compiled_file"


@pytest.mark.parametrize("versions", [("1.2.3", "1.2.4"), (), ("../1.2.3",), (None,), ("1.2.3", None), ("\u0661.2.3",), (["1.2.3"],)])
def test_a_marketplace_without_one_version_is_refused(repo, tmp_path, versions):
    write_versions(repo, *versions)
    commit(repo)
    assert refused(repo, tmp_path / "out") == "bad_version"


@pytest.mark.parametrize("relative, text, error", [
    (MARKETPLACE, "[", "bad_version"), (MARKETPLACE, "[" * 200000, "bad_version"), (MARKETPLACE, None, "bad_version"),
    ("LICENSE", None, "no_licence"), ("skills/qa-two/SKILL.md", None, "bad_skill"), ("skills/qa-two/SKILL.md", "no frontmatter\n", "bad_skill"),
    ("skills/qa-two/SKILL.md", "---\nname: qa-two\nmetadata:\n  maturity: \"later\"\n---\n", "bad_skill")],
    ids=["cut", "deep", "no_marketplace", "no_licence", "no_skill_md", "no_frontmatter", "unknown_label"])
def test_a_commit_that_cannot_be_released_is_refused(repo, tmp_path, relative, text, error):
    write(repo, "skills/qa-two/notes.md", "keeps the folder\n")
    (repo / relative).unlink()
    if text is not None:
        write(repo, relative, text)
    commit(repo)
    assert refused(repo, tmp_path / "out") == error


def test_a_commit_that_releases_no_skill_is_refused(repo, tmp_path):
    for name in ("qa-one", "qa-two"):
        write_skill(repo, name, maturity="held-back")
    commit(repo)
    assert refused(repo, tmp_path / "out") == "no_skills"


@pytest.mark.parametrize("name", ["qa-two-1.2.3-rc.4.zip", "SHA256SUMS", "SHA256SUMS.partial"])
def test_a_file_that_would_be_overwritten_is_refused(repo, tmp_path, name):
    out = tmp_path / "out"
    out.mkdir()
    (out / name).symlink_to("nowhere")    # even a dangling link counts as being there
    assert refused(repo, out) == "output_exists"


def test_an_unrelated_file_in_the_output_directory_stays(repo, tmp_path):
    write(tmp_path / "out", "notes.txt", "mine\n")
    build(repo, tmp_path / "out")
    assert (tmp_path / "out" / "notes.txt").read_text() == "mine\n" and not (tmp_path / "out" / "SHA256SUMS.partial").exists()


def test_an_output_path_that_is_a_file_is_refused(repo, tmp_path):
    out = write(tmp_path, "out", "a file\n")
    assert refused(repo, out) == "write_failed" and out.read_text() == "a file\n"


@pytest.mark.parametrize("fails_at", [2, 3])
def test_a_failed_build_leaves_no_checksum_list(repo, tmp_path, monkeypatch, capsys, fails_at):
    """The second archive, then the list itself, is cut short by a full disk."""
    monkeypatch.syspath_prepend(str(REPO / "tools"))
    import build_release
    real, calls = build_release.write_new, []

    def write_new(path, data):
        calls.append(path)
        if len(calls) == fails_at:
            real(path, data[:10])
            raise OSError(28, "No space left on device")
        real(path, data)

    monkeypatch.setattr(build_release, "write_new", write_new)
    out = tmp_path / "out"
    assert build_release.main(["--root", str(repo), "--commit", "HEAD", "--out", str(out)]) == 3
    summary = json.loads(capsys.readouterr().out)
    assert summary["ok"] is False and summary["error"] == "write_failed"
    assert not (out / "SHA256SUMS").exists() and (out / "qa-one-1.2.3-rc.4.zip").exists()
    assert refused(repo, out) == "output_exists"
