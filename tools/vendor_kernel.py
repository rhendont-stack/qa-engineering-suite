"""Vendors the shared kernel into every skill and the guard plugin, or checks that the vendored copies are current.

Usage: python3 -I tools/vendor_kernel.py [--check] [--root <repository>]

For each ``skills/<skill>/`` it writes ``scripts/_kernel/`` (``qa/``, ``schemas/``, ``policies/``, ``templates/`` from
``shared/``, plus ``MANIFEST.sha256``) and ``scripts/qa.py`` (the launcher). ``__pycache__`` and ``*.pyc`` are never
copied, and neither is anything in ``shared/`` that is not a regular file. Every ``plugins/<name>/`` that holds a
``scripts/`` directory gets the same ``scripts/_kernel/`` and no launcher, but ``scripts/launcher.sha256``: the launcher's
sha256 (``<hex>  qa.py``), then that of every helper script the skills ship beside it, by which the guard hook knows the
shipped launcher and what may sit beside it (it passes through no other).
``--check`` writes nothing: it prints one line per difference and exits 1 if there is any. With no skill and no such
plugin, both modes report that they checked nothing and exit 0.

It also writes ``shared/policies/static-scripts.json`` (before the copies, so they carry it) from ``STATIC_SCRIPTS``: for
each listed script of a skill present under ``skills/``, the sha256 of every file it runs and the options its parser
names for a path it reads or a file it writes. ``qa script run`` runs only those bytes. A listed file missing from a
present skill refuses the write; ``--check`` reports a policy that differs from the shipped files as
``static_scripts_drift``.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

KERNEL_DIRECTORIES = (("qa", ("shared", "kernel", "qa")), ("schemas", ("shared", "schemas")),
                      ("policies", ("shared", "policies")), ("templates", ("shared", "templates")))
LAUNCHER = ("shared", "launcher", "qa.py")
MANIFEST = "MANIFEST.sha256"  # the name integrity.kernel_integrity reads
LAUNCHER_HASH = "launcher.sha256"  # in a plugin's scripts/: the shipped launcher's hash, which the guard hook reads
STATIC_SCRIPTS_POLICY = ("shared", "policies", "static-scripts.json")
# (skill, script, every file it runs, options naming a path it reads, options naming a file it writes, the category its
# runs are recorded in, the one its container leg declares); a script that loads a sibling lists that sibling too. The
# options are spelled as each script's own parser defines them.
STATIC_SCRIPTS = (
    ("qa-frontend", "static_ui_scan.py", ("static_ui_scan.py",), ("--root",), ("--out",), "accessibility"),
    ("qa-frontend", "wcag_table.py", ("wcag_table.py", "static_ui_scan.py"), ("--axe-report",), ("--out",), "accessibility"),
    ("qa-release", "workflow_scan.py", ("workflow_scan.py", "_workflow_rules.py", "_workflow_yaml.py"), ("--root",), ("--out",),
     "pipeline"),
    ("qa-release", "release_check.py", ("release_check.py",), ("--root",), ("--out",), "pipeline"),
    ("qa-mobile", "mobile_static.py", ("mobile_static.py",), ("--root",), ("--out",), "security"),
    ("qa-security", "unicode_scan.py", ("unicode_scan.py",), (), ("--out",), "security"),
)


def _regular(path: str) -> bool:
    return stat.S_ISREG(os.lstat(path).st_mode)


def source_tree(root: Path) -> Dict[str, bytes]:
    """``{path relative to scripts/: content}`` that every skill must hold, including the manifest and the launcher."""
    tree: Dict[str, bytes] = {}
    for target, parts in KERNEL_DIRECTORIES:
        base = root.joinpath(*parts)
        for here, directories, names in os.walk(str(base), followlinks=False):
            directories[:] = sorted(d for d in directories if d != "__pycache__")
            for name in sorted(names):
                path = os.path.join(here, name)
                if name.endswith(".pyc") or name == ".DS_Store" or not _regular(path):
                    continue
                relative = os.path.relpath(path, str(base)).replace(os.sep, "/")
                with open(path, "rb") as handle:
                    tree["_kernel/%s/%s" % (target, relative)] = handle.read()
    inner = {name[len("_kernel/"):]: data for name, data in tree.items()}
    lines = ["%s  %s\n" % (hashlib.sha256(inner[name]).hexdigest(), name) for name in sorted(inner)]
    tree["_kernel/" + MANIFEST] = "".join(lines).encode("utf-8")
    with open(str(root.joinpath(*LAUNCHER)), "rb") as handle:
        tree["qa.py"] = handle.read()
    return tree


def static_scripts_policy(root: Path) -> Tuple[bytes, List[str]]:
    """``static-scripts.json`` as the shipped scripts make it, and why it cannot be made (a listed file missing).

    A skill absent from ``skills/`` contributes no entry, so a repository holding only some skills still has a policy.
    """
    entries, problems = [], []
    for skill, name, files, path_options, out_options, category in STATIC_SCRIPTS:
        scripts = root / "skills" / skill / "scripts"
        if not (root / "skills" / skill).is_dir():
            continue
        digests = {}
        for file in files:
            path = scripts / file
            if not (os.path.lexists(str(path)) and _regular(str(path))):
                problems.append("missing: skills/%s/scripts/%s" % (skill, file))
                continue
            digests[file] = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        entries.append({"skill": skill, "name": name, "files": digests, "path_options": list(path_options),
                        "out_options": list(out_options), "category": category})
    text = json.dumps({"version": 1, "scripts": entries}, indent=2, ensure_ascii=False) + "\n"
    return text.encode("utf-8"), problems


def launcher_hashes(launcher: bytes, skills: List[Path]) -> bytes:
    """``launcher.sha256``: the launcher's line first (``<hex>  qa.py``), then one ``<hex>  <name>`` line per distinct helper
    script a skill ships beside it (every regular ``*.py`` file directly in ``scripts/`` but the launcher), sorted. The guard hook
    passes a launcher call through only when its directory holds nothing importable outside this set."""
    helpers = set()
    for skill in skills:
        scripts = skill / "scripts"
        for name in sorted(os.listdir(str(scripts))) if scripts.is_dir() else ():
            path = scripts / name
            if name != "qa.py" and name.endswith(".py") and _regular(str(path)):
                helpers.add("%s  %s\n" % (hashlib.sha256(path.read_bytes()).hexdigest(), name))
    head = "%s  qa.py\n" % hashlib.sha256(launcher).hexdigest()
    return (head + "".join(sorted(helpers))).encode("ascii")


def vendored_tree(scripts: Path) -> Dict[str, bytes]:
    """What ``scripts/`` holds of the vendored files: ``qa.py``, ``launcher.sha256`` and everything under ``_kernel/``."""
    found: Dict[str, bytes] = {}
    for name in ("qa.py", LAUNCHER_HASH):
        if (scripts / name).exists():  # unsafe() has already refused a link or a non-file here
            found[name] = (scripts / name).read_bytes()
    kernel = scripts / "_kernel"
    for here, directories, names in os.walk(str(kernel), followlinks=False):
        directories[:] = sorted(d for d in directories if d != "__pycache__")
        for name in sorted(names):
            path = os.path.join(here, name)
            if name.endswith(".pyc"):
                continue
            relative = "_kernel/" + os.path.relpath(path, str(kernel)).replace(os.sep, "/")
            found[relative] = Path(path).read_bytes() if _regular(path) else b"<not a regular file>"
    return found


def skill_directories(root: Path) -> List[Path]:
    skills = root / "skills"
    if not skills.is_dir():
        return []
    return sorted(p for p in skills.iterdir() if p.is_dir() and not p.is_symlink())


def plugin_directories(root: Path) -> List[Path]:
    """The plugins under ``plugins/`` that keep scripts: they get the kernel, without the launcher."""
    plugins = root / "plugins"
    if not plugins.is_dir():
        return []
    return sorted(p for p in plugins.iterdir() if p.is_dir() and not p.is_symlink() and os.path.lexists(str(p / "scripts")))


def unsafe(skill: Path) -> List[str]:
    """Why ``skill`` cannot be vendored or checked: a link or non-directory where ``scripts``, ``_kernel`` or ``qa.py`` goes.

    Nothing is resolved or followed: a link is refused whatever it points at, so no write or delete can leave the skill.
    """
    found: List[str] = []
    scripts = skill / "scripts"
    for path, want_directory in ((scripts, True), (scripts / "_kernel", True), (scripts / "qa.py", False),
                                 (scripts / LAUNCHER_HASH, False)):
        try:
            mode = os.lstat(str(path)).st_mode
        except FileNotFoundError:
            if path == scripts:
                return found  # nothing below it can exist
            continue
        if stat.S_ISLNK(mode):
            found.append("symlink: %s is a symlink" % path.relative_to(skill).as_posix())
        elif stat.S_ISDIR(mode) != want_directory or not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            found.append("unsafe: %s is not a %s" % (path.relative_to(skill).as_posix(), "directory" if want_directory else "regular file"))
        if path == scripts and found:
            return found
    return found


def differences(expected: Dict[str, bytes], actual: Dict[str, bytes]) -> List[str]:
    found = ["missing: " + name for name in sorted(set(expected) - set(actual))]
    found += ["extra: " + name for name in sorted(set(actual) - set(expected))]
    found += ["differs: " + name for name in sorted(set(expected) & set(actual)) if expected[name] != actual[name]]
    return found


def write(scripts: Path, expected: Dict[str, bytes]) -> List[str]:
    """Replaces ``scripts/_kernel`` with ``expected``; the launcher is written, and made non-executable, only if expected.

    A vendored file that this kind of target does not hold (the launcher in a plugin, its hash in a skill) is removed, so that
    ``--check`` accepts what this leaves. Returns the names removed."""
    kernel = scripts / "_kernel"
    if kernel.exists():  # unsafe() has already refused a link here
        shutil.rmtree(str(kernel))
    removed = [name for name in ("qa.py", LAUNCHER_HASH) if name not in expected and (scripts / name).exists()]
    for name in removed:
        (scripts / name).unlink()
    launcher = scripts / "qa.py"
    for name, data in expected.items():
        target = scripts / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    if "qa.py" in expected:
        launcher.chmod(0o644)  # it is run as ``python3 qa.py``, never as an executable
    return removed


def main(argv: List[str]) -> int:
    check = "--check" in argv
    rest = [a for a in argv if a != "--check"]
    root: Optional[Path] = Path(".")
    if rest[:1] == ["--root"] and len(rest) == 2:
        root = Path(rest[1])
    elif rest:
        print("usage: vendor_kernel.py [--check] [--root <repository>]")
        return 2
    if not root.joinpath(*LAUNCHER).is_file():
        print("vendor_kernel.py: not a repository root: %s" % root)
        return 2
    skills = skill_directories(root)
    plugins = plugin_directories(root)
    if not skills and not plugins:
        print("0 skill(s) found under skills/: nothing to %s" % ("check" if check else "vendor"))
        return 0
    targets = skills + plugins
    refused = [(target, reason) for target in targets for reason in unsafe(target)]
    if refused and not check:  # all refusals come before the first write or delete
        for target, reason in refused:
            print("%s: %s" % (target.relative_to(root).as_posix() + "/scripts", reason))
        print("refused: nothing was written")
        return 1
    policy, missing = static_scripts_policy(root)
    policy_path = root.joinpath(*STATIC_SCRIPTS_POLICY)
    problems = 0
    if check:
        for line in missing:
            print("%s: static_scripts_drift: %s" % ("/".join(STATIC_SCRIPTS_POLICY), line))
            problems += 1
        current = policy_path.read_bytes() if policy_path.is_file() and not policy_path.is_symlink() else None
        if not missing and current != policy:
            print("%s: static_scripts_drift: it differs from what the shipped scripts give" % "/".join(STATIC_SCRIPTS_POLICY))
            problems += 1
    elif missing:
        for line in missing:
            print("%s: %s" % ("/".join(STATIC_SCRIPTS_POLICY), line))
        print("refused: nothing was written")
        return 1
    elif os.path.islink(str(policy_path)):
        print("%s: symlink: refused, nothing was written" % "/".join(STATIC_SCRIPTS_POLICY))
        return 1
    else:
        policy_path.write_bytes(policy)
    expected = source_tree(root)
    without_launcher = {name: data for name, data in expected.items() if name != "qa.py"}
    without_launcher[LAUNCHER_HASH] = launcher_hashes(expected["qa.py"], skills)
    for target in targets:
        scripts = target / "scripts"
        wanted = without_launcher if target in plugins else expected
        if check:
            for reason in unsafe(target):
                print("%s: %s" % (scripts.relative_to(root).as_posix(), reason))
                problems += 1
            if unsafe(target):
                continue
            for line in differences(wanted, vendored_tree(scripts)):
                print("%s: %s" % (scripts.relative_to(root).as_posix(), line))
                problems += 1
        else:
            for name in write(scripts, wanted):
                print("removed %s/%s" % (scripts.relative_to(root).as_posix(), name))
            print("vendored %s" % target.relative_to(root).as_posix())
    if check:
        print("%d skill(s) and %d plugin(s) checked, %d difference(s)" % (len(skills), len(plugins), problems))
        return 1 if problems else 0
    print("%d skill(s) and %d plugin(s) vendored" % (len(skills), len(plugins)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
