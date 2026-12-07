# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [3.0.0] - 2026-12-07

Repositioned from an offensive scenario generator into a **detection & defense
framework** built around the operator↔defender loop, with authorization-grade
engagement controls. Supersedes the never-tagged 2.2.0 development version.

> **Honest scope.** The engagement controls below are a workflow and
> accountability discipline for *authorized* operators — not abuse prevention.
> Redtext is GPLv3 and runs locally, so they are strippable. See
> `docs/abuse-prevention.md`.

### ⚠ BREAKING
- **Generation is now gated on a valid Rules of Engagement** (#36). The
  offensive commands (`phishing`, `smishing`, `quishing`, `vishing`, `physical`,
  `recon`, `c2`, `full`, `phase`, `interactive`, `gophish push`) refuse to run
  without a valid RoE, supplied via `--roe <path>` or the `REDTEXT_ROE`
  environment variable. The gate also enforces an active **time window** and
  **vector scope**. Blue-team (`defense`) and read-only commands are not gated.
- **Relicensed to GPL-3.0-or-later**, with a CLA required for external
  contributions (ADR 0001).

### Added
- **Engagement lifecycle controls** (`redtext_generator/engagement/`):
  - **RoE capture** (#35): an authorization-grade engagement model — signatories
    *with stated authority*, in-scope/no-go boundary, time windows, abort path,
    data jurisdiction — with validation, JSON save/load, and authorization
    artifacts (authority letter, authorization-to-operate).
  - **Hash-chained evidence log** (#37): append-only, tamper-evident provenance.
    The CLI records a `generate` entry (run id, vector, content digest,
    engagement identity); `redtext-gen verify` checks chain integrity.
  - **Ed25519 RoE countersignature + trust store** (#42): optional `[crypto]`
    extra. `--require-countersignature` + `--trust-store` verify a client
    signature against out-of-band-pinned keys before generating, and record the
    verified signer in the evidence log. An `alg` field reserves a post-quantum
    slot (follow-on #47). ADR 0002.
  - **Data retention + destruction** (#38): a per-class `RetentionPolicy`
    embedded in the RoE (so the countersignature covers it); `redtext-gen
    destroy` removes data past retention — **dry-run by default** — and records a
    tamper-evident `destroy` entry. `docs/retention-and-destruction.md`.
- **First detection rule** (#7): a packaged Sigma rule for DGA NXDOMAIN bursts
  (ATT&CK T1568.002) under `redtext_generator/detections/` — a base NXDOMAIN
  match plus a Sigma `event_count` correlation, with full SigmaHQ-convention
  metadata and an honest tune-before-deploy scope.
- **Blue-team defense playbook** (`defense` command): telemetry to collect,
  detection controls to verify, known gaps, user-facing red flags, IR steps, and
  debrief talking points — mapped to the scenario's MITRE ATT&CK techniques;
  exports JSON/Markdown/HTML.
- Architecture decision records: **ADR 0001** (license) and **ADR 0002**
  (evidence log + countersignature). Public `ROADMAP.md`, `GOVERNANCE.md`,
  `CONTRIBUTING.md` (CLA), `CODE_OF_CONDUCT.md`, `SECURITY.md`, `CITATION.cff`.
- Automated PR review and a `@claude` assistant via GitHub Actions workflows.
- `ruff` linting with a CI lint job, and a `.pre-commit-config.yaml`.

### Changed
- **Repositioned** the project (README and docs) from an offensive generator to
  a detection/defense framework emphasizing the operator↔defender loop.
- The package version is single-sourced from `redtext_generator.__version__`
  (declared `dynamic` in `pyproject.toml`).

### Fixed
- Python 3.8 build compatibility: the license is declared with the classic table
  form plus a classifier instead of the PEP 639 SPDX string (which needs
  setuptools 77+, i.e. Python 3.9+).
- Exception chaining in the GoPhish client (`raise ... from`); removed dead local
  variables and unused imports flagged by `ruff`.
- Forced UTF-8 output so the CLI runs on legacy Windows consoles (cp1252).

## [2.1.0]

### Added
- Smishing, quishing (QR phishing), and full multi-vector scenarios.
- Interactive TUI mode and HTML/Markdown/JSON/report exports.
- GoPhish integration (template push, campaign creation, status).
- Localization: English, French, Spanish, German.
- MITRE ATT&CK integration: technique tagging, phase-based generation, and
  detection-gap analysis across all scenarios.
- `--url` flag for custom phishing URLs in quishing mode.

### Fixed
- Repaired `pyproject.toml` packaging metadata and shipped the full GPL-3.0 text.
- Forced UTF-8 output so the CLI runs on legacy Windows consoles (cp1252).

[Unreleased]: https://github.com/keuchnotkush/redtext-generator/compare/v3.0.0...HEAD
[3.0.0]: https://github.com/keuchnotkush/redtext-generator/releases/tag/v3.0.0
[2.1.0]: https://github.com/keuchnotkush/redtext-generator/releases/tag/v2.1.0
