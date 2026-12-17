"""Visual-regression baselines: one attachment of a recorded container run, accepted under a name (milestone 5b).

``accept`` records the user's decision that one attachment (``qa run --attach``) is how the thing it shows should look: a
signed ``baseline.accepted`` event (``authority.EVENTS``) with the user's own words, like every other approval, so a ledger
copied without this machine's key accepts nothing. It is refused in a CI-pinned workspace, where nobody gives words, and
for a stored file that is no longer the bytes the run recorded, since that file is what the user looked at.

``compare`` sets an attachment beside the baseline of a name and records ``baseline.compared``. The comparison is by
sha256 only (deviation 111): the standard library has no image decoder, so any difference in the stored bytes, a rendering
difference nobody can see included, is ``changed``. The state derives every comparison again from the baseline in force
at its place in the fold (``state._baseline_compared``), so the recorded outcome is only a claim.

``listing`` reads the baselines the state holds. Nothing here reads or writes an attachment's bytes beyond hashing the
stored file on acceptance, and no report embeds them.
"""
from __future__ import annotations

from typing import Optional, Tuple

from . import config, ledger, schema, state
from . import execution as runs  # its name is the argument every function here takes
from .canonical import sha256_bytes
from .errors import QaError
from .workspace import Workspace, read_limited

# QaError codes raised here: approval_required, invalid_baseline_name, ci_config_pinned, unknown_execution,
# unknown_attachment, attachment_modified.

_NAME = {"$ref": "plan.schema.json#/$defs/name"}
_ATTACHMENT_ID = {"$ref": "defs.schema.json#/$defs/attachment_id"}
CI_PINNED_REFUSAL = ("a CI-pinned workspace accepts no baseline: nobody there gives the words. Accept it in the project's own "
                     "workspace, from a run recorded there")


def _check_name(name: object) -> str:
    if not isinstance(name, str) or schema.errors(name, _NAME):
        raise QaError("invalid_baseline_name", "a baseline name is lowercase letters and digits in words joined by single "
                                               "hyphens, at most 64 characters, as a plan name")
    return name


def _attachment(st: dict, execution: object, attachment: object) -> Tuple[dict, dict]:
    """The execution's record and its entry for ``attachment``, both as the state holds them."""
    record = st["executions"].get(execution) if isinstance(execution, str) else None
    if record is None:
        raise QaError("unknown_execution", "no such execution", execution=str(execution))
    entry = None
    if isinstance(attachment, str) and not schema.errors(attachment, _ATTACHMENT_ID):
        entry = next((item for item in record.get("attachments") or () if item["id"] == attachment), None)
    if entry is None:
        raise QaError("unknown_attachment", "the execution has no such attachment; `state show executions` lists them",
                      execution=execution, attachment=str(attachment))
    return record, entry


def _check_stored(ws: Workspace, execution: str, entry: dict) -> None:
    """The stored file is still the one the run recorded: a regular file of those exact bytes."""
    try:
        data = read_limited(ws.path("evidence", execution, "attachments", entry["id"] + ".png"), runs.ATTACH_MAX_BYTES)
    except OSError:  # missing, not a regular file, or larger than any file a run stores
        data = None
    if data is None or sha256_bytes(data) != entry["sha256"]:
        raise QaError("attachment_modified", "the stored attachment is not the file the run recorded; nothing was accepted",
                      execution=execution, attachment=entry["id"])


def _commit(record: dict) -> Optional[str]:
    commit = (record.get("git") or {}).get("commit")
    return commit if isinstance(commit, str) and commit else None


def accept(ws: Workspace, actor: ledger.Actor, *, execution: str, attachment: str, name: str, approval: str) -> dict:
    """Make ``attachment`` of ``execution`` the baseline of ``name``, with the user's own words in ``approval``."""
    if not isinstance(approval, str) or not approval.strip():
        raise QaError("approval_required", "accepting a baseline needs the user's own words in --approval")
    _check_name(name)
    with ws.lock():
        st = state.load(ws)
        if config.ci_pinned(st):
            raise QaError("ci_config_pinned", CI_PINNED_REFUSAL)
        record, entry = _attachment(st, execution, attachment)
        _check_stored(ws, execution, entry)
        commit = _commit(record)
        event = ledger.append(ws, actor, "baseline.accepted", {"name": name, "execution": execution, "attachment": attachment,
                                                               "sha256": entry["sha256"], "commit": commit, "approval": approval})
    return {"name": name, "execution": execution, "attachment": attachment, "sha256": entry["sha256"], "commit": commit,
            "event": event["id"]}


def compare(ws: Workspace, actor: ledger.Actor, *, execution: str, attachment: str, name: str) -> dict:
    """Set ``attachment`` of ``execution`` beside the baseline of ``name``, by sha256 only, and record the comparison.
    The observed hash is the one the run recorded; ``integrity`` answers whether the stored file still matches it."""
    _check_name(name)
    with ws.lock():
        st = state.load(ws)
        _record, entry = _attachment(st, execution, attachment)
        found = st["baselines"].get(name)
        expected = None if found is None else found["sha256"]
        observed = entry["sha256"]
        outcome = "no_baseline" if expected is None else "same" if expected == observed else "changed"
        event = ledger.append(ws, actor, "baseline.compared", {
            "name": name, "execution": execution, "attachment": attachment, "baseline_sha256": expected,
            "observed_sha256": observed, "outcome": outcome})
    return {"outcome": outcome, "baseline_sha256": expected, "observed_sha256": observed, "name": name, "execution": execution,
            "attachment": attachment, "event": event["id"]}


def listing(ws: Workspace) -> dict:
    """Every baseline in force, by name: what it is, who accepted it with which words, and how its comparisons went."""
    rows = []
    for name, found in sorted(state.load(ws)["baselines"].items()):
        comparisons = found["comparisons"]
        rows.append({"name": name, "sha256": found["sha256"], "execution": found["execution"], "attachment": found["attachment"],
                     "commit": found["commit"], "approval": found["approval"], "event": found["event"],
                     "replaced": len(found["previous"]), "comparisons": len(comparisons),
                     "last_outcome": comparisons[-1]["outcome"] if comparisons else None})
    return {"baselines": rows}
