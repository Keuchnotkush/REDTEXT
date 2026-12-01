"""Shared test helpers for building a valid Rules of Engagement on disk.

Not a test module (no ``test_`` prefix) so pytest/unittest will not collect it.
Generation is gated on a valid RoE (#36), so most CLI/interactive tests need a
valid RoE file to exercise the generation path at all.
"""

from redtext_generator.engagement.roe import (
    EmergencyContact,
    RulesOfEngagement,
    Signatory,
)


def valid_roe():
    """Return a fully-authorized RulesOfEngagement for tests."""
    return RulesOfEngagement(
        client_name="Acme Corp",
        engagement_name="2026 Q4 Phishing Assessment",
        scope_description="Authorized SE assessment of corporate email users.",
        allowed_vectors=["email-phishing", "vishing"],
        windows=["2026-12-01T09:00/2026-12-05T17:00"],
        authorized_signatories=[
            Signatory(
                name="Dana Reyes",
                title="CISO",
                authority="Board-delegated authority to commission security testing.",
            )
        ],
        out_of_scope=["production payroll systems", "customer PII exfiltration"],
        emergency_contacts=[
            EmergencyContact(name="Sam Okafor", role="SOC lead", phone="+1-555-0100")
        ],
        abort_conditions=["any production outage", "law-enforcement involvement"],
        data_jurisdiction="United States (data held in us-east-1).",
        deconfliction="Notify SOC lead before each wave.",
    )


def write_valid_roe(path):
    """Write a valid RoE JSON to ``path`` and return the path (as str)."""
    roe = valid_roe()
    roe.save(str(path))
    return str(path)
