# Decision log (newest first)
<!-- ADR-lite. Agents: check here before proposing an alternative to an existing choice.
     2026-11-27: D1–D13 ported from ReferralRelay_SPEC.md v1.4 Appendix C (approved with the spec). -->

## 2026-11-27: Spec-level decisions D1–D13 (spec Appendix C)
- Status: accepted (approved with spec v1.4)
- Context: architecture of the referral → PA-letter pipeline.
- Decision: D1 100% synthetic data, fixed seed · D2 llama.cpp GGUF, owner-managed local
  `llama-server` (separate chat + embedding servers) · D3 Pydantic AI for extractor/drafter ·
  D4 dense embeddings in ChromaDB · D5 deterministic QA checks are the only authority over
  letter status · D6 one revision round, then escalate to review · D7 REST + MCP over the same
  services · D8 test-first for core logic + system verification + eval report · D9 env in
  `.venv/`, weights in `models/`, `llama-server` from owner-managed PATH install · D10 FHIR R4
  bundle + PDF output · D11 Dockerfile written, cloud documented not performed · D12
  EmbeddingGemma 2 at native 768 dims (no MRL truncation in v1.0) · D13 gemma-4-E4B-it-qat
  text-only with MTP draft model.
- Consequences: see spec §10 risk table; "never reduced" list in §9.

## D14 — Chat server port: 8080, not spec's 1234 (2026-11-27)
- Context: port 1234 on this host is occupied by the owner's long-running `llama-server`
  (Dirk-Qwen3.8-27B) which must not be touched; GPU offload would OOM alongside it.
- Decision: owner modified `launch/chat.sh` → port **8080**, `--n-gpu-layers 0` (full CPU),
  `--ctx-size 8192`, `enable_thinking: false`. Embedding server unchanged (8081, GPU offload).
- Consequences: `config/config.yaml` `llm.base_url` = http://127.0.0.1:8080/v1. Spec §7.3/§8.4
  still say 1234 — spec not edited (source of truth stays with owner). CPU inference ≈ 5 s per
  short structured call; acceptable for a reference implementation.

## D15 — FHIR validation via R5 package, owner decision (2026-11-27)
- Context: spec §7.1 mandates `fhir.resources` (R4), but the R4 line (6.x) requires
  pydantic v1, which cannot coexist with the pydantic v2 agent stack in one venv
  (C3: single .venv/). fhir.resources 7.x/8.x are R5 and pydantic-2 compatible.
- Decision (owner): validate bundles with the R5 package (`fhir.resources` 8.x) in the
  main venv. Documented deviation from the spec's R4 mandate.
- Consequences: bundles are written as R4-style content; the validation target in Phase 9
  is "passes fhir.resources 8.x (R5) validation". If R5 rejects valid R4 field shapes,
  the generator adjusts to the R5 models and the deviation is noted in the eval report.

## D16 — `validate()` takes an explicit `referral_date` parameter (2026-11-27)
- Context: V-1 (DOB vs stated age) and V-4 (admit date on/after referral date) need a
  reference date, but `IntakeRecord` has no referral-date field (spec §3/§5 under-specified).
  Every generated letter carries a "Date: YYYY-MM-DD" line (verified across all fixtures).
- Decision (owner, Phase 3 plan): `validate(record, referral_date)` — the pipeline parses the
  letter date deterministically at ingest (Phase 5); no `IntakeRecord` schema change.
- Consequences: Phase 3 tests parse the date from the PDF text. If Phase 5 finds letters without
  a parseable date, V-1/V-4 skip (no false positives) and the gap is logged.

## D17 — FHIR ingestion uses structural validation only; R5 model validation deferred to Phase 9 (2026-11-27)
- Context: spec FR-1.4 says to parse FHIR bundles with `fhir.resources`, but the
  fixture bundles are R4 and the installed `fhir-resources` 8.x is R5 (D15):
  Bundle-level `model_validate` fails on `Composition.subject` (ref-vs-list) and
  `MedicationRequest.medication` rejects every input form under pydantic v2
  (documented library blocker). Verified 2026-11-27.
