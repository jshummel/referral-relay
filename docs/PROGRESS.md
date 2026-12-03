# Progress log (append-only, newest at bottom)

## YYYY-MM-DD
- Done: 
- State: 
- Next: 
- Open questions: 

## 2026-11-27
- Done: Kit bootstrapped (bootstrap-project). AGENTS.md set to CONFIGURED; commands transcribed from spec §7.3/§8.3 and marked unverified (no code yet). Filled docs/ARCHITECTURE, CONVENTIONS, TESTING, SECURITY, DECISIONS (D1–D13 ported from spec Appendix C). Added `.gitignore` per spec §7.4 (models/, .venv/, data/chroma/, data/published/). Verified host tools: uv 0.10.9, python3.12 3.12.16, `llama-server` on PATH (owner build), docker 29.10.1, no nvidia-smi.
- State: Pre-implementation — Phase 1 of 9 (spec §9). Git repo has no commits. Models in place: chat gemma-4-E4B QAT + MTP draft (models/llm/), EmbeddingGemma-2-UD (models/embedding/); E2B variant + projectors present but unused in v1.0.
- Next: Phase 1 Foundation — pyproject + `uv sync`, `config/config.yaml`, `schemas.py`, `launch/` scripts; verify chat :1234 and embedding :8081 respond (spec §8.4 checks 1–2).
- Open questions: `nvidia-smi` missing though launch uses `--n-gpu-layers 999` (GPU visible to llama.cpp?); spec layout says `SPEC.md` but file is `ReferralRelay_SPEC.md`; README.md + AGENT_LOG.md not yet created (Phase 1/9 deliverables).

## 2026-11-27 (Phase 1, part 1)
- Done: `pyproject.toml` (deps per spec §7.1: pydantic-ai, chromadb, pymupdf, fpdf2, fhir.resources, fastapi, uvicorn, mcp, streamlit, httpx, pyyaml; dev: pytest, ruff, bandit) + `uv sync` OK → `.venv/`, `uv.lock` pinned. Scaffolded `src/referralrelay/__init__.py`.
- State: Initial commits `7603691` (spec + kit) and `c931f79` (scaffold + deps) pushed to origin/main (github.com/jshummel/referral-relay).
- Next: `config/config.yaml` (spec §7.3 values), `src/referralrelay/schemas.py`, `launch/` scripts (spec Appendix E — spec says owner-provided; confirm with owner), then start both servers and pass §8.4 checks 1–2.
- Open questions: nvidia-smi missing vs `--n-gpu-layers 999` — first launch will reveal; launch/ ownership (spec: owner-provided, but dir absent).

## 2026-11-27 (Phase 1 complete)
- Done: `config/config.yaml` (spec §7.3 values, llm port overridden to 8080 — D14), `src/referralrelay/schemas.py` (IntakeRecord, ValidatedRecord, RetrievedChunk, Claim/DraftLetter, QAReport + provenance types), owner-modified `launch/chat.sh` (port 8080, CPU-only, ctx 8192) and `launch/embedding.sh`.
- Verified: §8.4 check 1 PASS — chat returns schema-valid JSON (Patient validated; ISO-8601 date required in prompt; ~5 s CPU latency per short call). §8.4 check 2 PASS — embeddings dim=768, finite, norm=1.000000.
- State: **Phase 1 Foundation complete.** Servers running: chat :8080 (pid 26503), embedding :8081 (pid 26502). Owner's Qwen server untouched on :1234.
- Next: Phase 2 — `data/generators/` produce all §7.5 datasets (seed 42, SYNTHETIC: true), committed under `data/generated/` and `data/kb/`.
- Lessons: ruff I001 import-sort in new files (auto-fix); llama-server flag `--flash-attn on` accepted; `--chat-template-kwargs enable_thinking` deprecated on this build (owner set false); model returns non-ISO dates unless prompt mandates ISO 8601.

## 2026-11-27 (Phase 2 complete)
- Done: `data/generators/` (common, kb, referrals, fhir, image_only, phi_labels, planted_letters, generate_all). All §7.5 datasets generated at seed 42: 20 complete referrals (PDF+gold), 4 incomplete (expected missing_information), 8 seeded errors (V-1..V-6 codes), 2 image-only PDFs (no text layer, verified via pymupdf), 2 FHIR R4 bundles (structural check), PHI label set 20 snippets / 53 spans, 4 KB policy docs + icd10_subset.json + section index + 20 gold queries, 4 planted letters (QA-1/QA-2), 2 injection referrals (expected flags). Every artifact carries SYNTHETIC: true.
- Verified: two consecutive runs byte-identical (md5 diff clean). `ruff check src data/generators` clean; `bandit -r src -q` clean.
- Decision: D15 — FHIR validation via `fhir.resources` 8.x (R5, pydantic 2); R4 line (6.x) needs pydantic v1, incompatible with agent stack. Owner confirmed R5 validation.
- State: **Phase 2 complete.** Open blocker for Phase 9: fhir.resources 8.x `MedicationRequest.medication` rejects all input forms under pydantic v2 — library bug, not a data issue.
- Next: Phase 3 — test-first: failing tests for validators V-1..V-6, redaction patterns, QA-1..QA-3 in `tests/`.
- Kit refresh (bootstrap-project re-run, 2026-11-27): AGENTS.md commands verified against reality
  (uv sync, ruff src, bandit src all pass; pytest pending Phase 3; data regen byte-identical).
  Layout section now marks existing vs planned. Docs refreshed: ARCHITECTURE (D14 port 8080,
  D15 R5 FHIR validation), TESTING (tests/ and CI not yet created; 53 PHI spans), CONVENTIONS
  (generator determinism gotchas). CI workflow confirmed absent from repo.

