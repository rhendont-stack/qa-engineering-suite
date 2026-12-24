from __future__ import annotations

import json

import pytest

import qa
from helpers import REPO
from qa import catalog
from qa.errors import QaError


def test_versions():
    assert (qa.KERNEL_VERSION, qa.SCHEMA_VERSION) == ("0.1.0-rc.1", "1")


def test_release_versions_agree():
    """What a user pins is the release candidate; what a skill declares is the version it is a candidate for."""
    skills = json.loads((REPO / "catalog.json").read_text(encoding="utf-8"))["skills"]
    declared = {name: catalog.parse_frontmatter((REPO / "skills" / name / "SKILL.md").read_text(encoding="utf-8"))["metadata"]
                for name in skills}
    assert len(declared) == 16 and {meta["suite-version"] for meta in declared.values()} == {"0.1.0"}
    entries = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))["plugins"]
    guard = json.loads((REPO / "plugins" / "qa-command-guard" / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert [entry["version"] for entry in entries] == ["0.1.0-rc.1"] * 4
    assert guard["version"] == qa.KERNEL_VERSION == "0.1.0-rc.1"


def test_resource_dir_missing():
    with pytest.raises(QaError) as e:
        qa.resource_dir("no-such-kind")
    assert e.value.code == "resource_missing"


def test_qa_error_to_json():
    e = QaError("invalid_json", "bad input", line=3)
    assert (e.code, e.message, e.details) == ("invalid_json", "bad input", {"line": 3})
    assert e.to_json() == {"code": "invalid_json", "message": "bad input", "details": {"line": 3}}


def test_py_fixture_runs_kernel_from_source(py):
    r = py.run("import qa; print(qa.KERNEL_VERSION)")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == qa.KERNEL_VERSION


def test_frozen_now_moves_only_on_demand(frozen_now):
    from datetime import datetime, timezone

    from qa import ids

    assert ids.now_utc() is not None and ids.now_utc().microsecond % 1000 == 0
    frozen_now.set(datetime(2026, 1, 1, tzinfo=timezone.utc))
    frozen_now.advance(1.5)
    assert ids.format_ts(ids.now_utc()) == "2026-01-01T00:00:01.500Z"
    with pytest.raises(ValueError):
        frozen_now.set(datetime(2026, 1, 1))