- Decision (owner, Phase 4 plan): `ingest_fhir` does structural validation only
  (Bundle/collection shape, entries have resourceType, at least one Patient,
  Condition/Medication subject references resolve) plus a deterministic mapping
  of Patient, Composition sections, Condition, MedicationStatement/
  MedicationRequest, and AllergyIntolerance into the internal text
  representation. Model-level validation stays with the Phase 9 publish gate
  (FR-11.4), where the library blocker already lives.
- Consequences: Phase 4 does not catch R4-shape errors that R5 models would
  catch; that gate is Phase 9. No fhir-resources imports in `ingest.py`.

## D18 — Image-only routing triggers on ANY page without a text layer (2026-11-27)
- Context: spec FR-1.3: "If a PDF has no text layer on a page, mark the referral
  `image_only_unsupported`". Read literally, a single text-less page routes the
  whole referral.
- Decision (owner, Phase 4 plan): literal reading — any page with an empty text
  layer routes the referral to `image_only_unsupported`.
- Consequences: a mixed document (some text pages) is routed to review even
  though its text pages are usable. No fixture exercises the mixed case; revisit
  only if real inputs demand per-page handling.

## D19 — V-5 is element-level: a blank element is an error; an empty list is valid (2026-11-27)
- Context: spec V-5 says allergies must "contain names or the explicit value
  none, never blank." 7 of the 20 clean gold referrals have `allergies: []`
  (letters say "Allergies: allergies not stated"), so a list-level reading
  (empty list = error) contradicts the committed ground truth that
  `test_clean_referral_has_no_issues` requires to pass.
- Decision (owner, Phase 5 plan): element-level — a blank/whitespace-only
  element (`[""]`) → ALLERGY_UNSTATED error; `[]` is a valid clean state.
  Seeded err_008 regenerates with a truly blank `Allergies:` line and gold
  `allergies: [""]`; the unit test now uses `[""]`/`[" "]`.
- Consequences: `clinical.allergies` drops out of the V-6 required list (D20,
  12 paths). The 7 clean `[]` golds are untouched.

## D20 — V-6 required-field list is 12 paths; empty required fields must be self-reported (2026-11-27)
- Decision (owner, Phase 5 plan): required = patient.name/dob/age/sex,
  clinical.chief_complaint/diagnoses/functional_mobility,
  referral.referring_provider/urgency/requested_setting/payer/
  expected_admit_date (verified against every gold). `clinical.allergies` is
  not required (D19). V-6 emits MISSING_REQUIRED only for required fields
  with no value that are not already listed in `missing_information`.
- Consequences: the extractor's `missing_information` is the self-report; the
  validator is the backstop. Phase 5 additionally backfills `missing_information`
  deterministically in `extract.py` (see D25).

## D21 — Redacted-field policy: tokens in string fields, null + missing for typed fields (2026-11-27)
- Decision (owner, Phase 5 plan): `patient.name` keeps the `[PATIENT_NAME]`
  token (string field); `patient.dob` cannot hold a token, so it is null and
  goes in `missing_information`. Page numbers are attributed deterministically
  by locating each source_span in the per-page text (FR-3.4).
- Consequences: gold DOB values are unreachable by the model by design; the
  extraction eval excludes name/dob from accuracy and asserts the token/null
  contract instead.

## D22 — Structured output via the OpenAI-compatible tool path; retries={"output": 2} (2026-11-27)
- Decision (owner, Phase 5 plan): pydantic-ai V2 `Agent(OpenAIChatModel,
  output_type=IntakeRecord, model_settings={"temperature": 0.0},
  retries={"output": 2})` on the local llama-server. Verified during design:
  the model called the output tool and a validation-retry round-trip worked.
  JSON mode remains the documented fallback (spec §10) if the tool path proves
  unreliable on the corpus.