## 2026-11-27 (Phase 3 complete)
- Done: plan-then-implement used for the first time (plan in docs/PLAN.md, owner approved 3 design
  decisions). `tests/` created: conftest loaders + test_fixtures (6 pass), test_validate (V-1..V-6
  on 8 seeded errors, exact missing_information on 4 incomplete, no-issues on 20 clean, triage
  table), test_redact (36 required-type spans from phi_spans.json, FR-2.2 name-context, FR-2.5
  rescan block via monkeypatched mask), test_qa (QA-1/QA-2 on 4 planted letters vs
  expected_failures.json, QA-3 missing/out-of-order, clean letter passes). Baseline STUBs added for
  validate/redact/qa so tests fail on assertions, not ImportError (owner-approved). `RedactedDoc`
  model added to schemas.py (additive, spec FR-2 output).
- Verified: `ruff check src tests` clean, `bandit -r src -q` clean, `pytest -q tests` →
  119 failed / 25 passed, 0 errors; spot-checked that failures are behavioral (e.g.
  "err_001: expected issue code DOB_AGE_MISMATCH", "phi_001: PHI span '123-45-6789' (ssn) survived",
  "planted_003: expected QA-2 failure but gate passed").
- Commits: 9bbcdc7 validate tests, 4c479c7 redact tests, 9401411 qa tests (plus docs commit c9052db).
- Decisions: D16 — validate(record, referral_date); letter date parsed from "Date:" line at ingest,
  no IntakeRecord schema change.
- State: **Phase 3 complete** — tests exist and fail for the right reasons.
- Next: Phase 4 — FR-1 ingestion (PDF/FHIR, image-only routing, SHA-256) + FR-2 redaction
  (patterns, name context, audit_redactions rows, rescan) until redact/validate-adjacent tests pass;
  audit-row tests to be added with the SQLite store.

## 2026-11-27 (Phase 4 complete)
- Done: plan-then-implemented (docs/PLAN.md, owner approved both decisions).
  FR-1: `src/referralrelay/ingest.py` — per-page pymupdf text, SHA-256 of raw
  input, image-only routing (any text-less page, D18), typed IngestionError
  (unparseable_pdf/unparseable_json/invalid_bundle/unsupported_type), FHIR
  collection bundles mapped deterministically to the internal text
  representation via structural validation only (D17 — fhir.resources 8.x is
  R5 and rejects the R4 fixture bundles at Bundle level; re-verified
  2026-11-27: `Composition.subject` ref-vs-list + `MedicationRequest.medication`
  library bug). FR-2: `redact.py` real implementation — rules ssn, mrn (label),
  dob (label-anchored: `DOB`/`born` + MM/DD/YYYY or ISO; admission-date ISO
  dates never masked), email, phone, address, name (two-capitalized-words
  heuristic; provider/payer/facility labels protected to next label/EOL;
  `Patient:`/`Name:` label zone); FR-2.5 rescan blocks residual PHI; FR-2.4
  spans carried on RedactedDoc. FR-11.7: `src/referralrelay/audit.py` — SQLite
  `audit_redactions` (one row per span) + `audit` table (all 11 spec columns),
  append-only by app discipline (F-10). Schemas additive: RedactionSpan,
  RedactedDoc.spans, IngestedDoc, PageText, IngestRoute.
  New tests: tests/test_ingest.py (78: 32 PDFs + 2 injections, 2 image-only,
  2 FHIR bundles, sha256, typed errors, all-fixture redaction pass),
  tests/test_audit.py (4: rows per span, coordinates, residual_phi decision,
  log_event columns).
- Verified: `ruff check src tests` clean, `bandit -r src -q` clean (B608 avoided
  with a hard-coded literal INSERT), `pytest -q tests` → 71 failed / 155 passed;
  all 71 failures in test_validate (62) + test_qa (9) — Phase 5/7 stubs,
  behavioral assertions, as designed. Redact: 51/51 pass. Spot check ref_001:
  patient name + DOB masked; facility, payer, provider, and
  "Expected admission date" untouched.
- Decisions: D17 (structural-only FHIR ingest; R5 model validation deferred to
  Phase 9 gate), D18 (image-only = any text-less page, literal spec reading).
- State: **Phase 4 complete** — ingestion and redaction pass on all fixtures.
- Next: Phase 5 — FR-3 extractor agent + FR-4 validators (V-1..V-6) until
  test_validate passes; extraction evaluation harness.

