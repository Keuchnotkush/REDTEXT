"""Shared test helpers for building a valid Rules of Engagement on disk.

Not a test module (no ``test_`` prefix) so pytest/unittest will not collect it.
Generation is gated on a valid RoE (#36), so most CLI/interactive tests need a
valid RoE file to exercise the generation path at all.
"""

from datetime import datetime, timedelta

from redtext_generator.engagement.roe import (
    EmergencyContact,
    RulesOfEngagement,
    Signatory,
)


def _always_active_window():
    """A window spanning yesterday → next year, so tests are never time-flaky."""
    now = datetime.now()
    start = (now - timedelta(days=1)).replace(microsecond=0)
    end = (now + timedelta(days=365)).replace(microsecond=0)
    return f"{start.isoformat()}/{end.isoformat()}"


def valid_roe():
    """Return a fully-authorized RulesOfEngagement for tests.

    Allows every scenario vector and is currently inside its time window, so
    the gate (RoE validity + active window + vector scope) always passes.
    """
    return RulesOfEngagement(
        client_name="Acme Corp",
        engagement_name="2026 Q4 Phishing Assessment",
        scope_description="Authorized SE assessment of corporate email users.",
        allowed_vectors=["phishing", "smishing", "quishing", "vishing",
                         "physical", "recon", "c2"],
        windows=[_always_active_window()],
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
