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
