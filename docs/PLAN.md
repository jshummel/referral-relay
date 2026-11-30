# Plan: `[DOB]` sentinel in the intake record (D44)

Goal: a redacted DOB shows `[DOB]` in the intake record (like `[PATIENT_NAME]`) and stops
generating a false "Missing information: patient.dob" warning on every referral.

Out of scope: V-1 (DOB↔age) end-to-end detection — under the redaction contract the true
DOB never reaches the validator, so seeded err_001/err_002 remain undetectable E2E
(documented, not fixed). No FHIR/publish behavior change beyond omitting birthDate when
only the sentinel is available.

Approach: mirror the existing D21/D25 name-sentinel pattern. `Patient.dob` becomes
`date | str | None`; `extract.py` backfills `"[DOB]"` whenever the redacted text contains
a DOB span and the model left the field null (deterministic code is the authority, D5);
the backfill also drops `missing_information` entries that the field now satisfies, so no
false alert and no phantom DOB row in the manual-fields form (FR-10.7). Consumers guard
on `isinstance(dob, date)`: V-1, the letter PDF frame, and the FHIR bundle. Referrals
whose source contains **no** DOB (e.g. inc_001) are unchanged: null + still listed
missing, so `incomplete/expected_missing.json` stays valid. Rejected alternatives:
UI-only display patch (stored record stays lying — rejected, record is the source of
truth and feeds FR-8.7), and restoring the DOB into the record before validation
(rejected — violates the FR-2 redaction contract; PHI stays token-only until the
FR-6.8 output boundary).

Files to touch:
- `src/referralrelay/schemas.py` — `Patient.dob: date | str | None`
- `src/referralrelay/extract.py` — sentinel backfill + satisfied-missing cleanup
- `src/referralrelay/validate.py` — V-1 skips non-`date` dob
- `src/referralrelay/letter.py` — PDF frame: sentinel passes through to span restore
- `src/referralrelay/fhir_bundle.py` — `birthDate` only for real dates
- `evals/eval_extraction.py` — D21 assertions: expect `"[DOB]"`, not missing
- `tests/test_extract.py`, `tests/test_validate.py`, `tests/test_fhir.py`,
  `tests/test_letter.py` — new sentinel tests first (test-first, rule 10), then
  update the ref_001 integration assertions
- `ReferralRelay_SPEC.md` — FR-3.5 gains the token clause (v1.7, no bump)
- `docs/DECISIONS.md` (D44), `docs/PROGRESS.md`

Risks / unknowns: Pydantic smart-union on `date | str` — `"1940-02-15"` must coerce to
date, `"[DOB]"` stays str (verified by a schema test). Drafter may now see the `[DOB]`
token in the record — the prompt already mandates token usage and FR-6.8 restores it;
no prompt bump.

Steps:
- [x] 1. Failing sentinel tests: extract backfill, satisfied-missing cleanup, V-1 skip,
      FHIR omit, letter frame restore, schema union coercion (verify: pytest new tests fail)
- [x] 2. Implement schema + extract backfill (verify: new extract/schema tests pass)
- [x] 3. Guard consumers (validate/letter/fhir) (verify: their tests pass)
- [x] 4. Update eval assertions + ref_001 integration test expectations (verify: grep, no stale `dob is None` assertions)
- [x] 5. Spec FR-3.5 clause, D44, PROGRESS entry (verify: read back)
- [x] 6. Full check: ruff + bandit + pytest (e2e deselected) (verify: all green)
- [x] 7. Live check: re-run err_003 or ref_001 via API/pipeline → record shows
      `[DOB]`, no missing entry (verify: sqlite record_json / GET /referrals)

Done when: live referral record shows `"dob": "[DOB]"` with no `patient.dob` in
`missing_information`, inc_001-style referrals still list it, and the full check passes.
