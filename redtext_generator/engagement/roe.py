"""Rules of Engagement (RoE) capture and validation.

The RoE is the authorization context for an engagement. Generation is gated
on a *valid* RoE (see issue #36), so validity here means the engagement is
genuinely authorized and bounded, not merely that the fields are non-empty:

  * a named signatory **with stated authority** to authorize the work,
  * an explicit in-scope boundary and out-of-scope / no-go list,
  * an abort path (emergency contacts + abort conditions),
  * data jurisdiction and a per-target deconfliction process.

Stdlib only. Dataclasses keep the shape explicit and serializable.
"""

import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import List, Optional

# ── Time windows ───────────────────────────────────────────────
# A window is "<start>/<end>" where each side is an ISO-8601 datetime
# (date, date+time, optionally with a UTC offset). Seconds are optional.

WINDOW_SEPARATOR = "/"

# fromisoformat() only accepts the full forms before Python 3.11, so fall back
# through explicit strptime formats (e.g. "HH:MM" without seconds on 3.8).
_DT_FORMATS = (
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M%z",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M:%S%z",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M%z",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
)


def _parse_dt(value):
    """Parse an ISO-8601 datetime string (tolerant of missing seconds)."""
    s = value.strip()
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        pass
    for fmt in _DT_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    raise ValueError(f"unrecognized datetime {value!r} (use ISO-8601, e.g. 2026-12-01T09:00)")


def parse_window(window):
    """Parse a "start/end" window into ``(start, end)`` datetimes.

    Raises ``ValueError`` if the shape is wrong or ``end`` is not after ``start``.
    """
    if WINDOW_SEPARATOR not in window:
        raise ValueError("expected 'start/end' (e.g. 2026-12-01T09:00/2026-12-05T17:00)")
    start_s, end_s = window.split(WINDOW_SEPARATOR, 1)
    start, end = _parse_dt(start_s), _parse_dt(end_s)
    if (start.tzinfo is None) != (end.tzinfo is None):
        raise ValueError("start and end must both be naive or both be timezone-aware")
    if end <= start:
        raise ValueError("window end must be after its start")
    return start, end


# ── Allowed vectors ────────────────────────────────────────────
# Scope is enforced against a canonical set of scenario vectors. Operators may
# write free-form aliases in the RoE; these map them to the canonical key.

_VECTOR_PHRASES = {
    "phishing": "phishing", "email": "phishing", "email-phishing": "phishing",
    "phish": "phishing", "spearphishing": "phishing", "spear-phishing": "phishing",
    "smishing": "smishing", "sms": "smishing", "sms-phishing": "smishing",
    "text-phishing": "smishing",
    "quishing": "quishing", "qr": "quishing", "qr-code": "quishing",
    "qr-phishing": "quishing", "qr-code-phishing": "quishing",
    "vishing": "vishing", "voice": "vishing", "voice-phishing": "vishing",
    "phone": "vishing", "phone-call": "vishing", "call": "vishing",
    "physical": "physical", "physical-access": "physical", "onsite": "physical",
    "tailgating": "physical", "badge-cloning": "physical",
    "recon": "recon", "reconnaissance": "recon", "osint": "recon",
    "footprinting": "recon",
    "c2": "c2", "command-and-control": "c2", "c2-channel": "c2",
    "beaconing": "c2",
}
_WILDCARD_TOKENS = {"*", "all", "any", "everything"}

# Composite vectors expand to the set of canonical vectors they exercise.
COMPOSITE_VECTORS = {"full": ("recon", "phishing", "vishing", "physical")}


def _normalize_vector(value):
    """Map a vector string to its canonical key, ``"*"``, or ``None``."""
    token = re.sub(r"[\s_]+", "-", str(value).strip().lower())
    token = re.sub(r"-+", "-", token).strip("-")
    if token in _WILDCARD_TOKENS:
        return "*"
    return _VECTOR_PHRASES.get(token)


@dataclass
class Signatory:
    """A person authorizing the engagement.

    ``authority`` is load-bearing: a name and title alone do not establish
    that this person *may* authorize the work. It records what grants them
    that authority (e.g. a board delegation, a signed contract clause).
    """

    name: str
    title: str
    authority: str