- Consequences: N/A — FR-3.1/FR-3.2 as written.

## D23 — IntakeRecord gains a lenient before-validator that repairs nested provenance (2026-11-27, agent — ratify)
- Context: during implementation the 4B model intermittently nested provenance
  under section keys (`provenance["referral"]["urgency"]`) or emitted a
  provenance object as a field value (`referral.urgency = {value, confidence,
  source_span, page}`), failing strict IntakeRecord validation more often than
  the 2-retry budget could absorb.
- Decision (agent, Phase 5 step 4): a `mode="before"` validator flattens those
  shapes into the flat dotted-path provenance map and lifts embedded `value`s
  into the fields; a missing `value` is filled from the field itself.
  Ground-truth JSON is already flat, so the validator is a no-op for golds.
- Consequences: `output_type` stays `IntakeRecord` (FR-3.1); the flat
  dotted-path contract is preserved downstream. This is an additive schema
  change — flagged for owner ratification per the ask-first rule.

## D24 — Prompt version is the file name; dev iterations land as the current version (2026-11-27, agent)
- Decision (agent, Phase 5 step 4): prompt iterations during pre-eval tuning
  (medication field splitting, requested_setting hint, diagnoses/urgency/
  referring_provider rules, fuller example) landed by renaming the file
  (extract_v1 → v4); `llm.PROMPT_VERSIONS` points at the current stem and
  that stem is what goes in the audit log (NFR-2). Only the final tuned prompt
  is kept in the tree.
- Consequences: audit rows from the tuning runs are not reproducible by file;
  acceptable because those runs produced no committed artifacts.

## D25 — missing_information is backfilled deterministically in extract.py (2026-11-27, agent — ratify)
- Context: on real runs the model set `patient.dob` to null (correct) but
  sometimes omitted it from `missing_information`, violating FR-3.5 and
  flaking the integration test.
- Decision (agent, Phase 5 step 5): after the agent returns, `extract()` adds
  every required field with no value (shared helper
  `validate.required_fields_missing`) to `missing_information` if absent.
- Consequences: the missing-information contract no longer depends on model
  compliance; the validator's V-6 remains the backstop for any downstream
  mutation. The model's self-report is still trusted when present.

## D26 — Chat client timeout raised 120s → 600s for CPU-only drafting (2026-11-27, agent)
- Problem: spec §7.3 sets `llm.timeout_seconds: 120`. On this host the chat
  server runs full-CPU (D14) alongside the owner's 27B server; measured
  ~3.7 tok/s at load 4.3. A full letter draft (~800-1000 output tokens)
  exceeds 120 s, so the draft request and its 2 output-validation retries
  all timed out (ModelTimeoutError).
- Decision (agent, Phase 7 step 5): config `llm.timeout_seconds: 600`.
  Operational parameter only; no behavior change. Owner may revert once
  load drops or GPU is available.

## D27 — Demo will use a larger chat model, not gemma-4-E4B (2026-11-27, owner)
- Owner: for the demo, chat + embedding servers move to GPU and the chat model
  will be a much larger (higher-intelligence) model than gemma-4-E4B — the
  dev-time Qwen-27B on :1234 is the likely candidate.
- Consequences: `config/config.yaml` `llm.base_url`/`llm.model` are the only
  swap points (no code change); the 600 s CPU timeout (D26) is not needed on
  GPU; 4B-specific accommodations (D23 provenance repair validator, noisy
  sampling guards, the Iris-Doe name-hallucination observation in PROGRESS)
  become less load-bearing but stay as-is — harmless backstops, and re-running
  the evals (extraction accuracy, draft pass-attempt counts) after the swap
  is the honest way to re-measure.

## D28 — MCP SDK pinned to 1.x (FastMCP) instead of the installed 2.3.0 (2026-11-27, owner)
- Context: `mcp 2.3.0` was in the venv, where `FastMCP` was renamed to
  `MCPServer`. Spec FR-9.1 names `FastMCP` (the canonical 1.x class).
