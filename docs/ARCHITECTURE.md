# Architecture
<!-- Filled by bootstrap-project from ReferralRelay_SPEC.md v1.4 (2026-11-27),
     refreshed after Phases 1-2 (2026-11-27). Spec is the source of truth; keep a map, not a manual.
     Deviations from spec live in docs/DECISIONS.md (D14 port 8080, D15 R5 FHIR validation). -->

## Purpose and scope
Reference implementation (explicitly not production): referral → prior-authorization pipeline.
Unstructured referral (PDF or FHIR R4) → PHI redaction → extractor agent → validation/triage →
dense KB retrieval → drafter agent (one revision round) → deterministic QA gate → human review
→ publish (SQLite + PDF + FHIR R4 bundle). Two Pydantic AI agents do the language work; the QA
gate and all other stages are deterministic code. Interfaces: FastAPI REST, MCP server (stdio,
read-only), Streamlit review UI.

## System diagram (spec §4)
```
Referral (PDF or FHIR R4 JSON)
   → 1. Ingest (pymupdf / fhir.resources, SHA-256)
   → 2. Redact (regex + context names, residual rescan; only redacted_text reaches models)
   → 3. Extractor agent (Pydantic AI → IntakeRecord + provenance)
   → 4. Validate (V-1..V-6) + triage (template by requested_setting; errors → review)
   → 5. Retrieve (EmbeddingGemma 2 @ :8081, ChromaDB 768-dim cosine, top 5)
   → 6. Drafter agent (Pydantic AI → DraftLetter + claims[]; 1 revision on QA failure)
   → 7. QA gate (QA-1 trace, QA-2 verbatim, QA-3 sections; deterministic, final authority)
   → 8. Review (Streamlit; approve only when ready + no error issues)
   → 9. Publish (SQLite `records`, letter.pdf, FHIR R4 bundle validated by fhir.resources)
```

## Key components (planned paths)
| Component | Path | Responsibility | Depends on |
|---|---|---|---|
| Ingest | `src/referralrelay/ingest.py` | PDF/FHIR ingestion, per-page text, SHA-256, typed errors | — |
| Redact | `src/referralrelay/redact.py` | PHI masking to typed tokens, audit rows, residual rescan (blocks on hit) | ingest |
| Extractor | `src/referralrelay/extract.py` | Pydantic AI agent → `IntakeRecord`, temp 0, 2 retries, per-field provenance | `llm.py` (chat :8080, D14) |
| Validate | `src/referralrelay/validate.py` | Rules V-1..V-6, template triage, route ready/review | `data/kb/icd10_subset.json` |
| KB/retrieval | `src/referralrelay/kb.py` | Section chunking, 768-dim embeddings, ChromaDB, top-5 with `kb:{doc}#{section}` keys | embedding :8081, `data/kb/` |
| Drafter | `src/referralrelay/letter.py` | Pydantic AI agent → `DraftLetter` + `claims[]`, inline citations, 1 revision round | `llm.py`, `kb.py` |
| QA gate | `src/referralrelay/qa.py` | QA-1/QA-2/QA-3 deterministic checks; agents cannot override it | — |
| Publish | `src/referralrelay/publish.py` | SQLite `records`, `letter.pdf` (fpdf2), FHIR bundle (validated before write — R5 package per D15) | fhir.resources 8.x |
| Audit | `src/referralrelay/audit.py` | One row per model call / tool call / human decision | SQLite |
| REST API | `src/referralrelay/api.py` | FastAPI endpoints FR-8.1–8.4, Pydantic responses | pipeline |
| MCP server | `src/referralrelay/mcp_server.py` | FastMCP over stdio; read-only `search_policy`, `get_intake_record` | `kb.py`, publish |
| Review UI | `ui/app.py` | Streamlit: queue, 3-pane view, approve/reject; calls REST only | `api.py` |
| Schemas | `src/referralrelay/schemas.py` | Pydantic v2 types at every stage boundary | — |
| Prompts | `src/referralrelay/prompts/` | Versioned system prompts; `prompt_version` audited on every call | — |
| Generators | `data/generators/` | Seed-42 synthetic datasets with ground truth (spec §7.5) | — |

## Data flow (request lifecycle)
1. `POST /referrals` → ingest → redact (rescan blocks → review `residual_phi`) → extract → validate.
2. Route `ready` → retrieve top-5 KB chunks → draft → QA gate → `ready` or (1 revision) `qa_failed`.
3. Route `review` / `qa_failed` → Streamlit queue → `POST /referrals/{id}/decision`.
4. Approve (only when ready, no error issues) → publish: SQLite row `published`, `data/published/{doc_id}/letter.pdf`, `bundle.json` (FHIR validation failure aborts and keeps in review).
5. MCP tools read the same retrieval and published/ready records; every call is audited.

## Data model / storage
- SQLite `data/referralrelay.sqlite`: `records` (status incl. `published`) and `audit`
  (`ts, run_id, stage, agent, model_id, prompt_version, input_sha256, output_sha256, token_count, latency_ms, decision`).
- ChromaDB `data/chroma/`: one collection, 768 dims, cosine; chunks carry `chunk_id/doc_id/section/text`.
- `data/kb/`: 4 synthetic policy docs (SNF, home health, IRF, mobility guidance) + `icd10_subset.json`.
- `data/generated/`: committed synthetic datasets + ground truth (seed 42).
- `data/published/{doc_id}/`: `letter.pdf`, `bundle.json`.

## External integrations
- `llama-server` (owner-managed, on PATH): chat :8080 (D14; spec said 1234) (gemma-4-E4B QAT + MTP draft model,
  text-only, no projector), embeddings :8081 (`--embeddings`, 768-dim). OpenAI-compatible endpoints.
  Launch commands in spec Appendix E; owner scripts in `launch/`. App code reads only URLs from `config/config.yaml`.
- Dockerfile (NFR-8) for API + MCP; cloud notes in `docs/deploy.md`; no cloud deployment (C2).

## Cross-cutting concerns
- Audit log: every model call, MCP tool call, human decision.
- Config: single `config/config.yaml`; no other config sources.
- Injection handling: document text is data everywhere — inside `<<<DOCUMENT_START>>>`/`<<<DOCUMENT_END>>>`;
  injection patterns logged as `injection_pattern_detected` with no effect.
- Errors: typed errors, never silent recovery (FR-1.6); issue codes route to review.

## Non-obvious constraints (spec §2, §7)
- C1 local only (no network during a run); C2 no external accounts/keys; C3 no installs outside
  `.venv/` + `models/`, never touch `llama-server`; C4 synthetic data only; C5 local inference only;
  C6 ground truth by construction.
- QA gate has final authority; a letter is `ready` only on QA pass.
- Embedding server ctx 2048 (raise if chunks exceed it); MRL truncation not used (768 fixed).
- Extraction temperature is 0 even though config default is Gemma's 1.0.
