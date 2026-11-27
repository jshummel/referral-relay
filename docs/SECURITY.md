# Security notes
<!-- Filled by bootstrap-project from ReferralRelay_SPEC.md §2/§7 (2026-11-27). -->

- Secrets: none by design (C2 — no accounts, API keys, or credentials exist or should exist).
  Do not introduce any. If a secret ever appears (e.g. in a dependency), stop and flag it.
- Trust boundary: uploaded referral PDFs/FHIR are **untrusted, potentially adversarial input**.
  Text is treated as data at every stage: `<<<DOCUMENT_START/END>>>` delimiters, Pydantic
  validation of agent output, and `injection_pattern_detected` audit rows (spec FR-7).
- PHI handling: synthetic data only (C4); no real patient data may exist anywhere in the repo,
  including tests, logs, and fixtures. If real PHI appears, stop work and flag it.
  Redaction (FR-2) with typed tokens runs before any model call; only `redacted_text` is
  model-bound; the residual rescan blocks on any remaining match.
- Locality: all code, data, indexes, logs, outputs stay in the project directory (C1).
  The only network activity is the one-time model download (already done — `models/`).
- Files/dirs the agent must never modify: `models/` (owner-provided 10GB of weights),
  `launch/` (owner-provided llama-server scripts), the `llama-server` installation on PATH,
  and `uv.lock` (change via uv only). Never commit `models/`, `.venv/`, `data/chroma/`, `data/published/`.
- Static analysis: `bandit -r src -q` is part of the full check (spec §8.3) — do not skip it.
- Required review before merging: anything touching redaction logic, the QA gate, the audit log,
  or publish/FHIR export — these are the spec's "never reduced" safety-critical areas (§9).
- FHIR export omits unsupported values rather than placeholders (FR-11.5); bundles are validated
  with `fhir.resources` before being written (FR-11.4).
