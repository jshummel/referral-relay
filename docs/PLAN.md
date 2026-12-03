# Plan: Fix FHIR referrals producing no letter (two independent bugs)

Goal: FHIR referrals (fhir_001, fhir_002) should progress to a drafted, QA-ready
letter like their PDF counterparts. Two independent defects block them; fix both.

Out of scope:
- No changes to `data/generated/` (read-only fixtures), `models/`, or `launch/`.
- No change to the validation rules themselves (V-4 DATE_ORDER is correct behavior;
  the bug is that FHIR text has no date for it to read).
- No change to the redaction or QA gates.

Bug summary (verified, model-free):
- **Bug B (deterministic, both FHIR referrals):** `_fhir_to_text()` (ingest.py) never
  emits a `Date:` line. `resolve_referral_date()` (pipeline.py, D16) then falls back to
  `date.today()`. V-4 compares `expected_admit_date` (in the past) against today ->
  error-severity `DATE_ORDER` -> drafting blocked -> no letter. fhir_001 is in your DB in
  exactly this state. The bundle *has* the date (`Composition.date = 2026-11-01`), it is
  just discarded. Recurrence of the LESSONS.md class: "a reference date that means the
  document's date must be parsed from the document, never defaulted to the wall clock."
- **Bug A (surface, fhir_002 crashed at extract):** `config.yaml` `llm.max_tokens` is dead
  — it is read nowhere in `src/`. `make_chat_model()` takes only url/model/timeout and both
  agents set `model_settings={"temperature": 0.0}`. So the model runs at the pydantic-ai
  "provider default" output limit and can truncate the (large) IntakeRecord tool call.
  The owner's `max_tokens: 2048 -> 8192` edit is currently inert; wiring it up makes it real.

Approach:
- Bug B: minimal — emit `Date: YYYY-MM-DD` from `Composition.date` into the mapped FHIR
  text, reusing the existing D16 text-parse path (`resolve_referral_date`). Rejected:
  threading a separate `date` field through `IngestedDoc`/pipeline — more invasive and
  duplicates the text mechanism that already works for PDFs.
- Bug A: wire `cfg["max_tokens"]` into each agent's `model_settings` (the pydantic-ai
  `ModelSettings.max_tokens` knob the error message itself names). Rejected: passing it via
  `OpenAIChatModel(..., settings=...)` — agents already centralize sampling in
  `model_settings`, and existing tests assert there.

Files to touch:
- `src/referralrelay/ingest.py` — `_fhir_to_text`: emit one `Date: YYYY-MM-DD` line from the
  first Composition's `date`.
- `src/referralrelay/extract.py` — `build_extractor_agent`: add `max_tokens` from config to
  `model_settings`.
- `src/referralrelay/letter.py` — `build_drafter_agent`: same.
- `tests/test_ingest.py` — new failing test (Bug B): FHIR mapped text contains the bundle's
  `Date:` line and `resolve_referral_date` returns it (not today).
- `tests/test_extract.py` — `test_temperature_is_zero` updated to also assert
  `model_settings["max_tokens"] == cfg["max_tokens"]` (failing first for Bug A).
- `tests/test_letter.py` — drafter config test updated the same way.
- `docs/PROGRESS.md` — append closeout. `docs/LESSONS.md` — one line (dead-config gotcha +
  FHIR date recurrence).

Risks / unknowns:
- Adding a `Date:` line to FHIR text: a referral date is not PHI, but I'll run
  `test_fhir_fixture_redacts_clean` to confirm redaction is unaffected.
- The extractor will now see a `Date:` line in FHIR text (identical to the PDF path) —
  expected harmless/beneficial; no prompt change.
- `max_tokens: 8192` is an output cap, not a target — no extra CPU cost, model still stops
  at EOS.
- Real-model FHIR runs are slow on this CPU box (LESSONS: 2-6 min each, load-dependent);
  run the live check once, report as measured, keep it out of the routine full check.

Steps:
- [x] 1. Failing test for Bug B in `tests/test_ingest.py`: assert FHIR mapped text has
      `Date: 2026-11-01` and `resolve_referral_date(ingest_file(fhir_001).text) ==
      date(2026,11,1)`. (verify: `pytest tests/test_ingest.py -q` -> new test FAILS)
- [x] 2. Implement Bug B in `_fhir_to_text`. (verify: `pytest tests/test_ingest.py -q` ->
      all pass, incl. existing deterministic + redacts-clean tests)
- [x] 3. Failing tests for Bug A: update `test_temperature_is_zero` (extract) and the
      drafter config test to assert `max_tokens == cfg["max_tokens"]`. (verify:
      `pytest tests/test_extract.py tests/test_letter.py -q` -> updated tests FAIL)
- [x] 4. Implement Bug A in `build_extractor_agent` + `build_drafter_agent`. (verify:
      same command -> pass)
- [x] 5. Deterministic V-4 regression: a test (or snippet) confirming `validate()` on
      fhir_001/fhir_002 intake records, with `referral_date` resolved from ingested text,
      produces NO `DATE_ORDER`. (verify: snippet prints no DATE_ORDER for both)
- [x] 6. Full check: `.venv/bin/ruff check src tests && .venv/bin/bandit -r src -q &&
      .venv/bin/python -m pytest -q tests` (deselect real-model e2e). (verify: all green)
- [x] 7. Live check (once, slow): run the real pipeline for fhir_001 + fhir_002 into a temp
      DB. (verify: both reach status `review` with a letter present + QA `pass`; no
      DATE_ORDER, no extract crash). Report measured latency + run variance.

Done when: fhir_001 and fhir_002 each produce a drafted letter (status `review`, letter
present, QA `pass`) with no `DATE_ORDER` and no extract token-limit crash; `max_tokens`
from config is demonstrably wired into both agents; and the full check passes.