- Decision (owner): `pyproject.toml` pins `mcp>=1.17,<2`; uv downgraded to
  1.30.0. Matches the spec letter and the more battle-tested API.

## D29 — Referral/letter status split and draft gating (2026-11-27, agent — ratify)
- Context: the spec uses "status" for both the referral (queue semantics)
  and the letter (FR-8.4 "letter is ready"), and FR-4 says error-severity
  issues "block automatic advancement" but FR-6 does not say to skip
  drafting.
- Decision (agent, Phase 8): referral statuses
  `processing → review | qa_failed | failed → published | rejected`;
  letter status derived from the QA report (`ready` = QA pass,
  `qa_failed` otherwise). Drafting runs only when there are no
  error-severity issues (error → straight to `review` with no letter).
  "Ready" in FR-8.4 therefore means QA pass + no error issues, which
  `publish.can_publish` enforces.
- Consequences: a `review` referral may carry a ready letter (approvable)
  or no letter (error issues — approve blocked). `qa_failed` referrals are
  in the queue but never approvable. The UI shows the same gating.

## D30 — Duplicate uploads rejected with 409 (2026-11-27, agent)
- Context: spec FR-8.1 does not define duplicate-upload behavior.
- Decision: `POST /referrals` returns 409 when the doc_id (filename stem)
  already exists, so re-uploading never overwrites a processed referral.
- Consequence: the check reads state before starting the pipeline; the
  test polls to a terminal status before re-uploading to avoid a race
  with the background thread.

## D31 — Pipeline runs in a background thread; client polls (2026-11-27, agent)
- Context: CPU extraction + drafting take minutes (Phase 5 measured ~57 s
  extract alone). FR-8.1 only requires returning `doc_id` + status.
- Decision: `POST /referrals` returns 202 immediately and runs the
  pipeline on a daemon thread with its own SQLite connection; clients
  poll `GET /referrals/{doc_id}`. Single-user PoC: no job queue.
- Consequence: the real end-to-end REST test budgets 15 min and is
  skipif-gated on both model servers.

