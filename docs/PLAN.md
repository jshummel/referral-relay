# Plan: Phase 4 — Ingestion and redaction (FR-1, FR-2, audit rows)

Goal: Implement PDF/FHIR ingestion (FR-1) and PHI redaction (FR-2) so that
`tests/test_redact.py` passes and all fixtures ingest + redact cleanly, plus the
SQLite `audit_redactions` table with one row per span (FR-2.4).

Out of scope: FR-3/FR-4 (validate stays stubbed — its tests keep failing until
Phase 5), FR-7 QA (Phase 7), REST/MCP/UI, publish, FHIR export, R5 model-level
FHIR validation (deferred to Phase 9 gate per owner decision).

Approach: New `ingest.py` extracts per-page PDF text via pymupdf with SHA-256 of
the raw file (FR-1.1/1.2/1.5), routes any PDF with a text-less page to
`image_only_unsupported` (FR-1.3, owner: literal "any page" reading), and maps
FHIR collection bundles to a deterministic internal text representation using
**structural validation only** (owner decision — fhir.resources 8.x is R5 and
rejects the R4 fixtures at Bundle level plus the documented
`MedicationRequest.medication` library bug; R5 model validation stays a Phase 9
concern). Unparseable input raises a typed `IngestionError` (FR-1.6). Redaction
implements `_find_phi`/`_mask` as an ordered rule list (ssn, mrn, dob-labeled,
email, phone, address, name) with provider-label protection (FR-2.2) and the
rescan already wired in the stub (FR-2.5). DOB matching is label-anchored
(`DOB <date>`, `born <ISO date>`) so ISO dates like `Expected admission date:
2026-11-04` are never masked — required for Phase 5 extraction. New `audit.py`
holds the SQLite helper (`init_db`, `record_redactions`, `log_event` with the
FR-11.7 `audit` columns; append-only by application discipline per F-10, no
triggers). Schemas gain `RedactionSpan`, `RedactedDoc.spans`, `IngestedDoc`,
`PageText` (all additive). Alternatives rejected: fhir.resources per-resource
R5 validation (owner rejected — structural only); regenerating fixtures as R5
(rejected — product spec is R4, library blocker is a Phase 9 gate).

Files to touch:
- `src/referralrelay/schemas.py` — add RedactionSpan, RedactedDoc.spans, IngestedDoc, PageText
- `src/referralrelay/redact.py` — real `_find_phi`/`_mask` (replace stub body)
- `src/referralrelay/ingest.py` — new: PDF/FHIR ingestion, IngestionError, fhir→text
- `src/referralrelay/audit.py` — new: SQLite init + audit_redactions + audit
- `tests/test_ingest.py` — new: all PDF fixtures, image-only routing, FHIR mapping, SHA-256, typed errors
- `tests/test_audit.py` — new: one row per span, columns, rescan-block reason recorded
- `docs/DECISIONS.md` - D17 (FHIR structural-only ingest, R5 validation deferred to Phase 9), D18 (image-only = any page) — D16 was already taken by Phase 3's validate() signature decision

Risks / unknowns:
- Name detection is heuristic (two capitalized words at/before a sentence
  boundary); false positives on facility/payer names possible — measured in
  Phase 9 eval, not gated now. Watch "Cypress Grove SNF", "Blue Fern PPO",
  "Dr. Ada Patten" in letters.
- Provider-label protection must stop at sentence end, not line end, because
  the FR-2.2 test puts `Patient: Mary Example.` on the same line.
- test_validate.py / test_qa.py remain failing by design (Phase 5/7).

Steps:
- [x] 1. schemas.py: RedactionSpan(start, end, phi_type, token, rule_id); RedactedDoc.spans; PageText(page, text, image_only); IngestedDoc(doc_id, source_type, sha256, pages, text, route). (verify: `.venv/bin/ruff check src` + import in python)
- [x] 2. redact.py: rule list + _find_phi/_mask + provider protection; keep redact_text signature. (verify: `pytest -q tests/test_redact.py` - all pass, including rescan and provider-context tests)
- [x] 3. audit.py: init_db (audit_redactions + audit per FR-11.7 columns), record_redactions, log_event. (verify: `ruff check src` + one-line sqlite smoke in python)
- [x] 4. tests/test_audit.py: tmp DB, redact snippet → one row per span with exact columns; blocked doc recorded with residual_phi. (verify: `pytest -q tests/test_audit.py`)
- [x] 5. ingest.py: ingest_file/ingest_pdf/ingest_fhir, IngestionError(reason), per-page text, sha256, image-only routing, FHIR structural check + deterministic text. (verify: `ruff check src`)
- [x] 6. tests/test_ingest.py: 32 PDFs (20+4+8) ingest with hash==hashlib(file), pages≥1; 2 image-only route per expected_route.json; 2 FHIR bundles map name/dob/icd10/medication/dose/allergy/chief-complaint; junk .pdf/.json and non-bundle raise IngestionError. (verify: `pytest -q tests/test_ingest.py`)
- [x] 7. All-fixture redaction pass: redact_text over every ingested fixture text → no exceptions, blocked is False (rescan clean). (verify: part of test_ingest.py; `pytest -q tests/test_ingest.py`)
- [x] 8. Full check + docs: `ruff check src tests && bandit -r src -q && pytest -q tests`; confirm remaining failures are test_validate/test_qa only; append PROGRESS.md, add D16/D17 to DECISIONS.md, commit per Conventional Commits. (verify: paste pytest summary)

Done when: ingestion and redaction pass on all fixtures (spec §9 Phase 4),
`ruff`/`bandit` clean, and the only failing tests are the Phase 5/7 validate/qa
suites, failing for the documented behavioral reasons.
