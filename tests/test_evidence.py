"""Tests for the hash-chained, append-only evidence log (issue #37).

The evidence log is a tamper-evident provenance record: each entry carries the
hash of the previous entry, so any mutation, reorder, insertion, or deletion
breaks the chain and is caught by :meth:`EvidenceLog.verify`. It records *that*
an authorized generation happened (run id, event, digests) — not the generated
content itself (ADR 0002).

Stdlib only.
"""

import json

import pytest

from redtext_generator.engagement.evidence import (
    GENESIS_HASH,
    EvidenceLog,
    EvidenceTamperError,
    compute_entry_hash,
)

# ── Fixtures ───────────────────────────────────────────────────

def _log(tmp_path):
    return EvidenceLog(tmp_path / "evidence.log")


def _seed(log, n=3):
    """Append ``n`` generate entries and return them."""
    return [
        log.append(
            event="generate",
            run_id=f"run-{i}",
            payload={"vector": "email-phishing", "digest": f"sha256:{i:064d}"},
        )
        for i in range(n)
    ]


# ── Canonical hashing ──────────────────────────────────────────

def test_hash_is_order_independent_over_payload_keys():
    a = compute_entry_hash(1, "2026-12-03T00:00:00+00:00", "generate", "r1",
                           {"a": 1, "b": 2}, GENESIS_HASH)
    b = compute_entry_hash(1, "2026-12-03T00:00:00+00:00", "generate", "r1",
                           {"b": 2, "a": 1}, GENESIS_HASH)
    assert a == b


def test_hash_changes_when_any_field_changes():
    base = compute_entry_hash(1, "2026-12-03T00:00:00+00:00", "generate", "r1",
                             {"x": 1}, GENESIS_HASH)
    assert base != compute_entry_hash(2, "2026-12-03T00:00:00+00:00", "generate",
                                      "r1", {"x": 1}, GENESIS_HASH)
    assert base != compute_entry_hash(1, "2026-12-03T00:00:00+00:00", "generate",
                                      "r1", {"x": 2}, GENESIS_HASH)
    assert base != compute_entry_hash(1, "2026-12-03T00:00:00+00:00", "ABORT",
                                      "r1", {"x": 1}, GENESIS_HASH)


# ── Append / genesis ───────────────────────────────────────────

def test_first_entry_links_to_genesis(tmp_path):
    log = _log(tmp_path)
    e = log.append(event="generate", run_id="r1", payload={})
    assert e.seq == 1
    assert e.prev_hash == GENESIS_HASH


def test_entries_are_sequential_and_chained(tmp_path):
    log = _log(tmp_path)
    entries = _seed(log, 3)
    assert [e.seq for e in entries] == [1, 2, 3]
    assert entries[1].prev_hash == entries[0].entry_hash
    assert entries[2].prev_hash == entries[1].entry_hash


def test_append_persists_across_instances(tmp_path):
    path = tmp_path / "evidence.log"
    EvidenceLog(path).append(event="generate", run_id="r1", payload={})
    reopened = EvidenceLog(path)
    e = reopened.append(event="generate", run_id="r2", payload={})
    assert e.seq == 2
    assert len(reopened.entries()) == 2


def test_timestamp_is_recorded_iso_utc(tmp_path):
    log = _log(tmp_path)
    e = log.append(event="generate", run_id="r1", payload={})
    # round-trips as an aware ISO-8601 timestamp
    from datetime import datetime
    assert datetime.fromisoformat(e.timestamp).utcoffset() is not None


# ── Verify: clean chain ────────────────────────────────────────

def test_verify_passes_on_clean_chain(tmp_path):
    log = _log(tmp_path)
    _seed(log, 5)
    log.verify()  # must not raise
    assert log.is_intact() is True


def test_verify_passes_on_empty_log(tmp_path):
    log = _log(tmp_path)
    log.verify()
    assert log.is_intact() is True


# ── Verify: each tamper class is detected ──────────────────────

def _rewrite(path, lines):
    path.write_text("".join(ln if ln.endswith("\n") else ln + "\n" for ln in lines))


def test_detects_mutated_payload(tmp_path):
    path = tmp_path / "evidence.log"
    log = EvidenceLog(path)
    _seed(log, 3)
    lines = path.read_text().splitlines()
    rec = json.loads(lines[1])
    rec["payload"]["vector"] = "vishing"  # entry_hash left intact
    lines[1] = json.dumps(rec)
    _rewrite(path, lines)
    with pytest.raises(EvidenceTamperError) as exc:
        EvidenceLog(path).verify()
    assert exc.value.seq == 2


def test_detects_mutated_entry_hash(tmp_path):
    path = tmp_path / "evidence.log"
    log = EvidenceLog(path)
    _seed(log, 3)
    lines = path.read_text().splitlines()
    rec = json.loads(lines[1])
    rec["entry_hash"] = "f" * 64
    lines[1] = json.dumps(rec)
    _rewrite(path, lines)
    with pytest.raises(EvidenceTamperError):
        EvidenceLog(path).verify()


def test_detects_deleted_entry(tmp_path):
    path = tmp_path / "evidence.log"
    log = EvidenceLog(path)
    _seed(log, 3)
    lines = path.read_text().splitlines()
    del lines[1]  # drop the middle entry
    _rewrite(path, lines)
    with pytest.raises(EvidenceTamperError):
        EvidenceLog(path).verify()


def test_detects_reordered_entries(tmp_path):
    path = tmp_path / "evidence.log"
    log = EvidenceLog(path)
    _seed(log, 3)
    lines = path.read_text().splitlines()
    lines[0], lines[1] = lines[1], lines[0]
    _rewrite(path, lines)
    with pytest.raises(EvidenceTamperError):
        EvidenceLog(path).verify()


def test_detects_appended_forged_entry(tmp_path):
    path = tmp_path / "evidence.log"
    log = EvidenceLog(path)
    _seed(log, 2)
    lines = path.read_text().splitlines()
    forged = {
        "seq": 3,
        "timestamp": "2026-12-03T00:00:00+00:00",
        "event": "generate",
        "run_id": "forged",
        "payload": {},
        "prev_hash": "0" * 64,  # does not link to entry 2
        "entry_hash": "a" * 64,
    }
    lines.append(json.dumps(forged))
    _rewrite(path, lines)
    with pytest.raises(EvidenceTamperError) as exc:
        EvidenceLog(path).verify()
    assert exc.value.seq == 3