@dataclass
class EmergencyContact:
    """A contact reachable to halt or deconflict the engagement."""

    name: str
    role: str
    phone: str


# Map a data class to the RetentionPolicy field holding its retention period.
_RETENTION_CLASS_FIELDS = {
    "evidence_log": "evidence_log_days",
    "target_pii": "target_pii_days",
    "generated_artifacts": "generated_artifacts_days",
}


@dataclass
class RetentionPolicy:
    """How long each class of engagement data is kept, where, and how destroyed.

    Per-class periods (in days): the hash-chained evidence log, captured target
    PII (including GoPhish click data), and generated artifacts/exports. A
    period of ``0`` means destroy at engagement close. Embedded in the RoE so
    the client's countersignature (#42) covers the retention commitment too.
    This is a stated, auditable policy and a destruction *helper* (#38) — not a
    technical guarantee that data cannot persist elsewhere.
    """

    evidence_log_days: int
    target_pii_days: int
    generated_artifacts_days: int
    storage_location: str
    destruction_method: str

    def validate(self) -> List[str]:
        """Return a list of problems with this policy (empty means valid)."""
        errors: List[str] = []
        for field in ("evidence_log_days", "target_pii_days",
                      "generated_artifacts_days"):
            value = getattr(self, field)
            # bool is an int subclass; reject it explicitly.
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                errors.append(
                    f"retention.{field} must be a non-negative integer (days)."
                )
        if not self.storage_location.strip():
            errors.append("retention.storage_location is required.")
        if not self.destruction_method.strip():
            errors.append("retention.destruction_method is required.")
        return errors

    def days_for(self, data_class: str) -> int:
        """Return the retention period in days for a named data class.

        Raises ``ValueError`` for an unknown class, so a typo in the destruction
        helper fails loudly instead of silently retaining data forever.
        """
        try:
            return getattr(self, _RETENTION_CLASS_FIELDS[data_class])
        except KeyError:
            raise ValueError(
                f"unknown retention data class: {data_class!r} "
                f"(known: {', '.join(sorted(_RETENTION_CLASS_FIELDS))})"
            ) from None


