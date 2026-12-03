# 2. Evidence log (hash-chained) + client countersignature of the RoE

- **Status:** Accepted (design) — implementation tracked in #37 (+ a countersignature sub-issue)
- **Date:** 2026-12-01
- **Deciders:** project maintainer
- **Related:** #36 (RoE authorization gate), #37 (hash-chained evidence log, task 1a.3),
  #38 (retention/destruction, task 1a.4), ADR 0001 (GPLv3, zero-dependency core)

## Context

The #36 gate refuses generation without a valid, in-window, in-scope RoE. We
were honest in `docs/abuse-prevention.md` that this is a **workflow control, not
abuse prevention**: Redtext is GPLv3 and runs locally, so every check is
strippable and the time window is read from a clock the operator controls.

Two residual weaknesses remain after #36, and #37 is the place to address them:

1. **Fabrication by the operator acting alone.** Nothing stops an operator from
   authoring a plausible RoE themselves — the "signatory" and their "authority"
   are just strings they typed.
2. **No provenance.** There is no durable, tamper-evident record of *what* was
   generated, *when*, and *under which authorization*.

You cannot *prevent* either in strippable client-side OSS. You **can** make both
**non-repudiable and tamper-evident**, which is the enforcement model that
survives GPLv3. This ADR folds a **client countersignature of the RoE** into the
evidence-log design so the two land as one coherent provenance story.

## Decision

### 1. Hash-chained, append-only evidence log (the #37 core — stdlib only)

- A per-engagement **append-only JSONL** file. Entry 0 is a genesis record; each
  subsequent entry carries `prev_hash` = the previous entry's `entry_hash`.
- `entry_hash = H(prev_hash_bytes || canonical(entry_core))`, where `H` is
  SHA-256, `canonical()` is deterministic JSON (sorted keys, UTF-8, no
  whitespace), and `entry_core` excludes the hash field itself.
- **Chain verification** recomputes every hash from genesis; any edit, deletion,
  or reordering breaks the chain at the point of tampering. TDD targets the
  tamper cases (mutated payload, dropped entry, spliced entry, swapped order).