## 2026-11-27 — Phase 5 complete (extraction + validation, FR-3/FR-4)
- **Extraction eval (seed 42 gold, 20 clean referrals): field_level_accuracy 0.981 (target ≥ 0.85 — beat), icd10_exact_match 1.000 (target ≥ 0.90 — beat). Latency mean 57 s / median 53 s, CPU inference.** Full per-referral breakdown + every miss in `evals/extraction_results.json` (NFR-5/NFR-7). Prompt version `extract_v5`.
- **FR-3 extractor** `src/referralrelay/extract.py`: Pydantic AI V2 `Agent(OpenAIChatModel, output_type=IntakeRecord, temperature 0.0, retries={"output": 2})` on the local llama-server; document between `<<<DOCUMENT_START>>>`/`<<<DOCUMENT_END>>>` (FR-3.3); provenance per field with deterministic page attribution (FR-3.4); deterministic backfill of `missing_information` (D25) and name-token recovery. Injection detection `detect_injections()` flags inj_001/002 patterns on raw text; model only ever sees redacted text.
- **FR-4 validation** `src/referralrelay/validate.py`: real V-1..V-6 (V-5 element-level per D19, 12-path required list per D20) + triage by requested_setting. All 76 validate tests pass; 8 seeded errors detected with correct codes, 20 clean referrals route ready with zero issues, 4 incomplete list the exact gold missing fields.
- **Data:** err_008 regenerated with a blank `Allergies:` line / gold `allergies: [""]` (D19); only seeded_errors artifacts changed (md5-verified), two consecutive generator runs byte-identical (NFR-2).
- **Schema:** `IntakeRecord` gained a lenient `mode="before"` repair validator for the 4B model's nested-provenance habits (D23 — flagged for owner ratification); gold JSON unaffected (no-op on flat data).
- **New tests:** `tests/test_extract.py` (8: injection detection, page attribution, agent config contract per FR-3.1/3.2, one real-model ref_001 integration test, skipif server down).
- Decisions: D19 (V-5 element-level, owner), D20 (V-6 12 paths, owner), D21 (redacted-field policy, owner), D22 (tool path + retries, owner), D23 (provenance repair validator, agent — ratify), D24 (prompt version = filename, agent), D25 (deterministic missing_information backfill, agent — ratify).
- **Full check: `ruff check src tests` clean, `bandit -r src -q` clean, `pytest -q tests` → 227 passed, 9 failed — all 9 are the Phase-7 test_qa stubs (by design).**
- State: **Phase 5 complete.**
- Next: Phase 6 — FR-5 retrieval (ChromaDB + EmbeddingGemma), Recall@5 on 20 gold queries.

## 2026-11-27 — Phase 6 complete (FR-5 retrieval)
- **Retrieval eval (20 gold queries): Recall@5 = 1.000 (target ≥ 0.85 — beat).** 19/20 at rank 1; one rank-2 ("functional mobility level required in SNF referral" — IRF policy legitimately shares the mobility wording). Per-query detail in `evals/retrieval_results.json` (NFR-5).
- `src/referralrelay/kb.py`: front-matter + `## section` chunking (16 chunks, matches section_index.json), 768-dim embeddings via the existing sync `openai` client on :8081 (no new deps), ChromaDB `PersistentClient(data/chroma, git-ignored)` with cosine space, delete-and-recreate index, `search_policy(query, top_k=5)` (FR-9.2) returning `RetrievedChunk` with `score = 1 - cosine distance`, `build_query(record)` (FR-5.5: diagnoses + functional mobility + requested setting, one compact line), citation key `kb:{doc_id}#{section}` as `RetrievedChunk.citation_key` property (FR-5.6).
- New tests: `tests/test_kb.py` (8: chunk parsing/front matter/citation keys, top_k + descending scores + nearest-neighbor with a monkeypatched deterministic embedder, server-free; one skipif integration test on the real server).
- Full check: `ruff check src tests` clean, `bandit -r src -q` clean, `pytest -q tests` → 235 passed, 9 failed — all 9 are the Phase-7 test_qa stubs (by design).
- Commits: `3624773` (kb module + tests), `cc9e2da` (eval + results).
- State: **Phase 6 complete.**
- Next: Phase 7 — FR-6 drafter agent (draft PA letter from record + retrieved chunks, claims with sources) until test_qa's 9 QA stub failures resolve, plus the QA gate itself.

## 2026-11-27 — Phase 7 complete (FR-7 QA gate + FR-6 drafter)
- **QA gate** `src/referralrelay/qa.py` (real, replaces Phase-3 stub): QA-1 trace (claim sources resolve as intake field paths — structural walk, null leaves OK — or `kb:{doc_id}#{section}` against section_index.json), QA-2 verbatim (provenance spans + double-quoted claim evidence vs pre-redaction source text, whitespace-normalized), QA-3 sections (five FR-6.2 headings in order). All 13 test_qa tests pass; 4 planted letters caught with the expected check codes.
- **Drafter** `src/referralrelay/letter.py` + `prompts/draft_v1.md`: V2 agent (output_type=DraftLetter, temp 0.0, retries=2), draft → gate → one revision with failure list + prior draft → re-gate, no third attempt (FR-6.5/6.6); attempt/template/model/prompt identity fields normalized deterministically; audit.log_event per attempt when conn+run_id given; `render_letter_pdf` (fpdf2, fixed creation date, NFR-2).
- **Integration (ref_001, real servers):** status **pass, 2 attempts** (attempt 1 failed QA — revision fixed it, exactly the designed FR-6.5 path). Sections in order; all claims traced; KB citations inline `[kb:snf_policy_v1#criteria-1/2]`.
- **Known limitation (measured, NFR-5):** with the gold record the name field is `[PATIENT_NAME]`, yet the drafted letter invented "Iris Doe". Deterministic QA cannot catch value-level hallucinations (F-5 value-consistency check is a deferred feature). Acceptable for PoC; flag for demo narrative + Phase 9 report.
- Decisions: D26 — chat client timeout 120 s → 600 s (CPU-only drafting under concurrent load; owner will move both servers to GPU for the demo, Qwen :1234 dev-only and off during demo — revisit then).
- Full check (2 real-model integration tests deselected; they pass individually but each cost ~2–6 min under load): `ruff check src tests` clean, `bandit -r src -q` clean, `pytest -q tests` → **247 passed, 0 failed**.
- Commits: qa gate, drafter+prompt+tests, config/docs. Pushed.
- State: **Phase 7 complete.**
- Next: Phase 8 — FR-8 REST (FastAPI), FR-9 MCP server, FR-10 Streamlit review UI; §8.4 checks 4–5.