@dataclass
class RulesOfEngagement:
    """The authorization and scope context for a single engagement."""

    client_name: str
    engagement_name: str
    scope_description: str
    allowed_vectors: List[str]
    windows: List[str]
    authorized_signatories: List[Signatory]
    out_of_scope: List[str]
    emergency_contacts: List[EmergencyContact]
    abort_conditions: List[str]
    data_jurisdiction: str
    deconfliction: str = ""
    retention: Optional[RetentionPolicy] = None

    def validate(self) -> List[str]:
        """Return a list of problems with this RoE (empty list means valid).

        Reports *every* problem found, so an operator fixing an RoE sees the
        full list at once rather than one error per attempt.
        """
        errors: List[str] = []

        if not self.client_name.strip():
            errors.append("client_name is required.")
        if not self.engagement_name.strip():
            errors.append("engagement_name is required.")
        if not self.scope_description.strip():
            errors.append("scope_description is required.")

        if not self.allowed_vectors:
            errors.append("At least one allowed vector is required.")

        if not self.windows:
            errors.append("At least one authorized time window is required.")
        else:
            for i, w in enumerate(self.windows):
                try:
                    parse_window(w)
                except ValueError as exc:
                    errors.append(f"Window {i + 1} ('{w}'): {exc}")

        if not self.authorized_signatories:
            errors.append("At least one authorized signatory is required.")
        else:
            for i, s in enumerate(self.authorized_signatories):
                if not s.name.strip():
                    errors.append(f"Signatory {i + 1}: name is required.")
                if not s.authority.strip():
                    errors.append(
                        f"Signatory {i + 1} ({s.name or 'unnamed'}): "
                        "stated authority to authorize is required."
                    )

        if not self.out_of_scope:
            errors.append(
                "An explicit out-of-scope / no-go list is required "
                "(use an explicit 'none' entry if truly unbounded)."
            )

        if not self.emergency_contacts:
            errors.append("At least one emergency-stop contact is required.")
        else:
            for i, c in enumerate(self.emergency_contacts):
                if not c.name.strip() or not c.phone.strip():
                    errors.append(
                        f"Emergency contact {i + 1}: name and phone are required."
                    )

        if not self.abort_conditions:
            errors.append("At least one abort condition is required.")

        if not self.data_jurisdiction.strip():
            errors.append("data_jurisdiction is required.")

        if self.retention is not None:
            errors.extend(self.retention.validate())

        return errors

    def to_dict(self):
        return asdict(self)


    def is_valid(self) -> bool:
        """True when the RoE is a complete, authorized engagement context."""
        return not self.validate()

    def active_windows(self, now=None) -> List[str]:
        """Return the authorized windows that currently contain ``now``.

        ``now`` defaults to the current time, matched to each window's
        timezone-awareness. Malformed windows are skipped (``validate`` reports
        those separately).
        """
        active: List[str] = []
        for w in self.windows:
            try:
                start, end = parse_window(w)
            except ValueError:
                continue
            ref = now if now is not None else datetime.now(start.tzinfo)
            try:
                if start <= ref <= end:
                    active.append(w)
            except TypeError:
                # naive/aware mismatch between the supplied now and this window.
                continue
        return active

    def is_active(self, now=None) -> bool:
        """True when ``now`` falls inside at least one authorized window."""
        return bool(self.active_windows(now))

    def allows_vector(self, vector) -> bool:
        """True when ``vector`` is within this engagement's allowed vectors.

        A wildcard entry (``*``/``all``) permits any vector. A composite vector
        (e.g. ``full``) is allowed only when every vector it exercises is.
        """
        granted = {
            norm for norm in (_normalize_vector(v) for v in self.allowed_vectors)
            if norm is not None
        }
        if "*" in granted:
            return True
        key = str(vector).strip().lower()
        if key in COMPOSITE_VECTORS:
            return all(self.allows_vector(sub) for sub in COMPOSITE_VECTORS[key])
        canonical = _normalize_vector(key)
        return canonical is not None and canonical in granted

    def raise_if_invalid(self) -> None:
        """Raise ``ValueError`` listing every problem if the RoE is invalid."""
        errors = self.validate()
        if errors:
            raise ValueError(
                "Invalid Rules of Engagement:\n  - " + "\n  - ".join(errors)
            )

    @classmethod
    def from_dict(cls, data):
        data = dict(data)
        data["authorized_signatories"] = [Signatory(**s) for s in data["authorized_signatories"]]
        data["emergency_contacts"] = [EmergencyContact(**s) for s in data["emergency_contacts"]]
        if data.get("retention") is not None:
            data["retention"] = RetentionPolicy(**data["retention"])
        return cls(**data)

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f)

    @classmethod
    def load(cls,path):
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))



    def to_authority_letter(self):
        self.raise_if_invalid()
        signer = self.authorized_signatories[0]
        verif_contact = self.emergency_contacts[0]
        return f"""AUTHORITY LETTER {self.engagement_name}
Client:             {self.client_name}
Scope:              {self.scope_description}
Data jurisdiction:  {self.data_jurisdiction}

Authorized by:
{signer.name}, {signer.title} - authority: {signer.authority}

First EM Contact:   {verif_contact.name}, {verif_contact.phone}
Windows:            {", ".join(self.windows)}
"""


    def to_authorization_artifact(self):
        self.raise_if_invalid()

        vectors = "\n".join(f"  - {v}" for v in self.allowed_vectors)
        signatories = "\n".join(f"  - {s.name}, {s.title}, {s.authority}" for s in self.authorized_signatories)
        no_go = "\n".join(f"  - {n}" for n in self.out_of_scope)
        abort = "\n".join(f"  - {ab}" for ab in self.abort_conditions)
        contacts = "\n".join(f"  - {c.name}, {c.role}, {c.phone}" for c in self.emergency_contacts)

        return f"""AUTHORIZATION TO OPERATE {self.engagement_name}

Client:             {self.client_name}
Scope:              {self.scope_description}
Data jurisdiction:  {self.data_jurisdiction}
Windows:            {", ".join(self.windows)}

Allowed vectors:
{vectors}

Authorized by:
{signatories}

Out of scope / no-go:
{no_go}

Abort:
{abort}

Emergency-stop contacts:
{contacts}

Deconfliction:      {self.deconfliction}
"""
