"""The ``verify`` subcommand: walk a log and report chain integrity (#37).

A read-only audit command (no RoE gate, no generation): it verifies a
hash-chained evidence log and reports whether it is intact or where it broke,
with the exit code carrying the verdict for scripting.
"""

import json
from io import StringIO
from unittest.mock import patch

from redtext_generator.engagement.evidence import EvidenceLog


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


def _seed_log(path, n=3):
    log = EvidenceLog(path)
    for i in range(n):
        log.append(event="generate", run_id=f"r{i}", payload={"vector": "phishing"})
    return log


def test_verify_reports_intact_chain(tmp_path):
    log_path = tmp_path / "evidence.log"
    _seed_log(log_path, 3)
    code, out, _ = _run_cli(["redtext-gen", "--no-banner", "verify", str(log_path)])
    assert code in (0, None)
    assert "intact" in out.lower()
    assert "3" in out  # entry count surfaced


def test_verify_reports_tamper_and_fails(tmp_path):
    log_path = tmp_path / "evidence.log"
    _seed_log(log_path, 3)
    lines = log_path.read_text().splitlines()
    rec = json.loads(lines[1])
    rec["payload"]["vector"] = "vishing"
    lines[1] = json.dumps(rec)
    log_path.write_text("\n".join(lines) + "\n")
    code, out, err = _run_cli(["redtext-gen", "--no-banner", "verify", str(log_path)])
    assert code not in (0, None)
    combined = (out + err).lower()
    assert "tamper" in combined or "break" in combined
    assert "2" in (out + err)  # the broken entry's seq


def test_verify_missing_file_errors(tmp_path):
    code, out, err = _run_cli(
        ["redtext-gen", "--no-banner", "verify", str(tmp_path / "nope.log")]
    )
    assert code not in (0, None)
