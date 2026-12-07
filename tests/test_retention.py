"""Tests for the retention policy embedded in the RoE (issue #38, Part A).

The policy states, per class of data (the evidence log, captured target PII
including GoPhish click data, and generated artifacts), how long it is kept and
where, plus how it is destroyed. It lives on the RoE so the client's
countersignature (#42) also covers the retention commitment. It is optional, so
RoEs written before #38 still load and validate.
"""

import json

import pytest

from redtext_generator.engagement.roe import RetentionPolicy, RulesOfEngagement

from .roe_fixtures import valid_roe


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


# ── Backward compatibility ─────────────────────────────────────

def test_roe_without_retention_is_valid():
    roe = valid_roe()
    assert roe.retention is None
    assert roe.validate() == []


def test_pre_38_roe_json_without_retention_loads(tmp_path):
    """A file written before #38 has no 'retention' key at all."""
    data = valid_roe().to_dict()
    data.pop("retention", None)
    path = tmp_path / "roe.json"
    path.write_text(json.dumps(data))
    loaded = RulesOfEngagement.load(str(path))
    assert loaded.retention is None
    assert loaded.validate() == []


# ── Round-trip ─────────────────────────────────────────────────

def test_roe_with_retention_roundtrips(tmp_path):
    roe = valid_roe()
    roe.retention = _policy()
    path = tmp_path / "roe.json"
    roe.save(str(path))
    loaded = RulesOfEngagement.load(str(path))
    assert loaded.retention == _policy()
    assert loaded.validate() == []


def test_retention_serializes_as_plain_dict():
    """to_dict() must be JSON-ready (nested dict, not a dataclass)."""
    roe = valid_roe()
    roe.retention = _policy()
    assert isinstance(roe.to_dict()["retention"], dict)
    json.dumps(roe.to_dict())  # must not raise


# ── Validation ─────────────────────────────────────────────────

def test_validation_flags_negative_days_and_empty_fields():
    roe = valid_roe()
    roe.retention = _policy(target_pii_days=-1, destruction_method="  ")
    errors = roe.validate()
    assert any("target_pii_days" in e for e in errors)
    assert any("destruction_method" in e for e in errors)


def test_validation_flags_non_integer_days():
    roe = valid_roe()
    roe.retention = _policy(evidence_log_days="forever")
    assert any("evidence_log_days" in e for e in roe.validate())


def test_zero_days_is_allowed():
    """Zero = destroy immediately at engagement close; a valid choice."""
    roe = valid_roe()
    roe.retention = _policy(target_pii_days=0)
    assert roe.validate() == []


# ── Class lookup (used by the destruction helper, Part B) ──────

def test_days_for_maps_each_class():
    pol = _policy()
    assert pol.days_for("evidence_log") == 365
    assert pol.days_for("target_pii") == 30
    assert pol.days_for("generated_artifacts") == 90


def test_days_for_rejects_unknown_class():
    with pytest.raises(ValueError):
        _policy().days_for("mystery")
