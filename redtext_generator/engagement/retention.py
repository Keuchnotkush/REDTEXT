"""Post-engagement data destruction, driven by the RoE retention policy (#38).

The RoE embeds a :class:`~redtext_generator.engagement.roe.RetentionPolicy`
stating, per class of data, how many days it is kept. This module compares each
data item's age against that policy and destroys what is past retention.

Two deliberate properties (see ADR 0002 and docs/retention-and-destruction.md):

* **Dry-run by default.** :func:`destroy` deletes nothing unless ``execute=True``
  is passed. Destruction is irreversible, so the safe path — see what *would* go
  — is the default.
* **Tamper-evident record.** On execution each due file is hashed *before* it is
  unlinked, and a single ``destroy`` entry is appended to the hash-chained
  evidence log (#37) recording the paths, digests, and the stated method. So the
  proof that data was destroyed is itself tamper-evident.

**Honest limit.** ``os.remove`` unlinks a file; it is **not** a guarantee of
erasure. On SSDs, copy-on-write, or journaling filesystems the bytes can persist
after unlink. The helper records the policy's ``destruction_method`` but does not
itself perform secure erasure; the real guarantee is crypto-erase at the storage
layer (an encrypted volume whose key is destroyed). Overwriting in place was
rejected because it would imply a guarantee this tool cannot make.

Stdlib only.
"""

import hashlib
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import List

from .evidence import EvidenceLog
from .roe import _parse_dt

_HASH_CHUNK = 65536


@dataclass
class RetentionItem:
    """One piece of engagement data subject to the retention policy.

    ``data_class`` must be one the policy knows (``evidence_log``,
    ``target_pii``, ``generated_artifacts``). ``created`` is an ISO-8601
    timestamp of when the data came into being.
    """

    path: str
    data_class: str
    created: str


@dataclass
class DestructionPlan:
    """What the policy says about a set of items at a given time."""

    due: List[RetentionItem] = field(default_factory=list)
    kept: List[RetentionItem] = field(default_factory=list)


@dataclass
class DestructionResult:
    """Outcome of a :func:`destroy` call (dry-run or executed)."""

    executed: bool
    plan: DestructionPlan
    method: str
    destroyed: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)


def _is_due(policy, item, now):
    created = _parse_dt(item.created)
    days = policy.days_for(item.data_class)  # raises ValueError on unknown class
    cutoff = created + timedelta(days=days)
    ref = now if now is not None else datetime.now(created.tzinfo)
    try:
        return ref >= cutoff
    except TypeError as exc:
        raise ValueError(
            f"timezone mismatch comparing now to {item.path!r} created "
            f"{item.created!r}; use consistently aware or naive timestamps"
        ) from exc


def plan_destruction(policy, items, now=None):
    """Split ``items`` into those past retention (``due``) and those kept.

    ``now`` defaults to the current time, matched to each item's timezone
    awareness. Raises ``ValueError`` for an unknown data class.
    """
    plan = DestructionPlan()
    for item in items:
        (plan.due if _is_due(policy, item, now) else plan.kept).append(item)
    return plan


def _file_digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(_HASH_CHUNK), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def destroy(policy, items, *, now=None, execute=False, evidence_log=None,
            run_id=None):
    """Destroy data past its retention period; dry-run unless ``execute``.

    With ``execute=False`` (the default) nothing is deleted: the returned
    :class:`DestructionResult` carries the plan so the operator can review it.
    With ``execute=True`` each due file is hashed and unlinked; a due file that
    is already gone is reported in ``missing`` rather than raising. When
    ``evidence_log`` is given and anything was destroyed, one ``destroy`` entry
    is appended recording the paths, digests, and the stated method.
    """
    plan = plan_destruction(policy, items, now=now)
    result = DestructionResult(
        executed=execute, plan=plan, method=policy.destruction_method
    )
    if not execute:
        return result

    records = []
    for item in plan.due:
        if not os.path.exists(item.path):
            result.missing.append(item.path)
            continue
        record = {
            "path": item.path,
            "data_class": item.data_class,
            "digest": _file_digest(item.path),  # before deletion
            "size": os.path.getsize(item.path),
        }
        os.remove(item.path)
        result.destroyed.append(item.path)
        records.append(record)

    if evidence_log is not None and records:
        EvidenceLog(evidence_log).append(
            event="destroy",
            run_id=run_id or uuid.uuid4().hex,
            payload={
                "method": policy.destruction_method,
                "storage_location": policy.storage_location,
                "destroyed": records,
            },
        )
    return result


def items_from_manifest(data):
    """Build :class:`RetentionItem` objects from a parsed manifest.

    The manifest is ``{"items": [{"path", "data_class", "created"}, ...]}`` — an
    explicit list the operator supplies, so destruction never scans or guesses
    which files hold engagement data.
    """
    out = []
    for raw in data.get("items", []):
        out.append(RetentionItem(
            path=raw["path"],
            data_class=raw["data_class"],
            created=raw["created"],
        ))
    return out


# Re-exported for callers that type-annotate; keeps the public surface explicit.
__all__ = [
    "RetentionItem",
    "DestructionPlan",
    "DestructionResult",
    "plan_destruction",
    "destroy",
    "items_from_manifest",
]
