"""Authorization gate for scenario generation (issue #36).

Offensive scenario generation refuses to run unless the operator supplies a
*valid* Rules of Engagement (RoE) — see :mod:`redtext_generator.engagement.roe`
for what "valid" means (a named signatory with stated authority, an explicit
no-go boundary, an abort path, data jurisdiction).

**This is a workflow control, not an abuse-prevention mechanism.** Redtext is
GPLv3; anyone can fork it and delete this file. The gate exists to keep an
*authorized* operator honest and to leave a paper trail — it does not and
cannot stop a determined bad actor. See ``docs/abuse-prevention.md``.

The RoE is resolved, in order, from:

  1. ``args.roe`` — the ``--roe <path>`` CLI flag;
  2. the ``REDTEXT_ROE`` environment variable.

Stdlib only.
"""

import json
import os

from .roe import RulesOfEngagement

ROE_ENV_VAR = "REDTEXT_ROE"
TRUST_STORE_ENV_VAR = "REDTEXT_TRUST_STORE"


class RoEGateError(Exception):
    """Raised when generation is attempted without a valid RoE context."""


def resolve_roe_path(args):
    """Return the RoE path from ``--roe`` or ``$REDTEXT_ROE``, or ``None``."""
    path = getattr(args, "roe", None)
    if path:
        return path
    return os.environ.get(ROE_ENV_VAR) or None


def load_authorized_roe(args, vector=None):
    """Load and validate the RoE that gates generation.

    Returns the :class:`RulesOfEngagement` when it is present, valid, currently
    inside an authorized time window, and (when ``vector`` is given) authorizes
    that vector. Raises :class:`RoEGateError`, with an operator-facing message,
    otherwise: no RoE supplied, missing/unparseable file, invalid RoE, no active
    window, or an out-of-scope vector.
    """
    path = resolve_roe_path(args)
    if not path:
        raise RoEGateError(
            "Generation is gated on a valid Rules of Engagement (RoE).\n"
            f"  Supply one with --roe <path> or the {ROE_ENV_VAR} environment "
            "variable.\n"
            "  Build one from redtext_generator.engagement.roe.RulesOfEngagement "
            "and call .save(path)."
        )

    try:
        roe = RulesOfEngagement.load(path)
    except FileNotFoundError as exc:
        raise RoEGateError(f"RoE file not found: {path}") from exc
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RoEGateError(f"RoE file could not be parsed ({path}): {exc}") from exc

    errors = roe.validate()
    if errors:
        raise RoEGateError(
            "Refusing to generate: the Rules of Engagement at "
            f"{path} is not a valid authorization context.\n  - "
            + "\n  - ".join(errors)
        )

    if not roe.is_active():
        raise RoEGateError(
            "Refusing to generate: no authorized time window is currently "
            "active for this engagement.\n  Authorized windows:\n    - "
            + "\n    - ".join(roe.windows)
        )

    if vector is not None and not roe.allows_vector(vector):
        raise RoEGateError(
            f"Refusing to generate: '{vector}' is not an allowed vector for "
            "this engagement.\n  Allowed vectors:\n    - "
            + "\n    - ".join(roe.allowed_vectors)
        )

    return roe


def _resolve_trust_store_path(args):
    """Return the trust-store path from ``--trust-store`` or the env var, or None."""
    path = getattr(args, "trust_store", None)
    if path:
        return path
    return os.environ.get(TRUST_STORE_ENV_VAR) or None


def enforce_countersignature(args, roe):
    """Verify the RoE countersignature when the policy requires it (issue #42).

    Returns the verified signer's key id, or ``None`` when
    ``--require-countersignature`` is not set (the default: solo/lab use). When
    it is set, the RoE must carry a valid detached signature (``<roe>.sig``)
    from a signer pinned in the trust store; otherwise :class:`RoEGateError` is
    raised with an operator-facing message and generation is refused.

    This is a workflow/accountability control, not prevention (GPLv3 —
    strippable). Its security rests on the out-of-band key exchange that
    populates the trust store; see docs/abuse-prevention.md and ADR 0002.
    """
    if not getattr(args, "require_countersignature", False):
        return None

    # Imported lazily so the core stays usable without the [crypto] extra.
    from . import signing

    trust_path = _resolve_trust_store_path(args)
    if not trust_path:
        raise RoEGateError(
            "--require-countersignature is set but no trust store was given.\n"
            "  Supply one with --trust-store <file> or the "
            f"{TRUST_STORE_ENV_VAR} environment variable.\n"
            "  It must hold the client public keys exchanged out-of-band."
        )

    roe_path = resolve_roe_path(args)
    sig_path = signing.sig_path_for(roe_path)
    if not os.path.exists(sig_path):
        raise RoEGateError(
            "Refusing to generate: --require-countersignature is set but no "
            f"signature was found at {sig_path}.\n  The client must sign the RoE "
            "and place the detached signature beside it."
        )

    try:
        trust_store = signing.TrustStore.load(trust_path)
    except (OSError, ValueError, KeyError) as exc:
        raise RoEGateError(f"Trust store could not be read ({trust_path}): {exc}") from exc

    try:
        sig = signing.load_sig(sig_path)
    except (OSError, ValueError) as exc:
        raise RoEGateError(f"Signature could not be read ({sig_path}): {exc}") from exc

    try:
        return signing.verify_sig(roe, sig, trust_store)
    except signing.SigningError as exc:
        raise RoEGateError(
            f"Refusing to generate: the RoE countersignature did not verify.\n  {exc}"
        ) from exc
