# Conventions
<!-- Filled by bootstrap-project from ReferralRelay_SPEC.md v1.4 (2026-11-27), refreshed Phase 2.
     Only rules a linter can't enforce; grounded in spec + observed code. -->

## Naming
- Modules are lowercase single-responsibility files mirroring pipeline stages: `ingest.py`, `redact.py`, … (spec §7.4).
- Issue codes are `UPPER_SNAKE` (`DOB_AGE_MISMATCH`); issue codes are the stable contract used by tests and the review UI.
- KB citation keys: `kb:{doc_id}#{section}`. Redaction tokens: `[SSN]`, `[PATIENT_NAME]`, …

## File/module organization
- One Pydantic v2 type per boundary in `schemas.py`; every pipeline stage is a function in `pipeline.py` taking and returning a Pydantic model (spec §4).
- Versioned system prompts live in `src/referralrelay/prompts/` and are referenced by `prompt_version` in audit rows — never inline prompt strings in agent code.
- `ui/` talks to the REST API only; no direct DB access from the UI (FR-10.4).

## Error handling
- Reject unparseable input with a typed error; never recover silently (FR-1.6).
- Error-severity issues route to review; the pipeline halts only the affected referral (NFR-4).
- FHIR validation failure aborts publish and keeps the record in review (FR-11.4).

## Logging / auditing
- One audit row per model call, MCP tool call, and human decision — including `input_sha256`, `output_sha256`, `token_count`, `latency_ms`, `prompt_version` (FR-11.7).
- Residual-PHI and injection matches get specific audit rows (`residual_phi`, `injection_pattern_detected`).

## Typing / interfaces
- Typed outputs at every agent boundary; agent free-form text is discarded by Pydantic validation.
- Extraction is temperature 0; both temperatures are recorded in the audit log.

## Dependencies policy
- Only spec §7.1 stack; additions require explicit approval (C2/C3). Pin via `uv.lock`; never hand-edit it.

## Git: commits
- Conventional Commits (spec Appendix D): `type(scope): imperative summary`, ≤72 chars, no trailing period.
- Types: `feat, fix, docs, test, refactor, chore, eval`. Scopes: `ingest, redact, extract, validate, kb, letter, qa, api, mcp, review, publish, audit, data, ui, ci`.
- One logical change per commit; test-first commits precede the implementation they cover.

## Data generation
- Seed 42 everywhere; regeneration must be byte-identical. Every generated artifact carries `SYNTHETIC: true`.
- Regenerate, don't hand-edit: `data/generated/` is produced by `data/generators/` (`generate_all.py`, run from repo root).
- Determinism gotchas (observed in Phase 2): PDFs need a pinned `creation_date`/`mod_date` (fpdf2 stamps the clock); dicts must be built in a stable key order; no wall-clock or randomness outside the seeded RNG.

## Reporting
- Report measured values even when targets are missed; never adjust targets to fit results (NFR-5, §8.6).
- Label all results as synthetic-set in every report and presentation.
