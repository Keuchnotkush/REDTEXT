"""Gate enforcement of the RoE countersignature, end to end (issue #42).

With ``--require-countersignature`` set, generation proceeds only when the RoE
carries a valid detached signature from a signer pinned in the trust store, and
the verified signer is recorded in the evidence entry. Without a valid
signature, generation is refused and nothing is produced (ADR 0002).

Requires the optional ``[crypto]`` extra; skipped when absent.
"""

from io import StringIO
from unittest.mock import patch

import pytest

pytest.importorskip("cryptography")

from redtext_generator.engagement.evidence import EvidenceLog
from redtext_generator.engagement.signing import (
    TrustStore,
    new_keypair,
    save_sig,
    sig_path_for,
    sign_roe,
)

from .roe_fixtures import valid_roe


def _run_cli(argv):
    out, err = StringIO(), StringIO()
    code = None
    with patch("sys.argv", argv), patch("sys.stdout", out), patch("sys.stderr", err):
        from redtext_generator.__main__ import main
        try:
            main()
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def _signed_engagement(tmp_path, key_id="client-dana"):
    """Write an RoE, its valid signature, and a trust store pinning the signer."""
    roe = valid_roe()
    roe_path = tmp_path / "roe.json"
    roe.save(str(roe_path))
    priv, pub = new_keypair()
    save_sig(sign_roe(roe, priv, key_id=key_id), sig_path_for(roe_path))
    trust_path = tmp_path / "trust.json"
    ts = TrustStore()
    ts.add(key_id, pub)
    ts.save(trust_path)
    return roe_path, trust_path, priv, pub


def test_valid_countersignature_allows_and_records_signer(tmp_path):
    roe_path, trust_path, _, _ = _signed_engagement(tmp_path)
    log_path = tmp_path / "evidence.log"
    code, _, _ = _run_cli([
        "redtext-gen", "--no-banner", "--no-disclaimer", "phishing",
        "--roe", str(roe_path), "--seed", "1",
        "--require-countersignature", "--trust-store", str(trust_path),
        "--evidence-log", str(log_path),
    ])
    assert code in (0, None)
    entry = EvidenceLog(log_path).entries()[0]
    assert entry.payload["countersigned_by"] == "client-dana"


def test_missing_signature_is_refused(tmp_path):
    roe = valid_roe()
    roe_path = tmp_path / "roe.json"
    roe.save(str(roe_path))
    _, pub = new_keypair()
    trust_path = tmp_path / "trust.json"
    ts = TrustStore()
    ts.add("client-dana", pub)
    ts.save(trust_path)
    log_path = tmp_path / "evidence.log"
    code, _, err = _run_cli([
        "redtext-gen", "--no-banner", "--no-disclaimer", "phishing",
        "--roe", str(roe_path), "--seed", "1",
        "--require-countersignature", "--trust-store", str(trust_path),
        "--evidence-log", str(log_path),
    ])
    assert code == 2
    assert not log_path.exists()  # nothing authorized → nothing recorded


def test_unpinned_signer_is_refused(tmp_path):
    roe_path, _, _, _ = _signed_engagement(tmp_path)
    empty_trust = tmp_path / "empty.json"
    TrustStore().save(empty_trust)
    code, _, _ = _run_cli([
        "redtext-gen", "--no-banner", "--no-disclaimer", "phishing",
        "--roe", str(roe_path), "--seed", "1",
        "--require-countersignature", "--trust-store", str(empty_trust),
    ])
    assert code == 2


def test_require_without_trust_store_is_refused(tmp_path):
    roe_path, _, _, _ = _signed_engagement(tmp_path)
    code, _, err = _run_cli([
        "redtext-gen", "--no-banner", "--no-disclaimer", "phishing",
        "--roe", str(roe_path), "--seed", "1", "--require-countersignature",
    ])
    assert code == 2
    assert "trust-store" in err.lower() or "trust store" in err.lower()


def test_not_required_skips_countersignature(tmp_path):
    """Default off: no signature needed, and no signer recorded."""
    roe = valid_roe()
    roe_path = tmp_path / "roe.json"
    roe.save(str(roe_path))
    log_path = tmp_path / "evidence.log"
    code, _, _ = _run_cli([
        "redtext-gen", "--no-banner", "--no-disclaimer", "phishing",
        "--roe", str(roe_path), "--seed", "1", "--evidence-log", str(log_path),
    ])
    assert code in (0, None)
    entry = EvidenceLog(log_path).entries()[0]
    assert entry.payload.get("countersigned_by") is None
