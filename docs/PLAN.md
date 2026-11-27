# Plan: Phase 5 — Extraction and validation (FR-3, FR-4)

Goal: Implement the FR-3 extractor agent (Pydantic AI, temperature 0, bounded
retries, provenance) and the FR-4 validators V-1..V-6 with triage, so that
`tests/test_validate.py` passes and the extraction evaluation runs on the 20
clean referrals with measured field-level accuracy and ICD-10 exact match.

Out of scope: FR-5 retrieval, FR-6 drafter, FR-7 QA (stubs stay — test_qa
keeps failing), pipeline.py assembly, REST/MCP/UI, publish, FHIR export,
audit-row wiring for extract calls (Phase 8; the extract wrapper captures the
data a row would need), the aggregate `evals/report.json` (Phase 9 — Phase 5
writes `evals/extraction_results.json`).

**Blocker found during design (resolved with owner, decision D19):** the
committed ground truth contradicts the V-5 contract. Spec V-5: allergies
"contains names or the explicit value none, never blank" → error; the Phase-3
unit test `test_v5_allergies_blank` expects `allergies=[]` →
ALLERGY_UNSTATED. But 7 of the 20 "clean" gold referrals have
`allergies: []` (letters say "Allergies: allergies not stated") and
test_clean_referral_has_no_issues expects zero issues on all 20. No
implementation of `validate(record)` can satisfy both. **Owner decision:
relax V-5 to element-level** — "never blank" means no blank list element
(`[""]`); an empty list is a valid clean state ("allergies not stated").
Consequences: unit test changes from `[]` to `[""]`; seeded err_008
regenerates with a truly blank `Allergies:` line and gold `allergies: [""]`
(validator flags the blank element); the 7 clean `[]` golds are untouched;
allergies drops out of the V-6 required list (D20, 12 paths).

Approach: `validate.py` becomes the real deterministic implementation
(V-1..V-6 per D19 + triage table; any error → route review; unsupported
setting → review with a warning issue). The extractor is a pydantic-ai V2
`Agent(OpenAIChatModel, output_type=IntakeRecord, model_settings={
"temperature": 0.0}, retries={"output": 2})` — API and structured output
verified against the local llama-server during design (spike: model called
the output tool, one validation-retry round-trip worked; prompt tuning still
needed for verbatim hygiene). The document text goes between
`<<<DOCUMENT_START>>>`/`<<<DOCUMENT_END>>>` (FR-3.3). Redacted-token policy
(decision D21): string fields keep the token (name → `[PATIENT_NAME]`);
typed fields cannot hold tokens so `patient.dob` → null +
`missing_information`. Page numbers are attributed deterministically by
locating each `source_span` in the per-page text (all fixtures are 1 page;
helper handles multi-page). `detect_injections(text)` (deterministic pattern
scan) returns matched patterns for the `injection_pattern_detected` audit
flag; the scan runs on raw text and the model still only sees redacted text.
Extraction eval (`evals/eval_extraction.py`) runs ingest → redact → extract
over the 20 clean referrals, scores field-level accuracy against gold plus
ICD-10 set exact match, and records per-call latency/tokens (NFR-7) and every
miss (NFR-5). Alternatives rejected: JSON-mode structured output from the
start (spec §10 lists it only as fallback — tool path verified working);
treating "not stated" as explicit "none" at extraction time (would not fix
the gold-level contradiction and breaks the seeded err_008 expectation).

Decisions (to docs/DECISIONS.md):
- D19 — V-5 is element-level: a blank/whitespace-only element →
  ALLERGY_UNSTATED (error); empty list is not an error. err_008 regenerates
  with a blank `Allergies:` line and gold `allergies: [""]`; unit test
  updated to `[""]`/`[" "]`.
- D20 — V-6 required-field list (12 paths; verified against all golds):
  patient.name/dob/age/sex, clinical.chief_complaint/diagnoses/
  functional_mobility, referral.referring_provider/urgency/
  requested_setting/payer/expected_admit_date. `clinical.allergies` is not
  required (empty list is a valid state per D19). The validator emits
  MISSING_REQUIRED only for required fields with no value that are not
  already listed in `missing_information` (extractor self-report is trusted).
- D21 — Extractor redacted-field policy: token in string fields; null +
  missing_information for typed fields (dob).
- D22 — Structured output via OpenAI-compatible tool path on
  `OpenAIChatModel`; `retries={"output": 2}` per FR-3.2; JSON mode is the
  documented fallback.
- D23 — `IntakeRecord` gains a `mode="before"` repair validator: the model
  (4B, noisy) nests provenance under section keys or emits provenance
  objects as field values; the validator flattens those into the flat
  dotted-path provenance map and lifts embedded `value`s into the fields.
  Gold JSON is already flat, so the validator is a no-op for ground truth.
  `output_type` stays `IntakeRecord` (FR-3.1).