## D32 — Redaction tokens in published records are omitted from the FHIR bundle (2026-11-27, owner)
- Context: extraction runs on redacted text, so record fields can hold typed
  tokens (e.g. `patient.name == "[PATIENT_NAME]"`, or `null` when the typed
  field couldn't hold the token). The gold sets confirm only string fields
  carry tokens.
- Decision: `fhir_bundle.build_bundle` omits any field whose value is a
  redaction token (`is_token`) or `None`; no token ever reaches a published
  bundle (FR-11.5, spec §7.2 "no raw PHI in the published record").
- Consequence: bundles from token-heavy records may lack Patient name /
  contact fields; the record in the DB remains authoritative.

## D33 — FHIR bundle validation is two-tier: shell validation + verbatim medication payload (2026-11-27, agent)
- Context: `fhir.resources` 8.3.0 (latest, R5) has no buildable input type
  for `MedicationStatement.medication` under pydantic v2 — confirmed on the
  current release, the same blocker LESSONS had already recorded for
  `MedicationRequest` (D15 fallback path).
- Decision: `validate_bundle` validates the Bundle, Patient, Condition, and
  MedicationStatement *shells* (every field except the medication payload)
  through `fhir.resources` 8.x; the medication payload (CodeableConcept or
  Reference, R4-style) is carried verbatim in the published bundle and
  exempted from model validation.
- Consequence: published bundles are R5-validated except the medication
  payload, whose exact FHIR version line is deferred until a library that
  exposes a buildable R5 `medication` type (or a switch to an R4 pydantic-2
  validator). Documented in `evals/report.json` (publish row) and the final
  report (spec §8.6: measured values, limitations stated).


## D34 — Clean letter rendering is a deterministic step after QA, not part of the stored letter (2026-11-28, agent)
- Context: FR-6.8 (spec v1.5) requires the letter the patient/payer sees to have no `[FIELD]`/`[kb:...]` citation brackets and no un-restored redaction tokens. The stored `letter.body_markdown` must keep its inline citations (FR-6.4's machine-checkable traceability source).
- Decision: `letter.clean_letter_body(body_markdown, ingested_text, spans)` runs at render time only (publish → letter.pdf, API detail → `body_clean`). It restores redaction tokens from `audit_redactions` spans + the original text (FIFO per token; overflow repeats the token's last original), strips KB/field citation tags (including multi-source `[a.b, c.d]`), and tidies the spacing the tags left. It never writes back to `letter_json`.
- Consequence: the publish audit row records `clean_render: {spans_restored, body_cleaned}`; the stored body keeps tags; claims/sources stay the traceability view.

## D35 — The redacted intake record is a redacted representation, never a redacted document (2026-11-28, agent)
- Context: user request "remove Appendix B" turned out to be the wrong model: FR-2.2 already stores the *original* ingested text, and redaction is token replacement, not field removal — the record is fully restorable.
- Decision: spec v1.5 adds the redact/ingest wording (FR-2.2/FR-2.4/FR-3.3 + Phase 3) instead of a field-removal appendix; no code change was needed for this item.
- Consequence: "redacted" in this project always means token-replaced, restorable text.

## D36 — The Closing courtesy sentence is not a claim (2026-11-28, agent)
- Context: all three measured letters failed QA-1 solely because the drafter listed the Closing courtesy sentence in `claims` with no sources — a contradiction between draft_v1's "Closing is a standard courtesy sentence" and "one entry per factual sentence". Spec FR-6.3 defines claim shape but does not require claims to cover every body sentence, so the fix lives in the prompt, not the gate.
- Decision: draft_v2 instructs that claims cover the four content sections only; the Closing sentence is never listed in `claims`. QA-1 semantics (every claim has ≥1 source) are unchanged.
- Consequence: no `qa.py` change; if the 4B drafter still emits an unsourced Closing claim the letter honestly reports `qa_failed` (NFR-5) and the remedy is prompt iteration, not weakening the gate.

## D37 — The clean body also demotes `## ` markdown headings (2026-11-28, agent)
- Context: FR-6.8 defines the clean body as PHI restoration + citation-bracket removal, but the payer-facing PDF/UI rendered raw `## Request`-style markdown headings — a letter-quality defect the owner asked to fix (web-researched PA-letter conventions: payers read plain text with plain section headings).
- Decision: `clean_letter_body` gains a third deterministic step: line-leading `## ` is stripped from the *clean* body only. The stored `body_markdown` keeps `## ` headings so QA-3's regex and all stored-body consumers are untouched (same D34 output-boundary pattern).
- Consequence: the letter PDF and the UI letter area show plain headings; this extends the FR-6.8 cleaning set by one cosmetic step (spec wording not updated — flag for next spec revision).

## D38 — Professional PA-letter layout in the published PDF (2026-11-29, agent)
- Context: the published `letter.pdf` was a bare rendering of the clean body (letterhead-less, no addressee, no RE: block) — the owner judged it not readable as a letter a payer would receive (web-researched real PA/LMN templates: Medtronic, Merck, Gilead, Genentech, Novartis). The Phase-10 fix (D34/D37) had removed markdown artifacts but not added framing.
- Decision: `render_letter_pdf` gains an optional frame (`record`, `ingested_text`, `spans`). With a record it renders: bold letterhead (referring provider/practice) over a rule, payer + "Prior Authorization Department" addressee, bold **RE:** block with patient name + DOB, salutation, styled section headings, justified body, "Sincerely," + provider signature, centered SYNTHETIC footer (C4). Framing uses intake-record fields only — no invented addresses, NPIs, or member IDs; record tokens are restored from the stored redaction spans (provider = LAST `[PATIENT_NAME]` span, since the shared token also covers the patient). `publish.py` passes the record. The stored draft and the UI stay markdown (the UI is the review surface, the PDF is the sendable artifact).
- Consequence: FR-6.7 wording updated (spec v1.6). Determinism kept (fixed creation date; frame is a pure function of record + spans). fpdf2 gotchas hit: default unit is **mm** (72-pt "inch" margins were 3 inches), and a cell/multi_cell row advances by exactly `h` — `h` below the font's natural height (1.2x size) makes consecutive rows overlap. Line heights are now `_lh(size) = size * 1.2` in mm.

## D39 — Enriched synthetic referral letters adopted from data-alt (2026-11-29, owner)
- Context: the owner's sibling project `data-alt/` (IntakePilot POC) generates richer referral letters (comorbidities, prior hospitalizations, vitals). Owner chose to adopt the enriched letters only — not the JPG scan simulation, facilities dataset, or internal-memo KB docs (bad grounding for payer-facing letters; would also change spec §7.5 counts).
- Decision: `data/generators/common.py` gains COMORBIDITIES / HOSPITALIZATION_REASONS / HOSPITALIZATION_MONTHS pools and `referral_text` optional enrichment lines (rendered only when given). The 20 complete referrals get 1–3 comorbidities, 0–2 prior hospitalizations, and vitals in ~70% of cases. The `IntakeRecord` schema is unchanged — the new lines are distractors for extraction (robustness) and grounding context for the drafter. Enrichment is sampled from a dedicated per-referral RNG (`SEED*1000003 + id`) so the shared fixture sequence is untouched: every pre-D39 gold value and every other dataset stays byte-identical (verified: only the 20 referral PDFs changed).
- Consequence: spec §7.5 note + FR counts unchanged (v1.6). Extraction re-eval required after regeneration (see PROGRESS 2026-11-29 entry for measured values). `evals/eval_extraction.py` resumability now keys per-entry reuse on the input PDF sha256 (previously model+prompt only — it silently reused stale entries after data regeneration).

## D40 — ref_004 letter: deterministic provider backfill, no patient signatures, null-literal QA check, draft_v4 (2026-11-29)
- Context: published ref_004 letter said "DOB: null" in the body and was signed by the patient (see PROGRESS 2026-11-29). The stored `dob: null` itself is by design (redaction contract, D21/D25) and was not changed — PHI restoration stays at the FR-6.8 output boundary.
- Decision: (1) `extract.py` backfills `referral.referring_provider` deterministically from the protected `Referring provider:` line when the model left it null — D5 pattern (deterministic code is the authority), mirroring the existing `[PATIENT_NAME]` backfill. (2) `_render_pro` refuses to sign with the patient: if the provider fallback (last `[PATIENT_NAME]` span) equals the patient's name, the generic "ReferralRelay" signer is used. (3) The QA gate flags literal `null`/`None` in `body_markdown` as a QA-1 body failure (kept within the three existing check ids rather than adding a fourth; the one revision round repairs it). (4) draft_v4 tells the drafter the redaction contract: missing fields are null or typed tokens — use the token (e.g. `DOB [DOB]`, restored at the boundary) or omit; never "null"/"None".
- Consequence: prompt version draft_v3 → draft_v4 (new file, old kept). QA-1 gains a body target. No spec change needed (all three are repairs of FR-2.2/FR-3.4/FR-6.8 behavior as written).

## D41 — Original uploads persisted in `data/uploads/` for reprocess (2026-11-30, owner)
- Context: the owner wanted to reprocess a referral without re-uploading its file (Phase 11, FR-8.6). Uploads were previously written to a `tempfile` only.
- Decision: `POST /referrals` copies the original bytes to `data/uploads/{doc_id}.{pdf,json}` (new git-ignored dir, `paths.uploads` in config). `POST /referrals/{doc_id}/reprocess` resets derived state (`reset_for_reprocess`: record/issues/letter/qa/error/stage cleared, status→processing) and re-runs the full pipeline from the stored file in the background thread. 409 if still processing or if no stored original exists (pre-Phase-11 referrals).
- Consequence: spec v1.7 FR-8.1/FR-8.6/FR-10.9. Reprocess is deterministic (identical bytes, NFR-2). Uploads hold synthetic data only (C4).

## D42 — Manual field values carry no provenance (2026-11-30, agent)
- Context: the owner wanted to fix `missing_information` / QA failures by typing values in the UI and regenerating the letter (FR-8.7/FR-10.7). A human-typed value has no source span; inventing one would fail QA-2 verbatim and corrupt NFR-3 traceability.
- Decision: `pipeline.apply_manual_fields` coerces each value to the field's declared annotation (date/int/float/list[str]/str), removes the edited path's `provenance` entry, drops satisfied `missing_information` entries, and re-validates constraints (out-of-range → 422). An audit row (`manual_fields`) records the edit — the audit log is the provenance of manual input. `redraft_referral` then runs validate → retrieve → draft → QA from stored state (no re-ingest, no re-extract).
- Consequence: spec v1.7 FR-8.7/FR-10.7. Error-severity issues after the edit block drafting (FR-4) and keep the previous letter.

## D43 — Pipeline stage tracking via a `stage` column; UI polls (2026-11-30, agent)
- Context: the owner wanted a processing status bar reflecting pipeline steps (FR-10.6). Rejected alternatives: WebSocket/SSE push (new service complexity for a local single-user app) and deriving the stage from which JSON columns are populated (cannot separate redact/extract/validate).
- Decision: `referrals` gains a `stage TEXT` column (migration: `ALTER TABLE` guarded on first connect; local dev DB only). The pipeline writes `stage` at each step (ingest→redact→extract→validate→retrieve→draft→qa); `GET /referrals/{doc_id}` returns it. The UI polls every 5s (`time.sleep` + `st.rerun`) and renders `st.progress` over the seven labels (draft and QA share the bar's final segment — the QA gate runs inside the drafter call and is sub-second relative to it).
- Consequence: spec v1.7 FR-8.2/FR-10.6. `stage` is meaningful only while status is `processing`; it is cleared by `reset_for_reprocess`.

## D44 — `[DOB]` sentinel in the intake record (2026-11-30, agent)
- Context: the redaction contract (D21/D25) masked the DOB before extraction, so `patient.dob` was always `null` and the deterministic backfill always listed it in `missing_information` — the UI showed a false "Missing information: patient.dob" warning (and a phantom DOB row in the manual-fields form) on every referral. The name already used a sentinel (`[PATIENT_NAME]`); the DOB was the odd one out because the field is typed `date`.
- Decision: `Patient.dob` is `date | Literal["[DOB]"] | None`. `extract.py` backfills `"[DOB]"` when the redacted text contains a DOB span and the model left the field null (D5 pattern), and drops `missing_information` entries for required fields the backfill satisfies. A source with **no** DOB span (e.g. inc_001) is unchanged: null + still missing, so `incomplete/expected_missing.json` stays valid. Consumers guard on `isinstance(dob, date)`: V-1 skips sentinels; the letter PDF frame passes the sentinel through to span-based restore; the FHIR bundle omits `birthDate` for a sentinel (FR-11.5/D32). `apply_manual_fields` still coerces typed input to `date`. A bare `str` union branch was rejected: Pydantic v2 smart union matches an ISO date string against `str` first and skips the `date` branch, which silently broke V-1/FHIR/letter on all gold records (caught by 4 pre-existing tests).
- Consequence: spec v1.7 FR-3.5 gains the token clause. `evals/eval_extraction.py` D21 assertions now expect `"[DOB]"` and its absence from `missing_information`. V-1 remains undetectable end-to-end (the true DOB never reaches the validator), so seeded err_001/err_002 still cannot fire E2E — documented, not fixed. The extraction prompt is unchanged (it still says null; deterministic code corrects).
