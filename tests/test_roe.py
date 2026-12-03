"""Tests for the Rules of Engagement (RoE) capture model.

Increment 1: the RulesOfEngagement data model and its validation. A valid
RoE is the authorization context that generation is later gated on (#36), so
"valid" has to mean *actually authorized* — a real signatory with named
authority, an in-scope/no-go boundary, and a way to abort — not merely
"the fields are populated".
"""

from datetime import datetime, timezone

import pytest

from redtext_generator.engagement.roe import (
    EmergencyContact,
    RulesOfEngagement,
    Signatory,
    parse_window,
)


def _valid_roe(**overrides):
    """Build a fully-authorized RoE, overriding individual fields per test."""
    base = dict(
        client_name="Acme Corp",
        engagement_name="2026 Q4 Phishing Assessment",
        scope_description="Authorized SE assessment of corporate email users.",
        allowed_vectors=["email-phishing", "vishing"],
        windows=["2026-12-01T09:00/2026-12-05T17:00"],
        authorized_signatories=[
            Signatory(
                name="Dana Reyes",
                title="CISO",
                authority="Written board delegation dated 2026-11-01",
            )
        ],
        out_of_scope=["C-suite home addresses", "production payroll system"],
        emergency_contacts=[
            EmergencyContact(name="Dana Reyes", role="CISO", phone="+1-555-0100")
        ],
        abort_conditions=["Any real credential is captured and not in scope"],
        data_jurisdiction="US-CA",
        deconfliction="Notify SOC lead before each wave; 30-min deconfliction window.",
    )
    base.update(overrides)
    return RulesOfEngagement(**base)


def test_fully_populated_roe_is_valid():
    roe = _valid_roe()
    assert roe.validate() == []
    assert roe.is_valid() is True


def test_missing_client_name_is_invalid():
    roe = _valid_roe(client_name="")
    errors = roe.validate()
    assert roe.is_valid() is False
    assert any("client" in e.lower() for e in errors)


def test_no_signatories_is_invalid():
    roe = _valid_roe(authorized_signatories=[])
    errors = roe.validate()
    assert roe.is_valid() is False
    assert any("signator" in e.lower() for e in errors)


def test_signatory_without_authority_is_invalid():
    """A name on a form is not authorization — the authority must be stated."""
    roe = _valid_roe(
        authorized_signatories=[
            Signatory(name="Pat Lee", title="Manager", authority="")
        ]
    )
    errors = roe.validate()
    assert roe.is_valid() is False
    assert any("authority" in e.lower() for e in errors)


def test_no_emergency_contact_is_invalid():
    roe = _valid_roe(emergency_contacts=[])
    errors = roe.validate()
    assert roe.is_valid() is False
    assert any("emergency" in e.lower() for e in errors)


def test_no_allowed_vectors_is_invalid():
    roe = _valid_roe(allowed_vectors=[])
    errors = roe.validate()
    assert roe.is_valid() is False
    assert any("vector" in e.lower() for e in errors)


def test_no_abort_conditions_is_invalid():
    roe = _valid_roe(abort_conditions=[])
    errors = roe.validate()
    assert roe.is_valid() is False
    assert any("abort" in e.lower() for e in errors)


def test_no_window_is_invalid():
    roe = _valid_roe(windows=[])
    errors = roe.validate()
    assert roe.is_valid() is False
    assert any("window" in e.lower() for e in errors)


def test_validate_reports_every_problem_at_once():
    """An operator fixing an RoE wants the full list, not one error at a time."""
    roe = _valid_roe(client_name="", allowed_vectors=[], abort_conditions=[])
    errors = roe.validate()
    assert len(errors) >= 3


def test_raise_if_invalid_raises_on_bad_roe():
    roe = _valid_roe(client_name="")
    with pytest.raises(ValueError):
        roe.raise_if_invalid()


def test_raise_if_invalid_is_silent_on_good_roe():
    roe = _valid_roe()
    roe.raise_if_invalid()  # must not raise


def test_roundtrip_through_dict():
    roe = _valid_roe()
    assert RulesOfEngagement.from_dict(roe.to_dict()) == roe