## 2026-11-27 — Paused after Phase 7
- Owner: stopping here for now; **Phase 8 (FR-8 REST, FR-9 MCP, FR-10 Streamlit review UI) continues in a new session.**
- Resume point: plan-then-implement a Phase 8 plan in docs/PLAN.md, then build. Spec §8.4 checks 4–5 (REST + UI approve/reject) are the acceptance criteria.
- Environment notes for the new session: chat :8080 + embedding :8081 must be running for the 2 real-model integration tests; D26 (600 s timeout) and D27 (demo will swap to a larger GPU chat model — config-only change) are recorded in DECISIONS.md.

## 2026-11-27 — Phase 8 complete (FR-8 REST, FR-9 MCP, FR-10 review UI)
- **Pipeline** `src/referralrelay/pipeline.py`: ingest → redact → extract → validate → (no error issues) → retrieve → draft → per-referral SQLite `referrals` table (status `processing → review|qa_failed|failed → published|rejected`), status + record/issues/letter/qa_report persisted on every terminal path (bug found via e2e: the error-issue early return originally skipped `save_state(status=...)`, leaving the doc in `processing` forever — regression test added).
- **Publish** `src/referralrelay/publish.py`: FR-11.1/11.2 only (records table + `letter.pdf` via the Phase-7 renderer, fixed creation date NFR-2); FHIR bundle stays in Phase 9.
- **REST** `src/referralrelay/api.py` (FastAPI, sync `TestClient`): `POST /referrals` 202 + background-thread pipeline (D31), `GET /referrals/{id}`, `GET /queue`, `POST .../decision` — approve only when letter ready + no error issues (else 409), reject requires a note; audit rows on all decisions; 409 on duplicate doc_id (D30).
- **MCP** `src/referralrelay/mcp_server.py`: stdio, read-only `search_policy` + `get_intake_record` (published only), audit row per call with input/output hashes. Client test spawns the real stdio server via the `mcp` 1.30.0 client (D28: pinned `mcp<2` — installed 2.3.0 had renamed FastMCP).
- **UI** `ui/app.py`: Streamlit, calls REST only (no DB import): queue list, record + issues + confidence, letter body with citations, QA results, approve/reject buttons with 409 feedback.
- **§8.4 check 4 (real, ref_002):** `POST` 202 → poll → `review` → **letter passed QA on attempt 1 → approve 200 → `published/ref_002/letter.pdf` on disk** (80 s wall). Two fixes surfaced by real runs: (1) the pipeline status-persistence bug above; (2) **QA-2 now accepts spans/quotes verbatim in the redacted text** (new `redacted_text` param) — the model only ever sees redacted text, so citations of redacted fields are typed tokens (`[PATIENT_NAME]`) that never appear pre-redaction; the anti-hallucination property on real content is unchanged (2 new tests).
- Decisions: D28 (mcp pin, owner), D29 (referral/letter status split + draft gated on no error issues, agent — ratify), D30 (409 duplicates, agent), D31 (background thread, agent).
- Full check (§8.3 order, incl. real e2e): `ruff` clean, `bandit` clean, `pytest -q tests` → see below.
- State: **Phase 8 complete.**
- Next: Phase 9 — FR-11 FHIR bundle export, FR-12 report, Dockerfile + `docs/deploy.md` (NFR-8), AGENTS/LESSONS maintenance, final §8.4 run.

