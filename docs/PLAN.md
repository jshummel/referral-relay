# Plan: fix ref_004 letter bugs — "DOB: null" in body, patient-signed letterhead

Goal: the published `data/published/ref_004/letter.pdf` (and its stored letter
body) must not contain literal `null` for the DOB, and the letter must be
signed by the referring provider, never the patient.

Root causes (traced 2026-11-29 against `data/referralrelay.sqlite` + PDF):
1. **`DOB: null` in body.** The extractor only sees redacted text
   (`[DOB]`), so `patient.dob` is null in the record (by design, FR-2/FR-3,
   D21/D25). The draft_v3 prompt *requires* the Request section to name the
   patient "by name and date of birth" but never tells the drafter that
   missing/redacted fields may be null — so the 4B model writes the literal
   word `null`. `_restore_phi` (FR-6.8) only restores typed tokens, so "null"
   flows into the clean body and the PDF. QA-1..QA-3 don't catch it → pass.
   (The RE: block shows `DOB: 1940-08-21` correctly via the `_frame_value`
   placeholder path — that part already works.)
2. **Letter signed by the patient.** The `Referring provider:` line is a
   protected label (FR-2.2), so `Dr. Ida Wren, Cedar Hollow Clinic` was
   visible to the extractor, but the model left `referral.referring_provider`
   null (no deterministic backfill exists, unlike `patient.name`).
   `_render_pro` then fell back to `_last_original(spans, "[PATIENT_NAME]")`,
   and ref_004's source has exactly one name span — the patient — so the
   patient's name landed in the letterhead and signature.

Scope: deterministic code fixes + one QA check + one prompt version. The
stored record legitimately keeps `dob: null` (redaction contract) — no change
there. Only ref_004 is re-run (owner instruction: no full e2e pass).

Out of scope: re-publishing ref_002 (stale, owner-run); regenerating
`data/generated/`; spec changes (QA check is folded into the gate's existing
checks as a body-level trace failure; prompt gets a new version draft_v4).

Changes:
- `src/referralrelay/extract.py` — deterministic backfill (D5 pattern, same as
  the `[PATIENT_NAME]` backfill): if redacted text has a `Referring provider:`
  line and `referral.referring_provider` is null/empty, take the line's value
  (the line is protected, so it is never masked).
- `src/referralrelay/letter.py` `_render_pro` — never sign with the patient:
  if the recovered provider equals the patient's name (case-insensitive),
  fall back to the generic "ReferralRelay".
- `src/referralrelay/qa.py` — deterministic body check: literal `null` /
  `None` in `body_markdown` → QAFailure (check="QA-1", target="body") so the
  one revision round can fix it; the stored body is QA'd pre-cleaning.
- `src/referralrelay/prompts/draft_v4.md` + `llm.PROMPT_VERSIONS` — drafter
  rule: redacted/missing record fields may be null or typed tokens; use the
  token (e.g. `[DOB]`) or omit the fact — never write "null"/"None".
- Tests (test-first): `tests/test_extract.py` (backfill, monkeypatched
  run_agent), `tests/test_qa.py` (null literal fails, clean body still
  passes), `tests/test_letter.py` (patient-name provider guard).
- Re-run ref_004 only: pipeline (`data/generated/referrals/ref_004.pdf`)
  against the live local servers, approve + publish, replace
  `data/published/ref_004/` (records-table row for the republish deleted
  first, one-off).

Steps:
- [ ] 1. Add failing tests (verify: new tests fail against current code)
- [ ] 2. Implement extract backfill + letter guard + QA check (verify: new
  tests pass; existing `tests/test_extract.py test_qa.py test_letter.py
  test_pipeline.py test_publish.py` still pass — targeted, no full suite)
- [ ] 3. Add draft_v4 prompt + bump PROMPT_VERSIONS
  (verify: `grep -n draft_v4 src/referralrelay/llm.py`)
- [ ] 4. Re-run ref_004 pipeline + publish; verify PDF: no "null", DOB
  present in RE: block, signed "Dr. Ida Wren..." (verify: `pdftotext
  data/published/ref_004/letter.pdf`)
- [ ] 5. Closeout: PROGRESS.md + DECISIONS.md (D40), AGENT_LOG if any
  test-first failure

Done when: ref_004's letter.pdf has no "null", DOB 1940-08-21, provider
signature; targeted tests pass. No commit/push until owner checks the PDF.
