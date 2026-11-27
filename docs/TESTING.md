# Testing
<!-- Filled by bootstrap-project from ReferralRelay_SPEC.md §8 (2026-11-27), refreshed Phase 2. -->

- Framework and how to run: `pytest`; full run `pytest -q tests` — `tests/` not created yet (Phase 3).
  Single test: `pytest tests/<file>::<test_name>`.
- Layout and naming: `tests/` with unit + integration tests (spec §8.2). Coverage is not measured (§8.2).
- **Test-first areas (spec §8.1):** validators V-1..V-6, redaction patterns + residual rescan,
  and QA checks QA-1..QA-3. The first commit in each area adds failing tests; the implementation
  commit follows. Agent-caused test-first failures go to `AGENT_LOG.md`.
- Fixtures/factories: committed synthetic data in `data/generated/` (seed 42, spec §7.5):
  20 referral PDFs, 4 incomplete, 8 seeded-error, 2 image-only, 2 FHIR bundles, 53 PHI spans
  (20 snippets; spec target "~60"), 4 KB docs + 20 gold queries, 4 planted-claim letters, 2
  injection referrals. Ground truth travels with each dataset.
- What to mock vs not: model-backed stages (extract, draft) require the local servers; deterministic
  stages (redact, validate, QA, publish) are tested directly against fixtures.
- Integration/e2e requirements: both `llama-server` instances must be up (chat :1234, embedding
  :8081) via the owner scripts in `launch/`. ChromaDB collection and `data/referralrelay.sqlite`
  are local; no external services (C1/C2).
- System verification (spec §8.4), all must pass before "ready for review": (1) chat returns valid
  schema-conforming JSON; (2) embeddings are 768-dim, finite, unit-normalized; (3) end-to-end on 3
  fixed referrals (PDF, FHIR, planted-error letter); (4) REST endpoints return expected codes;
  (5) MCP server starts and both read-only tools respond.
- Evaluation: `evals/` harness writes `evals/report.json` with measured values incl. misses
  (targets in spec §8.5; never adjusted to fit results, §8.6).
- CI: `.github/workflows/ci.yml` per spec runs `ruff check src tests` → `bandit -r src -q` →
  `pytest -q tests` — **not yet created**; CI setup is a later phase, not yet in the repo.
- Known flaky tests and why: none yet.
