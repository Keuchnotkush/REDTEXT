# Data retention and destruction

This document states how long Redtext engagement data is kept, where, and how it
is destroyed, and describes the helper that enforces it. It exists because data
handling is one of the first questions a client CISO asks, and because holding
target PII longer than necessary is a liability, not an asset.

> **Scope and honesty.** Like the rest of the engagement controls, this is a
> *workflow and accountability* discipline, not a technical guarantee. Redtext is
> GPLv3 and runs on the operator's machine; nothing here prevents a determined
> operator from copying data elsewhere or skipping destruction. What it does is
> make the policy explicit, bind it to the client's countersignature, and leave a
> tamper-evident record that destruction happened. See
> [`abuse-prevention.md`](abuse-prevention.md) and
> [ADR 0002](adr/0002-evidence-log-and-countersignature.md).

## The policy lives on the RoE

Retention is a `RetentionPolicy` embedded in the Rules of Engagement
(`redtext_generator.engagement.roe.RetentionPolicy`). Because it is part of the
RoE, the client's Ed25519 countersignature (issue #42) also covers the retention
terms — the client signs *what you will keep and for how long*, not just the
authorization to test.

It is optional and backward-compatible: an RoE written before this feature loads
and validates unchanged.

### Classes of data

| Data class             | What it covers                                              |
| ---------------------- | ----------------------------------------------------------- |
| `evidence_log`         | The hash-chained evidence log (issue #37).                  |
| `target_pii`           | Captured target personal data, **including GoPhish click/submission data**. |
| `generated_artifacts`  | Generated scenarios and exports (JSON/Markdown/HTML/report). |

Each has an independent retention period in **days**. A period of `0` means
destroy at engagement close. `storage_location` and `destruction_method` are
recorded as stated commitments.

Typical starting point (set per engagement, not a default): target PII kept only
as long as the client needs it for remediation (often 30 days), generated
artifacts for the reporting window (e.g. 90 days), and the evidence log for the
longer audit/liability window (e.g. 365 days or per contract).

## Destruction

The helper is `redtext_generator.engagement.retention` and the CLI command is
`redtext-gen destroy`.

```
redtext-gen destroy --roe engagement.json --manifest data.json \
    [--execute] [--evidence-log evidence.log] [--run-id teardown-1]
```

The **manifest** is an explicit list of data items the operator supplies — the
helper never scans the disk or guesses which files hold engagement data:

```json
{
  "items": [
    {"path": "out/pii_clicks.json", "data_class": "target_pii",      "created": "2026-10-01T09:00:00+00:00"},
    {"path": "out/scenario.html",   "data_class": "generated_artifacts", "created": "2026-10-01T09:00:00+00:00"}
  ]
}
```

### Dry-run by default

Destruction is irreversible, so `destroy` **deletes nothing** unless `--execute`
is given. Without it, the command lists exactly what is past retention and would
be removed. Always dry-run first.

### Tamper-evident record

With `--execute` and `--evidence-log`, the helper hashes each file **before**
unlinking it and appends a single `destroy` entry to the hash-chained evidence
log, recording each path, its SHA-256 digest, size, and the stated method. The
proof that data was destroyed is therefore itself tamper-evident, and
`redtext-gen verify` will detect any later alteration of that record.

### What "destruction" does and does not guarantee

The helper calls `os.remove` (unlink) and records the policy's
`destruction_method`. **Unlink is not erasure.** On SSDs, copy-on-write, or
journaling filesystems the underlying bytes can survive after a file is unlinked.
Overwriting in place was deliberately **not** implemented, because on modern
storage it does not reliably erase and would imply a guarantee this tool cannot
make.

The real guarantee is **crypto-erase at the storage layer**: keep engagement
data on an encrypted volume (or per-engagement encrypted container) and destroy
the key at teardown. Set `storage_location` and `destruction_method` to reflect
that, and treat `destroy` as the step that removes the file references and
records the event — not as a secure-wipe tool.