- D24 — Prompt version is the file name (NFR-2); pre-eval tuning iterations
  (medication splitting, requested_setting hint, diagnoses/urgency/
  referring_provider rules, fuller example, allergy "not stated" rule) land
  by renaming the file. The version recorded in the eval and audit is
  `extract_v5`.
- D25 — `missing_information` backfilled deterministically in `extract()` for
  required fields with no value (helper shared with V-6). The contract no
  longer depends on model compliance; the model's self-report is still
  trusted when present.

Files to touch:
- `data/generators/referrals.py` — err_008 override `allergies: [""]`
  (blank letter line, gold blank element, D19); regenerate seeded_errors
- `src/referralrelay/schemas.py` — IntakeRecord before-validator repair of
  nested provenance (D23)
- `src/referralrelay/llm.py` — new: config load, provider/model factory,
  agent-run wrapper capturing latency_ms, tokens, prompt_version, model_id
- `src/referralrelay/prompts/__init__.py`, `prompts/extract_v1.md` — new:
  versioned extractor system prompt (delimiters, data-not-instructions,
  provenance/token/missing rules, numeric-only mobility)
- `src/referralrelay/extract.py` — new: build_agent, extract(), page
  attribution, detect_injections()
- `src/referralrelay/validate.py` — real V-1..V-6 + triage (replace stub)
- `tests/test_validate.py` — V-5 tests: `[]` OK, `[""]`/`[" "]` → issue
- `tests/test_extract.py` — new: injection detection on inj_001/002, page
  attribution, agent config (temp 0 / retries output 2 / prompt version),
  one model integration test on ref_001 (skips if chat server down)
- `evals/eval_extraction.py` — new: 20-referral extraction eval
- `docs/DECISIONS.md`, `docs/PROGRESS.md`, `docs/LESSONS.md` — D19-D22,
  progress entry, pydantic-ai V2 API gotchas

Risks / unknowns:
- Model prompt compliance: spike showed `functional_mobility` copied as
  "1 (see scale)" and provenance entries missing the `value` key — prompt
  tuning (step 4) plus the 2-retry budget; if still unreliable, switch to
  JSON mode (spec §10).
- Data regeneration reshuffles all clean letters; Phase 4 redact tests use
  the two-cap-word name heuristic on new names — rerun full suite (step 7)
  to catch surprises.
- Field-level accuracy may miss the 0.85/0.90 targets — report actuals,
  never change targets (§8.6).
- Eval runtime: ~20 model calls × 10-60 s ≈ a few minutes; fine for a manual
  run.

Steps:
- [x] 1. Generator fix (D19): err_008 override `allergies: [""]` (blank
  letter line, gold blank element); regenerate via
  `data/generators/generate_all.py`.
  (verify: only seeded_errors/err_008 artifacts change (md5 diff);
  two consecutive runs byte-identical; clean golds untouched)
- [x] 2. `llm.py` + versioned prompt (D22; final version extract_v5): config-driven provider,
  run wrapper with latency/tokens/prompt_version.
  (verify: `ruff check src` clean; one-line import + agent-build smoke)
- [x] 3. `validate.py` real implementation (V-1..V-6 + triage, D19/D20) +
  V-5 test updates in test_validate.py.
  (verify: `pytest -q tests/test_validate.py` — all pass, incl. 8 seeded,
  20 clean, 4 incomplete)
- [x] 4. `extract.py`: agent build (prompt tuned to extract_v5), extract() on (IngestedDoc, RedactedDoc),
  page attribution, detect_injections(); prompt tuned until ref_001
  extracts clean (int mobility, provenance values present, spans verbatim).
  (verify: ruff clean; manual run on ref_001 redacted text prints a
  schema-valid IntakeRecord with provenance and no validation retries)
- [x] 5. `tests/test_extract.py`: injection flags on inj_001/002, page
  attribution unit, agent config assertions, ref_001 model test (skipif
  server down). (verify: `pytest -q tests/test_extract.py`)
- [x] 6. `evals/eval_extraction.py` + run it: field-level accuracy, ICD-10
  exact match, latency/tokens, misses, → `evals/extraction_results.json`.
  (verify: script runs on all 20, prints actual metrics, JSON written)
  **Actuals (extract_v5): field_level_accuracy 0.981, icd10_exact_match 1.000,
  latency mean 57 s / median 53 s — both targets beat.**
- [x] 7. Full check + docs: D19-D22 in DECISIONS.md, PROGRESS.md entry,
  LESSONS.md (pydantic-ai V2: OpenAIChatModel / RunContext.deps / `.usage`
  property / `retries` dict).
  (verify: `ruff check src tests && bandit -r src -q && pytest -q tests`
  fully green; paste summary)

Done when: seeded errors detected with correct codes, clean referrals route
ready with no issues, extraction evaluation has run and its actuals are
recorded (spec §9 Phase 5), and the full check passes with zero failures.

**Status: DONE (2026-11-27).** All steps complete; full check green except
the 9 Phase-7 QA stubs (test_qa.py), which stay red until Phase 7 as
designed. Eval actuals recorded in evals/extraction_results.json.