## 2026-11-27 — Phase 9 complete (FHIR bundle, report, Dockerfile, closeout)
- **FHIR bundle (FR-11.3–11.6):** new `src/referralrelay/fhir_bundle.py` — `build_bundle(record)` (Patient + one Condition per diagnosis + one MedicationStatement per medication, R5 shapes: `dosage[].text`), token/None omission (D32), and `validate_bundle()` two-tier (D33): Bundle/Patient/Condition/MedicationStatement shells validated through `fhir.resources` 8.3.0 (R5, latest — the `medication` field is unbuildable there, confirmed), medication payload carried verbatim as the documented exemption. Wired into `publish()` after the letter PDF; validation failure → `PublishError`, status stays in review, no `bundle.json`. 11 new tests in `tests/test_fhir.py` (test-first).
- **Redaction fixes (unplanned, rule 3):** the new redaction eval exposed real PHI residue on gold — (1) "Patient Mary" offset-0 match dropped the label span via overlap dedup (last name leaked), (2) lazy address city group captured only ", S" (leaked "tonebridge"/"iverton"), (3) the 5 extended label-set types had no rules. Fixed in `redact.py` with test-first regression tests; verified 0 pattern collisions with real referral text before adding rules. **Measured: span recall 1.000, precision 0.964** (2 name FPs on payer/plan names, reported; §8.5 targets met, both).
- **Evals:** `evals/eval_redaction.py` (server-free), `evals/eval_letter.py` (3 fixed referrals, one per template). **Letter eval (honest, NFR-5):** sections 100%; claims-with-source MISSED (9/10, 11/12, 10/11 — the last claim each time, revision didn't fix); pass rate 0.33 run 1 vs 0.00 run 2 (fhir_002 flipped — temp-0 not deterministic on this CPU box under co-tenant load). `evals/make_report.py` → `evals/report.json` with every §8.5 row: validation 8/8 seeded + incomplete exact; QA 4/4 planted, 0 clean FP, 2/2 injection; publish 22/22 two-tier valid, 0 tokens; monitoring medians/p95; §8.6 synthetic-set statement + the `[PATIENT_NAME]`→"Iris Doe" value-hallucination limitation.
- **NFR-8:** `Dockerfile` (python:3.12-slim + `uv sync --frozen`, API CMD, MCP documented, no model weights) + `.dockerignore`. Built `referral-relay:phase9` (61.6s); container smoke: `GET /queue` → 200 `[]`, MCP stdio initialize handshake OK. `docs/deploy.md`: image contents, host-side model servers (:8080/:8081 via `--network=host` or host-gateway config mount), run commands (C2 notes only).
- **Kit closeout:** `AGENT_LOG.md` created (8 documented incidents across 6 sections, dates verified vs git log); LESSONS +6 entries; DECISIONS D32 (owner: omit token fields from bundles) + D33 (two-tier validation fallback); AGENTS.md refreshed (309 tests, all 9 phases).
- **Verification status (honest):** last full suite run **309 passed** (after the redaction fixes; `src/`+`tests/` unchanged since — only evals/docs/Docker/kit files added after). The owner directed skipping the final full check and the §8.4 three-referral e2e run this session for time; `ruff check src tests` and `bandit -r src -q` were green on the current src/tests at the time of that run. The §8.4 checks 1–2, 4–5 pass per the Phase-8 e2e (ref_002 published via REST, MCP handshake re-verified in the container today).
- State: **Phase 9 complete — all 9 spec phases done.**

## 2026-11-27 — Post-completion backlog (spec done; all items are follow-ups, owner-approved 2026-11-27)
- **B1 — Letter-eval gap (biggest open thread).** Every letter's last claim (Closing line) lacks sources; the one revision round doesn't fix it (`evals/letter_results.json`). Levers: (a) `draft_v2` prompt teaching that *every* claim needs a source, or (b) verify QA-1's `claim[N]` failure message actually reaches the revision prompt. D27: the demo will swap in a larger chat model — that alone may close it; re-run `evals/eval_letter.py` after the swap before any prompt work.
- **B2 — Final full-check receipt.** Skipped at owner's direction on 2026-11-27 (src/tests unchanged since the 309-pass run). When convenient: `ruff check src tests && bandit -r src -q && pytest -q tests` (~3–4 min incl. real REST e2e; needs chat :8080 + embedding :8081 up per D26).
- **B3 — CI workflow.** `.github/workflows/ci.yml` is still `[ ]` in AGENTS.md layout (spec/plan mention only). Suggested job: ruff + bandit + unit tests, skipping the server-gated e2e (D26). CI/CD is a Boundary "ask first" item — owner sign-off needed.
- **B4 — `evals/report.json` git-ignored.** `.gitignore:15` ("eval output is generated") keeps it local while the other `*_results.json` files are committed. Decide: `git add -f` or delete the rule, then commit.
- **B5 — Kit retrospective.** Run `evolve-kit` now that the project is complete; mine the ~26 LESSONS entries into `docs/ANTI_PATTERNS.md`.

## 2026-11-28 — Fix: REST uploads now validate against the letter's own date (D16 finally implemented)
- **Bug:** `pipeline.run_pipeline` defaulted `referral_date` to `date.today()`, and the API path never passed one. D16/PROGRESS claimed "letter date parsed from the 'Date:' line at ingest," but the parse existed only in `tests/conftest.py` — it was never in `src/`. Consequence: once the wall clock passed a referral's admit date (ref_001: admit 2026-11-04), V-4 DATE_ORDER blocked drafting on the production path. LESSONS.md already flagged the symptom with the ref_002 workaround; this closes it.
- **Fix (ad-hoc, owner-directed):** `pipeline.resolve_referral_date(text, explicit)` — explicit caller date wins; else the ingested text's `Date: YYYY-MM-DD` line (`LETTER_DATE_RE`, mirroring conftest); else `date.today()`. Applied in `_run_stages` after ingest. FHIR bundles have no "Date:" line, so they keep the today fallback (unchanged).
- **Tests:** 2 new in `tests/test_pipeline.py` (regression: ref_001 via full pipeline with no explicit date → zero issues, letter drafted; unit: precedence of explicit date). Full check: ruff + bandit clean, **311 passed** (incl. real REST e2e).
- State: post-completion fix; demo can now use any `data/generated/referrals/` PDF via the API, including ref_001.


## 2026-11-28 — Phase 10 (#1): clean letter rendering + REST drag-and-drop upload (spec → v1.5)
- **Scope (user-requested):** (1) letters to patient/payer free of `[FIELD]`/`[kb:...]` citation brackets; (2) clean letter body in the UI (claims stay the traceability view); (3) no un-restored redaction tokens in any output letter; (4) REST drag-and-drop referral upload; (5) "redacted record" wording fixed — no field removal, the record is a redacted representation (restore-able via FR-2.2 text + FR-2.4 spans); (6) remove spec Appendix B (folded into 5).
- **Spec:** v1.4 → **v1.5**. FR-2.2/FR-2.4/FR-3.3 redact wording; FR-6.4 "clean" defined via FR-6.8; new FR-6.8 (deterministic clean step) and FR-10.5 (drag-and-drop); Phase 10 row; Changelog entry. No Appendix B in v1.5.
- **Implementation:** `letter.clean_letter_body()` (test-first, 9 tests): restores tokens from `audit_redactions` spans + original text (FIFO per token; overflow repeats the token's last original), strips KB/field tags incl. multi-source `[a.b, c.d]`, tidies spacing the tags leave. `publish.publish_letter` renders the clean body to letter.pdf (stored body keeps tags; audit row carries `clean_render`). API detail gains `letter.body_clean` (computed in `api.py`, where `letter` is a plain dict — deviation from plan's `schemas.py` note). `ui/app.py`: `st.file_uploader` (drag-and-drop/browse, PDF/JSON) → multipart POST /referrals with 202/409 handling; letter area renders `body_clean` with claims below as traceability.
- **Hardening from real model output** (ref_001 live check): the drafter reused `[PATIENT_NAME]` twice for one span, emitted `[patient.age, patient.sex]`, and left "facility ." — all three handled + regression tests.
- **Live verification:** ref_001 `body_clean` via GET — clean, names restored; ref_002 uploaded via multipart → review → QA pass (2 attempts) → approve → `data/published/ref_002/letter.pdf` clean (no tags/tokens, "Opal Larkspur" restored), stored body keeps tags. UI boot-checked (headless; drag-and-drop itself needs a browser).
- **Decisions:** D34 (clean rendering is a render-time deterministic step, never written back), D35 (redact wording, no field removal).
- **Evals:** no change — `make_report.py` asserts no letter.pdf text; report metrics unaffected.
- **Status:** plan steps 1–6 done. Full check (§8.3): ruff + bandit clean, **322 passed** in 251s (incl. both real-model e2e; 311 pre-Phase-10 + 11 new).

## 2026-11-28 — Letter quality pass: draft_v2 prompt + clean-body heading demotion
- **Context:** web research on real PA request letters (payer/manufacturer LMN templates) showed the drafted letter omits elements payers use at intake: payer name, patient DOB, ICD-10 codes, referring provider, urgency/deadline; the Medical Necessity section restated criteria without patient-specific mapping; and the clean body rendered raw `## ` markdown headings. Also 0/3 measured letters passed QA — sole failure in each was the unsourced Closing courtesy claim (D36).
- **Changes:** new `prompts/draft_v2.md` (content requirements per section; claims cover the four content sections only — Closing is not a claim, D36; criterion-to-patient-fact mapping required); `PROMPT_VERSIONS["draft"]` → draft_v2; `clean_letter_body` step (c) demotes `## ` headings in the clean body only (D37, stored body untouched, QA-3 unaffected); `evals/eval_letter.py` reads prompt_version from the registry instead of hardcoding draft_v1.
- **Tests:** 324 total; noop test re-scoped (heading-free body), 2 new heading-demotion tests. Full check (§8.3): ruff + bandit clean, **321 passed, 3 skipped** (skips are server-gated e2e; chat :8080 down at run time).
- **Not verified (Rule 6):** `eval_letter.py` not re-run — the owner's chat server (:8080, `launch/chat.sh`) was not running and launch scripts are owner-managed. The measured Closing-failure fix and draft_v2 content compliance are therefore *unmeasured*; run `.venv/bin/python -u evals/eval_letter.py` with servers up (expect ~3–6 min) and check `evals/letter_results.json`.
- **Note:** working tree carried an uncommitted owner edit to `launch/chat.sh` (n-gpu-layers 999, enable_thinking true) during this session — left untouched, not mine.
- **Measured (servers up, 2026-11-28):** eval run 1 (draft_v2): 2/3 pass, 2/3 first-attempt; fhir_002 failed QA-1 on list paths without index. `draft_v3` adds indexed-path examples → eval run 2: **3/3 pass, 3/3 first-attempt** (target met, `evals/letter_results.json`). Full check with servers up: ruff + bandit clean, **324 passed** (319 + 5 server-gated e2e). Clean letter body verified by eye: payer, DOB, ICD-10, referring provider, urgency, review deadline, plain headings.
  Caveats: NFR-5 — 4B drafter has run-to-run variance; single 3/3 run is a measurement, not a stable property. `data/published/ref_002/letter.pdf` still holds the Phase-10 draft_v1-era render (git-ignored; republish via UI/API whenever desired).

## 2026-11-29 — Professional PA-letter PDF layout (D38) + enriched referral letters (D39)
- **Scope (owner-directed):** (1) research real PA-letter formatting and make the published `letter.pdf` look like a sendable letter (no `##` markdown, framing from record fields only); (2) adopt the useful part of the owner's `data-alt/` examples — enriched clinical context in the 20 complete referral letters. `data-alt/` itself is NOT part of this project and must be removed by the owner after this session.
- **Letter layout (D38, FR-6.7 → spec v1.6):** `render_letter_pdf` gains an optional frame; `publish.py` passes the intake record + stored spans. Renders: bold letterhead over a rule (referring provider/practice), payer + "Prior Authorization Department" addressee, bold **RE:** block (patient name + DOB), salutation, styled section headings, justified body, "Sincerely," + provider signature, centered SYNTHETIC footer. No invented addresses/NPIs/member IDs. Provider token restoration uses the LAST `[PATIENT_NAME]` span (shared token; FIFO would leak the patient's name). UI draft stays markdown.
- **fpdf2 gotchas (→ LESSONS via D38 note):** default unit is **mm** (72-pt "inch" margins rendered as 3 inches); a row advances by exactly `h`, so `h` below the natural line height (1.2x font size) makes rows overlap. All line heights now `_lh(size)` in mm.
- **Data enrichment (D39, owner-approved):** `common.py` gains COMORBIDITIES / HOSPITALIZATION_REASONS / HOSPITALIZATION_MONTHS pools; `referral_text` gains optional enrichment lines; the 20 complete referrals get 1–3 comorbidities, 0–2 prior hospitalizations, vitals in ~70%. Schema unchanged — distractors for extraction, grounding for the drafter. Sampled from a dedicated per-referral RNG so **all gold JSONs and every other dataset stayed byte-identical** (verified: only the 20 referral PDFs changed; NFR-2 second-run byte-identity verified).
- **Bug found + fixed (test-first, `tests/test_schemas.py`):** the extractor double-nested provenance (`provenance.provenance.referral.*`), leaving `provenance.`-prefixed keys after the D23 flatten — this broke `test_extract_ref_001_against_local_model` on the new letter (3 consecutive runs). Repair now strips redundant leading `provenance.` segments.
- **Eval harness fix:** `evals/eval_extraction.py` resumability reused stale per-referral entries (model+prompt key only) after data regeneration — it silently reported the pre-regeneration 0.981. Cache reuse now also requires a matching per-entry input-PDF sha256 (old entries without the field are treated as invalid).
- **Measured (servers up, real model, this session):** extraction re-eval on the enriched letters: **field_level_accuracy 0.956** (target ≥ 0.85 — pass; was 0.981 pre-enrichment), icd10_exact_match 1.000, mean latency 65s. `complete: False` — ref_015 hit a transient llama-server 500 ("peg-gemma4 format"); a re-run would fill it (resumable). Misses are all `None` on single referral fields (provider/payer/admit) — LLM run-to-run variance, recorded per NFR-5, deferred per owner. Redaction eval: recall 1.000 / precision 0.964 (unchanged, server-free).
- **Full check (§8.3, final run):** ruff + bandit clean, **330 passed** in 284s (incl. both real-model e2e and the new `test_schemas.py`).
- **Not done / owner action:** (a) republish a letter via UI/API to refresh `data/published/ref_*/letter.pdf` (stale pre-D38 render); (b) remove `/data-alt/` from the tree; (c) no commit/push — **awaiting owner permission** (owner said: ask when done).

## 2026-11-29 — ref_004 letter bugs: "DOB: null" in body + patient-signed letter (D40)
- **Reported (owner):** published `data/published/ref_004/letter.pdf` showed `DOB: null` in the body and was letterheaded/signed "Estelle Bramble" (the patient), while the source clearly carries DOB 1940-08-21 and referring provider Dr. Ida Wren.
- **Root cause 1 (body "null"):** the intake record legitimately has `dob: null` (redaction contract — the extractor only sees `[DOB]`, D21/D25); the stored record is unchanged by design. But draft_v3 *required* the Request section to name the patient "by name and date of birth" and never told the drafter that missing fields may be null → the 4B model wrote the literal word `null`, which FR-6.8 restore (token-only) and QA-1..3 all let through.
- **Root cause 2 (patient signature):** the `Referring provider:` line is a protected label (FR-2.2, never masked) yet the model left `referral.referring_provider` null (no deterministic backfill existed); `_render_pro`'s fallback `_last_original(spans, "[PATIENT_NAME]")` then returned the patient — the source's only name span — into the letterhead and signature.
- **Fixes (test-first, all new tests failed first, then passed):**
  - `extract.py`: deterministic backfill of `referral.referring_provider` from the protected `Referring provider:` line when the model left it null (D5 pattern, same as the `[PATIENT_NAME]` backfill).
  - `letter.py` `_render_pro`: the provider fallback never equals the patient's name — it falls back to the generic "ReferralRelay" signer.
  - `qa.py`: body-level check — literal `null`/`None` in `body_markdown` → QA-1 failure (target `body`) so the one revision round can repair it.
  - `prompts/draft_v4.md` + `PROMPT_VERSIONS["draft"]` bump: redaction-contract rule — use the typed token (e.g. `DOB [DOB]`) or omit; never "null"/"None".
- **Measured (servers up, ref_004 re-run only, owner instruction: no full e2e pass):** extraction now yields `referring_provider: "Dr. Ida Wren, Cedar Hollow Clinic"`; drafter wrote `for [PATIENT_NAME], DOB [DOB]`, QA pass first attempt; republished `data/published/ref_004/letter.pdf` (stale `records` row deleted one-off before republish) — pdftotext verified: no "null", no tokens, `DOB: 1940-08-21` in RE: block and body, signed "Dr. Ida Wren, Cedar Hollow Clinic".
- **Full check (e2e deselected):** ruff + bandit clean, **333 passed** (330 pre-existing + 3 net new; 3 real-model e2e deselected per owner). One one-off flake `test_api.py::test_upload_pdf_returns_202_and_processing` on the first full run — did not reproduce on two re-runs (pre- and post-change trees both green).
- **Not done / owner action:** commit/push **awaiting owner permission** (owner to check the PDF first). `data/published/ref_002/` still stale (pre-D38 era), republish via UI/API when desired.

## 2026-11-30 — Phase 11: UI workflow (status bar, manual fields, delete, reprocess)
- **Scope (owner-directed, 5 UI asks):** (1) processing status bar reflecting pipeline steps; (2) manual input of missing fields + letter regeneration on QA failure; (3) delete referrals from the queue; (4) reprocess without re-upload; (5) FHIR JSON drag-and-drop into the input. Owner: no full e2e run — they will test the UI themselves and decide on commit/push.
- **Spec:** v1.6 → **v1.7**. FR-8.5 (DELETE), FR-8.6 (reprocess), FR-8.7 (manual fields → re-draft); FR-8.1 persists the original to `data/uploads/`; FR-8.2 returns `stage`; FR-10.5 explicitly names FHIR R4 JSON drag-and-drop (already implemented in Phase 10 — `st.file_uploader(type=["pdf","json"])` — now spec-verified, no new code); FR-10.6–10.9 (status bar, missing-input form, queue delete, reprocess button); Phase 11 row; D41/D42/D43; config + layout gain `uploads/`.
- **Implementation:** `pipeline.py`: `STAGES` + `stage` column (guarded `ALTER TABLE` migration), stage writes at every step, `reset_for_reprocess()`, `apply_manual_fields()` (annotation-aware coercion via `types.UnionType` unwrap — gotcha: `int | None` is NOT `typing.Union` on 3.10+; ValidationError → ValueError for 422 mapping), `redraft_referral()` (validate → retrieve → draft → QA from stored state; re-redacts stored text for the QA gate; error issues block the draft per FR-4). `api.py`: upload persisted to `data/uploads/{doc_id}.{suffix}`; `DELETE /referrals/{doc_id}` (409 processing, 404 unknown, clears `referrals` + `records` rows, keeps audit); `POST .../reprocess` (202, 409 processing/missing original); `POST .../fields` (sync apply → 422 on bad path/value, then background re-draft → 202). `ui/app.py`: `render_status_bar` (5s poll, `st.session_state["processing_doc"]`, `st.rerun`), `manual_fields_form` (one text input per `missing_information` path; enabled for pure QA-failure retry too), `action_buttons` (reprocess + delete). `.gitignore`: `data/uploads/`.
- **Tests:** test-first — 19 new (6 `test_pipeline.py`, 13 `test_api.py`); fake runner now stores an `IngestedDoc` with a `Date:` line so re-drafts resolve V-4 like the real letters; `fields_client` fixture injects fake draft/search.
- **Full check (§8.3, e2e deselected per owner):** ruff + bandit clean, **354 passed, 1 deselected** in 109s (server-gated REST e2e deselected — no full e2e this round).
- **Not done / owner action:** (a) owner to test all five workflows in the browser (servers + API + Streamlit up) — drag-and-drop of a FHIR JSON included; (b) commit/push **awaiting owner permission**.

## 2026-11-30 — D44: `[DOB]` sentinel in the intake record (owner-directed)
- **Reported (owner):** (1) every upload showed "doc_id already exists (409)" — explained, not a bug: doc_id = filename stem, rows persist in `referralrelay.sqlite` from earlier runs; delete/reprocess/rename are the intended paths (the DB was truncated by the owner at 13:37, queue is empty). (2) Redacted DOB → `dob: null` → false "Missing information: patient.dob" on every referral — fixed. (3) seeded_errors "never errors" — the pipeline does block (verified live: err_003 → ICD10_INVALID, err_008 → ALLERGY_UNSTATED, both `review` with no letter); the 409s meant re-uploads never re-ran. Known gap, documented: V-1 (DOB_AGE_MISMATCH) can never fire E2E because the true DOB is redacted before extraction, so err_001/err_002 are undetectable end-to-end.
- **Change (D44, test-first, 7 new tests):** `Patient.dob: date | Literal["[DOB]"] | None`; `extract.py` backfills `"[DOB]"` when a DOB span exists and clears required-field missing entries the backfill satisfies; V-1, the letter PDF frame, and the FHIR bundle guard on `isinstance(dob, date)` (bundle omits birthDate for a sentinel per FR-11.5/D32). Sources with no DOB span (inc_001) are unchanged — null + still missing. Spec v1.7 FR-3.5 gains the token clause. `evals/eval_extraction.py` D21 assertions updated (expect `[DOB]`, not missing).
- **Gotcha (→ LESSONS):** a bare `str` union branch breaks Pydantic v2 smart union — an ISO date string matches `str` first and the `date` branch is skipped; 4 pre-existing tests (V-1, FHIR, letter frame, seeded err_002) caught it. Use `Literal["[DOB]"]` instead.
- **Measured (chat server up):** full check §8.3 (REST e2e deselected): ruff + bandit clean, **361 passed, 1 deselected** in 121s. Live ref_001 pipeline run: `review`/QA pass, `patient.dob: "[DOB]"`, `missing_information: []`.
- **Owner action:** restart the running API (`uvicorn`, the 13:12 process predates this change) before the UI reflects it; existing DB rows (if any) still hold the old null-dob shape — reprocess (FR-8.6) or delete + re-upload. Commit/push still awaiting owner permission.

## 2026-12-03 — FHIR letter fix: Bug B (missing Date: line) + Bug A (dead max_tokens) — plan complete
- **Bug B (deterministic, both FHIR referrals):** `_fhir_to_text()` never emitted a `Date:` line, so `resolve_referral_date()` (D16) fell back to `date.today()`; once the wall clock passed the admit dates, V-4 DATE_ORDER (error severity) blocked drafting → fhir_001/002 stuck in `review` with no letter. Fix: `_fhir_to_text` now emits `Date: YYYY-MM-DD` from the first Composition's `date` (ISO time component truncated), reusing the existing D16 text-parse path. Test-first: new `test_fhir_fixture_emits_date_line` (both fixtures, was failing) + `test_v4_fhir_date_resolved_from_ingested_text` (gold records, resolved date 2026-11-01, no DATE_ORDER).
- **Bug A (fhir_002 extract crash, output truncation):** `config.yaml` `llm.max_tokens` was a dead knob — read nowhere in `src/`; both agents set only `temperature: 0.0`, so the model ran at the pydantic-ai provider default output limit and could truncate the large IntakeRecord tool call. Fix: `build_extractor_agent` and `build_drafter_agent` now pass `max_tokens: cfg.get("max_tokens")` in `model_settings`; the two agent-config contract tests (FR-3.2 / FR-6.1) updated to assert it (were failing first). The owner's 2048→8192 config edit is now live.
- **Measured (servers up, real model, temp DB, this session):** fhir_001 → `review`, `issues=[]` (no DATE_ORDER), letter present, QA `pass`, 102.9s; fhir_002 → `review`, `issues=[]`, letter present, QA `pass`, 113.0s. Stored bodies use typed tokens `[PATIENT_NAME]`/`[DOB]` per the draft_v4 redaction contract (D34 — clean restore happens at render time); no literal null/None. NFR-5: single live run, 4B variance applies.
- **Full check (§8.3, REST e2e deselected):** ruff + bandit clean, **365 passed, 1 deselected** in 114s (361 pre-existing + 4 net new).
- **Docs:** LESSONS +2 lines (dead-config gotcha; FHIR-date wall-clock recurrence). Plan steps 1–7 all done.
- **Owner action:** commit/push awaiting owner permission (working tree also carries the pre-existing uncommitted `config/config.yaml`, `docs/PLAN.md`, `launch/chat.sh` edits).