def test_roundtrip_through_file(tmp_path):
    roe = _valid_roe()
    path = tmp_path / "roe.json"
    roe.save(path)
    assert RulesOfEngagement.load(path) == roe


def test_authority_letter_contains_key_facts():
    art = _valid_roe().to_authority_letter()
    assert "Authorized" in art
    assert "Written board delegation dated 2026-11-01" in art
    assert "+1-555-0100" in art


def test_authority_letter_refuses_invalid_roe():
    with pytest.raises(ValueError):
        _valid_roe(client_name="").to_authority_letter()


def test_authorization_artifact_contains_key_facts():
    art = _valid_roe().to_authorization_artifact()
    assert "Acme Corp" in art
    assert "board delegation" in art
    assert "production payroll system" in art


def test_authorization_artifact_refuses_invalid_roe():
    with pytest.raises(ValueError):
        _valid_roe(client_name="").to_authorization_artifact()


# ── Window parsing & format validation ─────────────────────────

def test_parse_window_accepts_minute_precision():
    start, end = parse_window("2026-12-01T09:00/2026-12-05T17:00")
    assert start == datetime(2026, 12, 1, 9, 0)
    assert end == datetime(2026, 12, 5, 17, 0)


def test_parse_window_rejects_missing_separator():
    with pytest.raises(ValueError):
        parse_window("2026-12-01T09:00")


def test_parse_window_rejects_end_before_start():
    with pytest.raises(ValueError):
        parse_window("2026-12-05T17:00/2026-12-01T09:00")


def test_malformed_window_makes_roe_invalid():
    roe = _valid_roe(windows=["not-a-window"])
    errors = roe.validate()
    assert any("Window 1" in e for e in errors)
    assert roe.is_valid() is False


# ── Active-window enforcement ──────────────────────────────────

def test_is_active_inside_window():
    roe = _valid_roe(windows=["2026-12-01T00:00/2026-12-31T23:59"])
    assert roe.is_active(now=datetime(2026, 12, 15, 12, 0)) is True


def test_is_not_active_before_window():
    roe = _valid_roe(windows=["2026-12-01T00:00/2026-12-31T23:59"])
    assert roe.is_active(now=datetime(2026, 11, 30, 23, 59)) is False


def test_is_not_active_after_window():
    roe = _valid_roe(windows=["2026-12-01T00:00/2026-12-31T23:59"])
    assert roe.is_active(now=datetime(2027, 1, 1, 0, 0)) is False


def test_active_when_any_window_matches():
    roe = _valid_roe(windows=[
        "2026-01-01T00:00/2026-01-31T23:59",
        "2026-12-01T00:00/2026-12-31T23:59",
    ])
    assert roe.is_active(now=datetime(2026, 12, 15, 12, 0)) is True


def test_is_active_handles_timezone_aware_window():
    roe = _valid_roe(windows=["2026-12-01T00:00+00:00/2026-12-31T23:59+00:00"])
    inside = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
    assert roe.is_active(now=inside) is True


# ── Vector-scope enforcement ───────────────────────────────────

def test_allows_vector_direct_match():
    roe = _valid_roe(allowed_vectors=["phishing"])
    assert roe.allows_vector("phishing") is True


def test_allows_vector_via_alias():
    # "email-phishing" is a free-form alias for the canonical "phishing".
    roe = _valid_roe(allowed_vectors=["email-phishing"])
    assert roe.allows_vector("phishing") is True


def test_disallows_out_of_scope_vector():
    roe = _valid_roe(allowed_vectors=["phishing"])
    assert roe.allows_vector("vishing") is False


def test_wildcard_allows_everything():
    roe = _valid_roe(allowed_vectors=["all"])
    assert roe.allows_vector("c2") is True
    assert roe.allows_vector("physical") is True


def test_full_requires_all_constituents():
    partial = _valid_roe(allowed_vectors=["phishing", "vishing"])
    assert partial.allows_vector("full") is False
    complete = _valid_roe(
        allowed_vectors=["recon", "phishing", "vishing", "physical"]
    )
    assert complete.allows_vector("full") is True


def test_unrecognized_allowed_vector_grants_nothing():
    roe = _valid_roe(allowed_vectors=["interpretive-dance"])
    assert roe.allows_vector("phishing") is False

