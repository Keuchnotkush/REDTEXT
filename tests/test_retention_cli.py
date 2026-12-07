"""The ``destroy`` subcommand end to end (issue #38, Part B).

Dry-run by default (deletes nothing); with --execute it deletes data past the
RoE retention policy and, when an evidence log is given, records a tamper-
evident 'destroy' entry.
"""

import json
from datetime import datetime, timedelta, timezone
from io import StringIO
from unittest.mock import patch

from redtext_generator.engagement.evidence import EvidenceLog
from redtext_generator.engagement.roe import RetentionPolicy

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


def _days_ago(n):
    return (datetime.now(timezone.utc) - timedelta(days=n)).isoformat()


def _setup(tmp_path):
    roe = valid_roe()
    roe.retention = RetentionPolicy(
        evidence_log_days=365, target_pii_days=30, generated_artifacts_days=90,
        storage_location="encrypted volume", destruction_method="crypto-erase + unlink",
    )
    roe_path = tmp_path / "roe.json"
    roe.save(str(roe_path))

    old = tmp_path / "pii_old.json"
    old.write_text("click data")
    recent = tmp_path / "pii_new.json"
    recent.write_text("click data")

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"items": [
        {"path": str(old), "data_class": "target_pii", "created": _days_ago(40)},
        {"path": str(recent), "data_class": "target_pii", "created": _days_ago(5)},
    ]}))
    return roe_path, manifest, old, recent


def test_dry_run_deletes_nothing(tmp_path):
    roe_path, manifest, old, recent = _setup(tmp_path)
    code, out, _ = _run_cli([
        "redtext-gen", "--no-banner", "destroy",
        "--roe", str(roe_path), "--manifest", str(manifest),
    ])
    assert code in (0, None)
    assert "DRY RUN" in out
    assert old.exists() and recent.exists()  # nothing deleted


def test_execute_deletes_due_and_records(tmp_path):
    roe_path, manifest, old, recent = _setup(tmp_path)
    log_path = tmp_path / "evidence.log"
    code, out, _ = _run_cli([
        "redtext-gen", "--no-banner", "destroy",
        "--roe", str(roe_path), "--manifest", str(manifest),
        "--execute", "--evidence-log", str(log_path), "--run-id", "teardown-1",
    ])
    assert code in (0, None)
    assert not old.exists()       # past retention → deleted
    assert recent.exists()        # within retention → kept
    entry = EvidenceLog(log_path).entries()[-1]
    assert entry.event == "destroy"
    assert entry.payload["destroyed"][0]["path"] == str(old)


def test_roe_without_policy_is_refused(tmp_path):
    roe = valid_roe()  # no retention
    roe_path = tmp_path / "roe.json"
    roe.save(str(roe_path))
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"items": []}))
    code, _, err = _run_cli([
        "redtext-gen", "--no-banner", "destroy",
        "--roe", str(roe_path), "--manifest", str(manifest),
    ])
    assert code == 2
    assert "retention policy" in err.lower()
