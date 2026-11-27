# Plan: Phase 7 — FR-7 QA gate + FR-6 drafter with one revision round

Goal: Replace the `qa.py` stub with the deterministic QA gate (QA-1 trace,
QA-2 verbatim, QA-3 sections) so the 9 failing test_qa tests pass, and
implement the FR-6 drafter (Pydantic AI agent, claims with sources, inline
citations, one revision round, PDF render) with an integration test against
the local chat server.

Out of scope: REST/MCP/UI (Phase 8), publish/FHIR (Phase 9), full evaluation
report (Phase 9), the F-5 value-consistency check (deferred feature), and
new generator data (injection handling is already tested in test_extract; the
drafter never sees raw referral text, only the redacted record + chunks).

Approach:
- `qa.py` — three pure deterministic checks. QA-1: every claim has ≥1 source;
  each source resolves either as an intake field path (structural walk on
  `record.model_dump()` — "path exists in the structure", so legitimately
  null fields don't fail) or as a KB citation key `kb:{doc_id}#{section}`
  checked against `data/kb/section_index.json` (no Chroma needed). QA-2:
  every `source_span` in provenance appears verbatim in `source_text` after
  whitespace normalization, plus every double-quoted substring in a claim
  text (the spec's "evidence quote in a claim"; fixtures carry no quotes,
  so this clause is a no-op on seed-42 data but implemented per spec). QA-3:
  the five `## Section` headings appear in FR-6.2 order.
- `letter.py` — drafter agent mirroring `extract.py` (V2 Agent,
  `output_type=DraftLetter`, temp 0.0, `retries={"output": 2}`, metrics via
  `run_agent`). Inputs: validated record JSON, top-k chunks with citation
  keys, template (the 5-section skeleton selected by `template_id` — the
  spec only mandates section order, so no new template files; alternatives
  rejected: template files per payer add maintenance without spec benefit).
  `draft_letter()`: draft → `run_qa` → on failure one revision call with the
  structured failure list + prior draft (FR-6.5) → `run_qa` again → status
  `pass`/`qa_failed` (no third attempt, FR-6.6). Both attempts logged via
  `audit.log_event`. `render_letter_pdf()` (FR-6.7, fpdf2, deterministic
  creation date per NFR-2).
- `tests/test_qa.py` unchanged (test-first, already committed). New
  `tests/test_letter.py`: agent-config contract + prompt version
  (server-free), PDF render (server-free, bytes contain section headings),
  one end-to-end integration test (draft ref_001, real servers; skipif
  down) asserting sections in order, claims traced, and QA gate pass or a
  documented revision.

Files to touch:
- `src/referralrelay/qa.py` — real QA-1..QA-3 (replaces stub)
- `src/referralrelay/letter.py` — new drafter + revision + PDF
- `src/referralrelay/prompts/draft_v1.md` — new prompt (version = filename, D24)
- `src/referralrelay/llm.py` — add `"draft": "draft_v1"` to PROMPT_VERSIONS
- `tests/test_letter.py` — new
- `docs/PROGRESS.md`, `docs/LESSONS.md`, `AGENTS.md` — closeout

Risks / unknowns:
- 4B model may emit claims whose sources don't resolve or skip inline
  citations → QA-1 fires; the revision round is designed exactly for this.
  If attempt 2 still fails on clean data, log to AGENT_LOG and report
  honestly (NFR-5) rather than loosening the gate.
- `DraftLetter` model validation noise (D23-style) may need a repair
  validator on claims if the model nests fields — watch the integration test.
- CPU latency: ~57 s/extract; drafting ≈ similar, ×2 with revision.
  Integration test budget accordingly.

Steps:
- [x] 1. Implement `qa.py` QA-1..QA-3 until `pytest tests/test_qa.py -q` →
      12 passed. (verify: `pytest tests/test_qa.py -q`)
- [x] 2. Full check: no regressions elsewhere. (verify: full check command,
      expect 243 passed / 0 failed)
- [x] 3. Write `tests/test_letter.py` (config contract, PDF, integration) —
      fails on missing module. (verify: ImportError/ModuleNotFound)
- [x] 4. Implement `letter.py` + `draft_v1.md` + PROMPT_VERSIONS entry until
      server-free tests pass. (verify: `pytest tests/test_letter.py -q -k "not integration"`)
- [ ] 5. Run integration test (real servers, ref_001); iterate prompt if
      attempt 1 fails QA; record outcomes honestly. (verify: integration test
      passes or documented AGENT_LOG entry)
- [ ] 6. Full check + closeout: commits, PROGRESS.md, LESSONS.md, AGENTS.md.
      (verify: full check clean)

Done when: all 12 test_qa tests pass; `draft_letter` produces a
`DraftLetter` with traced claims + citations on ref_001 (or a documented
qa_failed); full check is green.