- Each **authorized** generation appends one entry:

  | field | meaning |
  |---|---|
  | `seq`, `run_id` | position; `run_id` is a uuid4 per process (one interactive session = one run, many entries) |
  | `ts` | local wall-clock ISO-8601; **plus** `trusted_ts` when available (§3) |
  | `event` | `generate` (reserved: `refuse`, `roe_loaded`) |
  | `vector`, `params` | scenario vector + generation parameters (industry, urgency, seed, …) |
  | `artifact_digest` | SHA-256 of the generated output — **not** the output itself |
  | `roe_digest` | SHA-256 of the canonical RoE that authorized this entry |
  | `countersig` | signer key-id + signature digest when the RoE is countersigned (§2), else null |
  | `prev_hash`, `entry_hash` | the chain links |

  The log stores **digests and metadata, not the raw offensive artifact or any
  target PII** — those are governed by retention/destruction (#38). This keeps
  the provenance record itself safe to retain and share.

- The gate is the hook: after `load_authorized_roe` passes and output is
  produced, append the entry. Logging is best-effort-durable; a write failure
  surfaces loudly (the point of the log is defeated if it silently no-ops).

### 2. Client countersignature of the RoE (optional extra — `[crypto]`)

- The **authorizing party** (not the operator) signs the canonical RoE with an
  **Ed25519** private key. The detached signature lives beside the RoE
  (`<roe>.sig`) and names the signer key-id.
- Approved public keys are **pinned in a trust store supplied out-of-band by the
  client** (`--trust-store <file>` / policy), not derived from the RoE itself.
- Verification uses the optional `[crypto]` extra (`cryptography`); the **core
  stays stdlib-only and zero-dependency** (ADR 0001). Without the extra, the
  feature is simply unavailable, not silently skipped.
- **Gate policy:** a `require_countersignature` switch (default **off** for
  solo/lab use, **recommended on** for real engagements). When on, the gate
  verifies the detached signature against the pinned keys **before** allowing
  generation, and records the verified signer in the evidence entry.

### 3. Trusted timestamp (optional, same extra)

- When configured, obtain an **RFC 3161** timestamp token over the entry (or the
  RoE signature) from a Time-Stamping Authority and store it as `trusted_ts`.
- Absence is tolerated (offline/air-gapped engagements); presence upgrades the
  time claim from "the operator's clock said so" to a verifiable, non-repudiable
  proof an auditor can check.

## Rationale

- **Prevention is off the table; aim for non-repudiation + tamper-evidence.**
  A hash chain makes post-hoc edits/backdating detectable. A client signature
  the operator cannot forge (without the client's private key) means an operator
  **acting alone can no longer manufacture authorization** — the single biggest
  step up from "typed-in strings."
- **The trust anchor must not be the operator.** Pinning approved keys
  out-of-band is what gives the signature meaning; an operator-controlled key
  list would be self-authorization. Even then the operator controls local files,
  so the honest value is *an auditor/client can verify authenticity*, not that
  the tool refuses an attacker.
- **Optional extras preserve the zero-dependency core.** Asymmetric crypto and
  TSA calls are real dependencies and network; gating them behind `[crypto]`
  keeps the stdlib-only promise for everyone who doesn't opt in — the same
  pattern as the planned `[pdf]`/`[validate]` extras.
- **Digests-not-content keeps the log clean.** Provenance needs proof *that*
  something was generated, not a second copy of the offensive artifact; storing
  digests avoids turning the evidence log into sensitive content and keeps #38's
  destruction scope narrow.

## Consequences

- New stdlib module `engagement/evidence.py` (log append + chain verify +
  canonical hashing) and an optional `engagement/signing.py` (Ed25519
  sign/verify, trust-store pinning, RFC 3161). New `[crypto]` extra in
  `pyproject.toml`. Gate gains `--trust-store` and the `require_countersignature`
  policy; a `verify` CLI subcommand checks a log's chain (and signatures when
  present).
- **Honest limits (stated, not hidden):**
  - The operator controls every local file: they can delete the log, run a
    stripped fork, or disable `require_countersignature`. This is
    **detection/attribution, not prevention.**
  - The signature is only as trustworthy as the **out-of-band key exchange** and
    the client's key hygiene.
  - The §1 window gate still reads the local clock; only entries carrying a
    `trusted_ts` have a defensible time. Backdating the *log* is caught by the
    chain; backdating the *clock at generation time* is only caught if a trusted
    timestamp was taken.
  - Key management is a real burden pushed onto the client; `require_counter-
    signature` must stay optional so the tool is still usable without it.

## Alternatives considered

- **Server-side authorization/issuance (actual prevention):** rejected — it only
  governs a hosted service; the GPLv3 generator still runs locally with no
  server, and a SaaS lane is explicitly parked (ADR 0001). Prevention we can't
  actually deliver for the tool.
- **Symmetric HMAC with a shared secret instead of a signature:** rejected — a
  shared secret the operator holds lets the operator forge authorization; it
  proves nothing to an auditor.
- **GPG/PGP or `ssh-keygen -Y sign/verify`:** Ed25519 via `cryptography` chosen
  for a small, dependency-contained verifier. `ssh-keygen -Y` is a reasonable
  **operator-friendly alternative** (reuses existing SSH keys, no Python crypto
  dep) and may be offered as a second supported signer; full PGP is rejected as
  heavyweight.
- **Storing full generated artifacts in the log:** rejected — turns the
  provenance record into sensitive content and widens #38's destruction surface;
  digests give provenance without the payload.
- **Merkle tree over a linear chain:** rejected for now — the append-only linear
  chain meets the requirement; a tree buys efficient inclusion proofs we don't
  yet need.

## Implementation outline (TDD)

1. `engagement/evidence.py` — canonical hashing, `EvidenceLog.append()` /
   `.verify()`, genesis handling. Tests first: chain verifies clean; each tamper
   class is detected.
2. Gate hook — append a `generate` entry after authorized generation; `run_id`
   plumbed through the CLI.
3. `verify` subcommand — walk + report a log's chain integrity.
4. `engagement/signing.py` behind `[crypto]` — Ed25519 sign/verify, trust-store
   pinning; gate `require_countersignature` + `--trust-store`; record signer in
   the entry. (Recommend a dedicated sub-issue so #37's stdlib core stays
   shippable on its own.)
5. Optional RFC 3161 `trusted_ts` capture + verification under the same extra.
