"""Tests for the retention destruction helper (issue #38, Part B).

The helper compares each data item's age against the RoE's per-class retention
policy, and destroys what is past retention. It is **dry-run by default** —
nothing is deleted unless ``execute=True`` — and on execution it unlinks each
due file and appends a tamper-evident ``destroy`` entry to the evidence log,
hashing each file *before* deletion so the record proves what was destroyed.

Unlink is not a guarantee of erasure on SSD/CoW/journaled storage; see the
module and policy docs. The helper records the stated method; the real
guarantee is crypto-erase at the storage layer.
"""

import os
from datetime import datetime, timedelta, timezone

import pytest

from redtext_generator.engagement.evidence import EvidenceLog
from redtext_generator.engagement.retention import (
    RetentionItem,
    destroy,
    plan_destruction,
)
from redtext_generator.engagement.roe import RetentionPolicy


def _policy(**overrides):
    base = dict(
        evidence_log_days=365,
        target_pii_days=30,
        generated_artifacts_days=90,
        storage_location="encrypted volume, eu-west-1",
        destruction_method="crypto-erase + unlink",
    )
    base.update(overrides)
    return RetentionPolicy(**base)


def _file(tmp_path, name, content="data"):
    p = tmp_path / name
    p.write_text(content)
    return str(p)


def _days_ago(n):
    return (datetime.now(timezone.utc) - timedelta(days=n)).isoformat()


# ── Planning ───────────────────────────────────────────────────

def test_plan_splits_due_from_kept(tmp_path):
    pol = _policy()
    items = [
        RetentionItem(_file(tmp_path, "pii_old"), "target_pii", _days_ago(40)),
        RetentionItem(_file(tmp_path, "pii_new"), "target_pii", _days_ago(5)),
        RetentionItem(_file(tmp_path, "art_old"), "generated_artifacts", _days_ago(40)),
    ]
    plan = plan_destruction(pol, items)
    due = {os.path.basename(i.path) for i in plan.due}
    kept = {os.path.basename(i.path) for i in plan.kept}
    assert due == {"pii_old"}                 # PII past 30 days
    assert kept == {"pii_new", "art_old"}     # art_old still within 90


def test_zero_days_is_due_immediately(tmp_path):
    pol = _policy(target_pii_days=0)
    item = RetentionItem(_file(tmp_path, "pii"), "target_pii", _days_ago(0))
    assert plan_destruction(pol, [item]).due


# ── Dry-run is the default ─────────────────────────────────────

def test_dry_run_deletes_nothing(tmp_path):
    pol = _policy()
    path = _file(tmp_path, "pii_old")
    item = RetentionItem(path, "target_pii", _days_ago(40))
    result = destroy(pol, [item])  # execute defaults to False
    assert result.executed is False
    assert result.destroyed == []
    assert os.path.exists(path)          # untouched
    assert [i.path for i in result.plan.due] == [path]


# ── Execution ──────────────────────────────────────────────────

def test_execute_unlinks_only_due_files(tmp_path):
    pol = _policy()
    due = _file(tmp_path, "pii_old")
    kept = _file(tmp_path, "pii_new")
    items = [
        RetentionItem(due, "target_pii", _days_ago(40)),
        RetentionItem(kept, "target_pii", _days_ago(5)),
    ]
    result = destroy(pol, items, execute=True)
    assert result.executed is True
    assert not os.path.exists(due)
    assert os.path.exists(kept)
    assert result.destroyed == [due]


def test_execute_appends_tamper_evident_destroy_entry(tmp_path):
    pol = _policy()
    due = _file(tmp_path, "pii_old", content="secret click data")
    log_path = str(tmp_path / "evidence.log")
    item = RetentionItem(due, "target_pii", _days_ago(40))
    destroy(pol, [item], execute=True, evidence_log=log_path, run_id="teardown-1")
    log = EvidenceLog(log_path)
    entry = log.entries()[-1]
    assert entry.event == "destroy"
    assert entry.run_id == "teardown-1"
    assert entry.payload["method"] == pol.destruction_method
    destroyed = entry.payload["destroyed"]
    assert destroyed[0]["path"] == due
    assert destroyed[0]["digest"].startswith("sha256:")  # hashed before deletion
    log.verify()  # chain intact


def test_missing_due_file_is_reported_not_fatal(tmp_path):
    pol = _policy()
    gone = str(tmp_path / "already_gone")
    item = RetentionItem(gone, "target_pii", _days_ago(40))
    result = destroy(pol, [item], execute=True)
    assert gone in result.missing
    assert result.destroyed == []


def test_unknown_data_class_raises(tmp_path):
    pol = _policy()
    item = RetentionItem(_file(tmp_path, "x"), "mystery", _days_ago(40))
    with pytest.raises(ValueError):
        plan_destruction(pol, [item])
