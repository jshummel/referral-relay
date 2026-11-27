# Plan: Phase 3 — test-first quality gate (V-1..V-6, redaction, QA-1..QA-3)

Goal: Add `tests/` containing failing tests for the six validators, the PHI redaction patterns +
residual rescan, and the three QA checks, driven by the committed seed-42 fixtures. Per spec §8.1,
each area's first commit contains the failing tests.

Out of scope: actual implementations of `validate`/`redact`/`qa` (Phases 4, 5, 7); ingestion (FR-1),
audit rows, SQLite, agents, KB, API, MCP, evals/. No `data/` changes — fixtures are read-only ground truth.

Approach: Tests load ground truth from `data/generated/` (seeded_errors, incomplete, referrals,
phi_labels, planted_letters + source_text.txt). Each area gets a minimal *stub* module in
`src/referralrelay/` with naive, deliberately incorrect baseline behavior (no issues, no redactions,
always pass), marked `STUB — replaced in Phase N`. This makes the tests fail on behavioral assertions
rather than ImportError, satisfying "tests exist and fail for the right reasons" (spec §9 Phase 3).
Alternatives rejected: (a) tests-only with ImportError failures — fails for the wrong reason
(implementation absent, not behavior wrong); (b) real implementations now — collapses Phases 4/5/7.
`referral_date` is an explicit parameter to `validate()` (V-1/V-4 need a reference date that
IntakeRecord lacks); tests parse the "Date: YYYY-MM-DD" line from each PDF. No schema change (D16).
Owner approved all three design decisions (stubs, FR-2.1-only gating, referral_date param) 2026-11-27.

Files to touch:
- `tests/conftest.py` — paths + fixture loaders (intake JSON → IntakeRecord, PDF text + referral date, planted letters, PHI labels)
- `tests/test_fixtures.py` — loaders work (passes in Phase 3)
- `tests/test_validate.py` — V-1..V-6 on seeded errors, exact missing_information on incomplete, no issues on 20 clean referrals, triage template table
- `tests/test_redact.py` — span detection + typed tokens on `phi_spans.json` (required types must be 100%; extended types reported), name context rule (FR-2.2), residual-rescan block via monkeypatched mask (FR-2.5)
- `tests/test_qa.py` — QA-1/QA-2 on the 4 planted letters (expected check per `expected_failures.json`, intake = ref_001), QA-3 on clean/missing/out-of-order sections, clean letter passes
- `src/referralrelay/validate.py` — STUB returning empty issues / no template (replaced Phase 5)
- `src/referralrelay/redact.py` — STUB returning text unchanged, blocked=False (replaced Phase 4)
- `src/referralrelay/qa.py` — STUB returning pass (replaced Phase 7)
- `src/referralrelay/schemas.py` — additive only: spec-defined `RedactedDoc` model (FR-2 output)

Risks / unknowns:
- Extended PHI label types (room_number, account_number, payer_id, group_number, insurance_number —
  17 of 53 spans) are outside FR-2.1's pattern list. Tests gate only FR-2.1 types + name context at
  100%; extended types are measured but not gating (eval target recall ≥ 0.95 is reported in Phase 9).
- V-1 age-vs-DOB: "within one year" measured at the referral date; clean fixtures pass, seeded
  err_001/err_002 differ by 6–5 years. Edge tolerance is an implementation detail (Phase 5).
- QA-1 "resolves to existing intake field path": defined as path exists on IntakeRecord with
  non-None value, or a `kb:` citation key prefix. Planted letters' Closing claim always has
  empty sources, so planted_003/004 also trip QA-1 — tests assert the *expected* check is among
  failures, not exclusivity.

Steps:
- [x] 1. `tests/conftest.py` + `tests/test_fixtures.py` — all fixture loaders work (verify: `pytest -q tests` → 6 fixture tests pass)
- [x] 2. `src/referralrelay/validate.py` STUB + `tests/test_validate.py` — commit `test(validate): failing tests for V-1..V-6, missing-info, triage` (9bbcdc7) (verify: failures are assertion failures naming expected issue codes, no errors)
- [x] 3. `src/referralrelay/redact.py` STUB + `tests/test_redact.py` — commit `test(redact): failing tests for PHI patterns, name context, rescan` (4c479c7) (verify: same — assertion failures, per-span)
- [x] 4. `src/referralrelay/qa.py` STUB + `tests/test_qa.py` — commit `test(qa): failing tests for QA-1..QA-3` (9401411) (verify: same)
- [x] 5. Full check: `ruff check src tests && bandit -r src -q` clean; `pytest -q tests` = 119 failed / 25 passed, 0 errors, every failure an AssertionError (verify: summary + grep, all assertion failures)
- [x] 6. Close out: tick this file, append `docs/PROGRESS.md`, add D16 (referral_date parameter) to `docs/DECISIONS.md`

Done when: all three test areas exist in their own first commits and fail on behavioral assertions
(wrong reasons excluded: no ImportError, no collection errors, no fixture errors); `ruff check src
tests` and `bandit -r src -q` pass; PROGRESS.md records Phase 3 complete and points to Phase 4.

**Result (2026-11-27): COMPLETE.** 119 failed / 25 passed, 0 errors — all failures behavioral.
Passed tests are fixture-load tests and negative controls (valid inputs, rescan-disabled, kb-key
resolution, section constant). Next: Phase 4 (FR-1 ingestion + FR-2 redaction + audit rows).
