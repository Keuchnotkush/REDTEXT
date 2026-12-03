"""Tests for the Ed25519 RoE countersignature and trust store (issue #42).

The countersignature lets a *client* sign the canonical RoE out-of-band; the
operator can then prove, against public keys pinned in a trust store, that the
engagement was authorized by someone other than themselves. Non-repudiation +
tamper-evidence, not prevention (ADR 0002).

The signature format carries an ``alg`` field so a post-quantum scheme (ML-DSA,
or a hybrid) can be added later without a format change; only ``ed25519`` is
implemented now.

Requires the optional ``[crypto]`` extra; skipped when absent.
"""

import pytest

pytest.importorskip("cryptography")

from redtext_generator.engagement import signing
from redtext_generator.engagement.signing import (
    SigningError,
    TrustStore,
    new_keypair,
    sign_roe,
    verify_sig,
)

from .roe_fixtures import valid_roe


def _store_with(key_id, public_key_b64, alg="ed25519"):
    ts = TrustStore()
    ts.add(key_id, public_key_b64, alg=alg)
    return ts


# ── Sign / verify round-trip ───────────────────────────────────

def test_sign_verify_roundtrip():
    roe = valid_roe()
    priv, pub = new_keypair()
    sig = sign_roe(roe, priv, key_id="client-dana")
    assert verify_sig(roe, sig, _store_with("client-dana", pub)) == "client-dana"


def test_signature_record_shape():
    roe = valid_roe()
    priv, _ = new_keypair()
    sig = sign_roe(roe, priv, key_id="client-dana")
    assert sig["alg"] == "ed25519"
    assert sig["key_id"] == "client-dana"
    assert sig["roe_digest"].startswith("sha256:")
    assert sig["signature"]  # non-empty base64


# ── Each rejection path ────────────────────────────────────────

def test_rejects_wrong_pinned_key():
    """Signer's key and the pinned key differ → signature does not verify."""
    roe = valid_roe()
    priv, _ = new_keypair()
    _, other_pub = new_keypair()
    sig = sign_roe(roe, priv, key_id="client-dana")
    with pytest.raises(SigningError):
        verify_sig(roe, sig, _store_with("client-dana", other_pub))


def test_rejects_tampered_roe():
    roe = valid_roe()
    priv, pub = new_keypair()
    sig = sign_roe(roe, priv, key_id="client-dana")
    roe.client_name = "Evil Corp"  # mutate after signing
    with pytest.raises(SigningError):
        verify_sig(roe, sig, _store_with("client-dana", pub))


def test_rejects_unpinned_signer():
    roe = valid_roe()
    priv, _ = new_keypair()
    sig = sign_roe(roe, priv, key_id="stranger")
    with pytest.raises(SigningError):
        verify_sig(roe, sig, TrustStore())  # nobody pinned


def test_rejects_unsupported_alg():
    """The agility field is honored: an unknown alg is refused, not misread."""
    roe = valid_roe()
    priv, pub = new_keypair()
    sig = sign_roe(roe, priv, key_id="client-dana")
    sig["alg"] = "ml-dsa-65"
    with pytest.raises(SigningError):
        verify_sig(roe, sig, _store_with("client-dana", pub, alg="ml-dsa-65"))


def test_rejects_pinned_alg_mismatch():
    roe = valid_roe()
    priv, pub = new_keypair()
    sig = sign_roe(roe, priv, key_id="client-dana")
    with pytest.raises(SigningError):
        verify_sig(roe, sig, _store_with("client-dana", pub, alg="ml-dsa-65"))


# ── Persistence ────────────────────────────────────────────────

def test_trust_store_roundtrip(tmp_path):
    _, pub = new_keypair()
    ts = TrustStore()
    ts.add("client-dana", pub)
    path = tmp_path / "trust.json"
    ts.save(path)
    loaded = TrustStore.load(path)
    assert loaded.public_key_b64("client-dana") == pub
    assert loaded.alg("client-dana") == "ed25519"


def test_sig_file_roundtrip(tmp_path):
    roe = valid_roe()
    priv, _ = new_keypair()
    sig = sign_roe(roe, priv, key_id="client-dana")
    path = tmp_path / "roe.json.sig"
    signing.save_sig(sig, path)
    assert signing.load_sig(path) == sig


def test_private_key_pem_roundtrip(tmp_path):
    """An operator/client can persist a key and sign with it later."""
    priv, pub = new_keypair()
    path = tmp_path / "client.pem"
    signing.save_private_key(priv, path)
    reloaded = signing.load_private_key(path)
    roe = valid_roe()
    sig = sign_roe(roe, reloaded, key_id="client-dana")
    assert verify_sig(roe, sig, _store_with("client-dana", pub)) == "client-dana"
