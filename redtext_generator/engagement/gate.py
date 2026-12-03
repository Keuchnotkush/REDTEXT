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
