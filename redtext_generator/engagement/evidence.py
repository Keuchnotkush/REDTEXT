"""Hash-chained, append-only evidence log (issue #37, ADR 0002).

A tamper-evident provenance record. Each entry carries the SHA-256 hash of the
previous entry (``prev_hash``) and its own content hash (``entry_hash``), so the
whole log forms a chain anchored at a fixed genesis hash. Any mutation of a
recorded field, any reorder, insertion, or deletion breaks a link and is caught
by :meth:`EvidenceLog.verify`.

The log records *that* an authorized action happened — a run id, an event name,
and provenance such as content digests — **not** the generated content itself.
Keeping payloads to digests gives provenance without turning the log into
sensitive material (and without widening the retention/destruction surface of
issue #38).

**This is tamper-*evidence*, not tamper-*prevention*.** Redtext is GPLv3 and the
log lives on the operator's disk; an operator can discard the file or rebuild a
fresh consistent chain. What they cannot do is silently alter a *retained* log:
the break is detectable. See ``docs/abuse-prevention.md``.

Storage is one JSON object per line (JSON Lines), appended in order. Stdlib
only.
"""

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

# Fixed anchor the first real entry links back to. 64 hex zeros = the shape of a
# SHA-256 digest, so ``prev_hash`` is uniform across every entry.
GENESIS_HASH = "0" * 64


class EvidenceTamperError(Exception):
    """Raised by :meth:`EvidenceLog.verify` when the chain does not hold.

    ``seq`` is the sequence number of the entry at which the break was detected
    (``None`` only for a structural fault with no recoverable sequence).
    """

    def __init__(self, message, seq=None):
        super().__init__(message)
        self.seq = seq


@dataclass(frozen=True)
class EvidenceEntry:
    """One link in the chain. ``entry_hash`` covers every other field."""

    seq: int
    timestamp: str  # ISO-8601, timezone-aware (UTC)
    event: str
    run_id: str
    payload: dict
    prev_hash: str
    entry_hash: str

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(
            seq=data["seq"],
            timestamp=data["timestamp"],
            event=data["event"],
            run_id=data["run_id"],
            payload=data["payload"],
            prev_hash=data["prev_hash"],
            entry_hash=data["entry_hash"],
        )


def _canonical(obj):
    """Serialize ``obj`` to deterministic bytes for hashing.

    ``sort_keys`` makes the digest independent of key order; the tight
    separators keep it independent of incidental whitespace.
    """
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def content_digest(obj):
    """Return ``"sha256:<hex>"`` over the canonical form of ``obj``.

    Used to record *which* artifact was produced without storing the artifact
    itself: the digest is reproducible from identical content, so two runs that
    generate the same scenario yield the same digest, and any change to the
    content changes it.
    """
    return "sha256:" + hashlib.sha256(_canonical(obj)).hexdigest()


def compute_entry_hash(seq, timestamp, event, run_id, payload, prev_hash):
    """Return the SHA-256 hex digest over an entry's content fields.

    Every field except the digest itself is covered, so changing any one of
    them — including ``prev_hash``, which chains to the previous entry — yields
    a different hash.
    """
    material = {
        "seq": seq,
        "timestamp": timestamp,
        "event": event,
        "run_id": run_id,
        "payload": payload,
        "prev_hash": prev_hash,
    }
    return hashlib.sha256(_canonical(material)).hexdigest()


class EvidenceLog:
    """An append-only hash chain persisted as JSON Lines at ``path``."""

    def __init__(self, path):
        self.path = str(path)

    # ── Reading ────────────────────────────────────────────────

    def entries(self):
        """Return every entry on disk, in file order. Empty if no log yet."""
        if not os.path.exists(self.path):
            return []
        out = []
        with open(self.path, "r", encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(EvidenceEntry.from_dict(json.loads(line)))
                except (json.JSONDecodeError, KeyError, TypeError) as exc:
                    raise EvidenceTamperError(
                        f"evidence log line {lineno} is not a valid entry: {exc}"
                    ) from exc
        return out

    def _head(self):
        """Return ``(last_seq, last_entry_hash)`` for the chain's current tip."""
        entries = self.entries()
        if not entries:
            return 0, GENESIS_HASH
        tip = entries[-1]
        return tip.seq, tip.entry_hash

    # ── Writing ────────────────────────────────────────────────

    def append(self, event, run_id, payload, *, timestamp=None):
        """Append an entry chained to the current tip and return it.

        ``timestamp`` defaults to now in UTC. ``payload`` should carry
        provenance (e.g. content digests), never the generated content.
        """
        last_seq, prev_hash = self._head()
        seq = last_seq + 1
        if timestamp is None:
            timestamp = datetime.now(timezone.utc).isoformat()
        payload = dict(payload)
        entry_hash = compute_entry_hash(
            seq, timestamp, event, run_id, payload, prev_hash
        )
        entry = EvidenceEntry(
            seq=seq,
            timestamp=timestamp,
            event=event,
            run_id=run_id,
            payload=payload,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )
        line = json.dumps(entry.to_dict(), ensure_ascii=False)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        return entry

    # ── Verification ───────────────────────────────────────────

    def verify(self):
        """Walk the chain and raise :class:`EvidenceTamperError` on any break.

        Checks, for each entry in order: the sequence increments by one from 1;
        ``prev_hash`` equals the previous entry's ``entry_hash`` (genesis for the
        first); and the recomputed content hash equals the stored ``entry_hash``.
        Returns ``None`` on an intact (or empty) chain.
        """
        prev_hash = GENESIS_HASH
        expected_seq = 1
        for entry in self.entries():
            if entry.seq != expected_seq:
                raise EvidenceTamperError(
                    f"sequence break: expected entry {expected_seq}, "
                    f"found {entry.seq}",
                    seq=entry.seq,
                )
            if entry.prev_hash != prev_hash:
                raise EvidenceTamperError(
                    f"chain break at entry {entry.seq}: prev_hash does not link "
                    "to the previous entry",
                    seq=entry.seq,
                )
            recomputed = compute_entry_hash(
                entry.seq,
                entry.timestamp,
                entry.event,
                entry.run_id,
                entry.payload,
                entry.prev_hash,
            )
            if recomputed != entry.entry_hash:
                raise EvidenceTamperError(
                    f"content tamper at entry {entry.seq}: entry_hash does not "
                    "match the recorded fields",
                    seq=entry.seq,
                )
            prev_hash = entry.entry_hash
            expected_seq += 1

    def is_intact(self):
        """Return ``True`` if :meth:`verify` passes, ``False`` otherwise."""
        try:
            self.verify()
            return True
        except EvidenceTamperError:
            return False
