"""Ed25519 client countersignature of the Rules of Engagement (issue #42).

The gate (issue #36) keeps an *authorized* operator honest, but an operator
acting alone can still write their own RoE. The countersignature closes that:
the **client** signs the canonical RoE out-of-band with a private key, and the
operator verifies that signature against a public key **pinned in a trust
store**. An operator can no longer fabricate authorization by themselves, and
any tampering or backdating is detectable by the client or an auditor.

This is non-repudiation and tamper-*evidence*, **not** prevention. The operator
controls the local files and can disable the policy or run a stripped GPLv3
fork; the security rests entirely on the *out-of-band* key exchange — the trust
store must be populated from keys received through a trusted channel, never
from the RoE itself. See ``docs/abuse-prevention.md`` and ADR 0002.

**Crypto-agility.** The signature record and trust-store entries carry an
``alg`` field. Only ``ed25519`` is implemented today; a post-quantum scheme
(ML-DSA, or a classical+PQ hybrid) can be added later by handling a new ``alg``
value, with no change to the on-disk format. Ed25519 was chosen because every
client already has it (e.g. via ``ssh-keygen``), which the out-of-band exchange
depends on — see ADR 0002 for the full post-quantum rationale.

Requires the optional ``[crypto]`` extra::

    pip install redtext-generator[crypto]

The rest of the package stays stdlib-only; importing this module without the
extra installed raises a clear, actionable error only when a signing or
verifying call is actually made.
"""

import base64
import json
from datetime import datetime, timezone

from .evidence import _canonical, content_digest

ALG_ED25519 = "ed25519"

try:  # the [crypto] extra
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
        Ed25519PublicKey,
    )

    _HAVE_CRYPTO = True
except ImportError:  # pragma: no cover - exercised only without the extra
    _HAVE_CRYPTO = False


class SigningError(Exception):
    """Raised for any signing/verification failure, including a missing extra.

    Verification raises this — never a cryptography-internal exception — so the
    gate has a single, stable failure type to refuse on.
    """


def _require_crypto():
    if not _HAVE_CRYPTO:
        raise SigningError(
            "RoE countersignatures need the optional 'crypto' extra. Install it "
            "with:  pip install redtext-generator[crypto]"
        )


def _roe_message(roe):
    """Return the exact canonical bytes that are signed and verified.

    Same canonicalization as the evidence log, so the signed form is stable and
    independent of key order or incidental whitespace.
    """
    return _canonical(roe.to_dict())


# ── Key material ───────────────────────────────────────────────

def new_keypair():
    """Return ``(private_key, public_key_b64)`` for a fresh Ed25519 key.

    ``public_key_b64`` is the base64 of the 32 raw public-key bytes — the form
    stored in a trust store and exchanged out-of-band.
    """
    _require_crypto()
    private_key = Ed25519PrivateKey.generate()
    return private_key, _public_b64(private_key.public_key())


def _public_b64(public_key):
    raw = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(raw).decode("ascii")


def save_private_key(private_key, path):
    """Write an unencrypted PKCS#8 PEM private key to ``path``.

    Unencrypted for scripting convenience; protect it with filesystem
    permissions, or manage keys with ``ssh-keygen`` instead (see ADR 0002).
    """
    _require_crypto()
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    with open(path, "wb") as fh:
        fh.write(pem)


def load_private_key(path):
    """Load an Ed25519 private key from a PEM file."""
    _require_crypto()
    with open(path, "rb") as fh:
        key = serialization.load_pem_private_key(fh.read(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise SigningError(f"{path} is not an Ed25519 private key")
    return key


# ── Trust store ────────────────────────────────────────────────

class TrustStore:
    """Public keys approved to countersign, keyed by key id.

    Populated out-of-band from a trusted channel. Verification trusts a signer
    only if its key id is present here and the pinned key verifies the
    signature — the RoE never contributes its own trust.
    """

    def __init__(self):
        self._keys = {}

    def add(self, key_id, public_key_b64, alg=ALG_ED25519):
        self._keys[key_id] = {"alg": alg, "public_key": public_key_b64}
        return self

    def get(self, key_id):
        return self._keys.get(key_id)

    def public_key_b64(self, key_id):
        entry = self._keys.get(key_id)
        return entry["public_key"] if entry else None

    def alg(self, key_id):
        entry = self._keys.get(key_id)
        return entry["alg"] if entry else None

    def save(self, path):
        data = {
            "keys": [
                {"key_id": kid, "alg": e["alg"], "public_key": e["public_key"]}
                for kid, e in sorted(self._keys.items())
            ]
        }
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)

    @classmethod
    def load(cls, path):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        store = cls()
        for entry in data.get("keys", []):
            store.add(
                entry["key_id"],
                entry["public_key"],
                alg=entry.get("alg", ALG_ED25519),
            )
        return store


# ── Signing / verifying ────────────────────────────────────────

def sign_roe(roe, private_key, key_id):
    """Return a detached signature record over the canonical RoE.

    The record names the signer (``key_id``), the algorithm (``alg``), and the
    RoE digest it covers, so an auditor can see which RoE was signed by whom.
    """
    _require_crypto()
    signature = private_key.sign(_roe_message(roe))
    return {
        "alg": ALG_ED25519,
        "key_id": key_id,
        "roe_digest": content_digest(roe.to_dict()),
        "signature": base64.b64encode(signature).decode("ascii"),
        "created": datetime.now(timezone.utc).isoformat(),
    }


def verify_sig(roe, sig, trust_store):
    """Verify ``sig`` over ``roe`` against ``trust_store``; return the signer id.

    Raises :class:`SigningError` if the algorithm is unsupported, the signer is
    not pinned, the pinned algorithm disagrees with the signature, or the
    signature does not verify (wrong key or tampered RoE).
    """
    _require_crypto()

    alg = sig.get("alg")
    if alg != ALG_ED25519:
        raise SigningError(f"unsupported signature algorithm: {alg!r}")

    key_id = sig.get("key_id")
    entry = trust_store.get(key_id)
    if entry is None:
        raise SigningError(f"signer {key_id!r} is not pinned in the trust store")
    if entry["alg"] != alg:
        raise SigningError(
            f"pinned algorithm for {key_id!r} is {entry['alg']!r}, "
            f"signature is {alg!r}"
        )

    try:
        raw_pub = base64.b64decode(entry["public_key"])
        raw_sig = base64.b64decode(sig["signature"])
    except (ValueError, KeyError) as exc:
        raise SigningError(f"malformed signature material: {exc}") from exc

    public_key = Ed25519PublicKey.from_public_bytes(raw_pub)
    try:
        public_key.verify(raw_sig, _roe_message(roe))
    except InvalidSignature as exc:
        raise SigningError(
            f"signature from {key_id!r} does not verify — wrong key or the RoE "
            "was altered after signing"
        ) from exc

    return key_id


# ── Sidecar persistence ────────────────────────────────────────

def sig_path_for(roe_path):
    """Conventional sidecar path for an RoE's signature: ``<roe>.sig``."""
    return str(roe_path) + ".sig"


def save_sig(sig, path):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(sig, fh, indent=2, sort_keys=True)


def load_sig(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)
