"""The CLI evidence hook: authorized generation records a provenance entry (#37).

After the RoE gate passes and a scenario is generated, the CLI appends a
``generate`` entry to a hash-chained evidence log — but only when the operator
has configured one (``--evidence-log`` or ``$REDTEXT_EVIDENCE_LOG``). The entry
carries the run id, the vector, a content *digest* (not the content), and the
engagement identity. See ADR 0002.
"""

import os
from io import StringIO
from unittest.mock import patch

from redtext_generator.engagement.evidence import EvidenceLog, content_digest

from .roe_fixtures import write_valid_roe


def _run_cli(argv, env=None):
    out, err = StringIO(), StringIO()
    code = None
    envpatch = patch.dict(os.environ, env or {}, clear=False)
    with patch("sys.argv", argv), patch("sys.stdout", out), patch("sys.stderr", err), envpatch:
        from redtext_generator.__main__ import main
        try:
            main()
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def test_authorized_generation_appends_one_entry(tmp_path):
    roe = write_valid_roe(tmp_path / "roe.json")
    log_path = tmp_path / "evidence.log"
    _run_cli([
        "redtext-gen", "--no-banner", "--no-disclaimer", "phishing",
        "--roe", roe, "--seed", "1",
        "--evidence-log", str(log_path), "--run-id", "run-abc",
    ])
    log = EvidenceLog(log_path)
    entries = log.entries()
    assert len(entries) == 1
    e = entries[0]
    assert e.event == "generate"
    assert e.run_id == "run-abc"
    assert e.payload["vector"] == "phishing"
    assert e.payload["client"] == "Acme Corp"
    assert e.payload["content_digest"].startswith("sha256:")
    log.verify()  # chain intact


def test_digest_matches_the_generated_scenario(tmp_path):
    """Two runs with the same seed produce the same content digest."""
    roe = write_valid_roe(tmp_path / "roe.json")
    log_path = tmp_path / "evidence.log"
    for rid in ("r1", "r2"):
        _run_cli([
            "redtext-gen", "--no-banner", "--no-disclaimer", "phishing",
            "--roe", roe, "--seed", "7",
            "--evidence-log", str(log_path), "--run-id", rid,
        ])
    d1, d2 = (e.payload["content_digest"] for e in EvidenceLog(log_path).entries())
    assert d1 == d2


def test_run_id_defaults_when_absent(tmp_path):
    roe = write_valid_roe(tmp_path / "roe.json")
    log_path = tmp_path / "evidence.log"
    _run_cli([
        "redtext-gen", "--no-banner", "--no-disclaimer", "smishing",
        "--roe", roe, "--seed", "1", "--evidence-log", str(log_path),
    ])
    e = EvidenceLog(log_path).entries()[0]
    assert e.run_id  # non-empty, auto-generated


def test_env_var_configures_the_log(tmp_path):
    roe = write_valid_roe(tmp_path / "roe.json")
    log_path = tmp_path / "evidence.log"
    _run_cli(
        ["redtext-gen", "--no-banner", "--no-disclaimer", "phishing",
         "--roe", roe, "--seed", "1"],
        env={"REDTEXT_EVIDENCE_LOG": str(log_path)},
    )
    assert len(EvidenceLog(log_path).entries()) == 1


def test_no_log_written_when_unconfigured(tmp_path, monkeypatch):
    monkeypatch.delenv("REDTEXT_EVIDENCE_LOG", raising=False)
    monkeypatch.chdir(tmp_path)
    roe = write_valid_roe(tmp_path / "roe.json")
    _run_cli([
        "redtext-gen", "--no-banner", "--no-disclaimer", "phishing",
        "--roe", roe, "--seed", "1",
    ])
    # No default log file materializes in the working directory.
    assert not (tmp_path / "redtext-evidence.log").exists()


def test_refused_generation_records_nothing(tmp_path):
    """No RoE → gate refuses → no evidence entry (nothing authorized happened)."""
    log_path = tmp_path / "evidence.log"
    code, _, _ = _run_cli([
        "redtext-gen", "--no-banner", "--no-disclaimer", "phishing",
        "--evidence-log", str(log_path),
    ])
    assert code == 2
    assert not log_path.exists()
