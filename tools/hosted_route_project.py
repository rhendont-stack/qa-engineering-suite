"""Builds the project that ``.github/workflows/hosted-ci-route.yml`` re-runs: a copy of ``fixtures/blocked-env`` as a repository of
its own, with the suite's kernel and an accepted configuration tracked, as `qa ci generate` needs them.

Usage: python3 -I tools/hosted_route_project.py DIR      (DIR must not exist)

The contents, the identity and the dates are fixed, so the same checkout of the suite gives the same commit on any machine: a run
recorded in a project built here pairs with the hosted runner's run of the same command. The commit changes when the kernel, the
launcher or the fixture does; the configuration hash, which the workflow carries, does not.

The configuration is ``qa init``'s own with a ``ci`` environment whose standing authorization is ``test-execution-local`` and
nothing else. The project stays untrusted, so every run in it goes through a container.

Prints one JSON object: ``ok``, ``root``, ``commit`` and ``config_hash``; or ``ok`` false with ``error``. Exit 0, or 2 when refused.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

SUITE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUITE / "shared" / "kernel"))
sys.dont_write_bytecode = True

from qa import workspace  # noqa: E402
from qa.canonical import sha256_bytes  # noqa: E402

FIXTURE = SUITE / "fixtures" / "blocked-env"
SCRIPTS = SUITE / "skills" / "qa-release" / "scripts"
INSTALLED = ".claude/skills/qa-release/scripts"
PROJECT_NAME = "hosted-ci-route"
CI_ENVIRONMENT = "ci-github"
ACTIVITIES = ["test-execution-local"]
STAMP = "2026-01-01T00:00:00+00:00"
IDENTITY = {"GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid", "GIT_AUTHOR_DATE": STAMP,
            "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid", "GIT_COMMITTER_DATE": STAMP}
# Nothing a machine configures (a hook, a signature, a line-ending rule, an ignore file) may change the commit.
NEUTRAL = ["-c", "core.autocrlf=false", "-c", "core.hooksPath=" + os.devnull, "-c", "commit.gpgsign=false",
           "-c", "core.excludesFile=" + os.devnull, "-c", "core.attributesFile=" + os.devnull]


def files_under(top: Path) -> List[Path]:
    return sorted(p for p in top.rglob("*") if p.is_file() and not p.is_symlink() and "__pycache__" not in p.parts)


def configuration() -> bytes:
    cfg = workspace.default_config(PROJECT_NAME)
    cfg["environments"].append({"id": CI_ENVIRONMENT, "class": "ci"})
    cfg["standing_authorizations"].append({"environment": CI_ENVIRONMENT, "activities": list(ACTIVITIES)})
    return workspace.config_bytes(cfg)


def contents() -> Dict[str, bytes]:
    files = {p.relative_to(FIXTURE).as_posix(): p.read_bytes() for p in files_under(FIXTURE)}
    files.update(("%s/%s" % (INSTALLED, p.relative_to(SCRIPTS).as_posix()), p.read_bytes()) for p in files_under(SCRIPTS))
    files[".qa/.gitignore"] = workspace.GITIGNORE.encode("utf-8")
    files[".qa/config.json"] = configuration()
    return files


def git(root: Path, *args: str) -> str:
    environment = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(root), "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_CONFIG_GLOBAL": os.devnull}
    environment.update(IDENTITY)
    done = subprocess.run(["git", "-C", str(root)] + NEUTRAL + list(args), env=environment, check=True, stdout=subprocess.PIPE)
    return done.stdout.decode("utf-8").strip()


def build(root: Path) -> Dict[str, object]:
    files = contents()
    root.mkdir(parents=True)
    for relative, data in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.chmod(str(path), 0o644)
    git(root, "init", "-q")
    git(root, "add", "--force", "--all")
    git(root, "commit", "-q", "-m", "The hosted CI route's fixture project")
    return {"ok": True, "root": str(root), "commit": git(root, "rev-parse", "HEAD"), "config_hash": sha256_bytes(files[".qa/config.json"])}


def main(argv: List[str]) -> int:
    if len(argv) != 1 or argv[0].startswith("-"):
        print(json.dumps({"ok": False, "error": "usage", "usage": "hosted_route_project.py DIR"}, sort_keys=True))
        return 2
    root = Path(argv[0])
    if os.path.lexists(str(root)):
        print(json.dumps({"ok": False, "error": "exists", "root": str(root)}, sort_keys=True))
        return 2
    if shutil.which("git") is None:
        print(json.dumps({"ok": False, "error": "git_missing"}, sort_keys=True))
        return 2
    print(json.dumps(build(root), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
