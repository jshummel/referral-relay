# Plan: Phase 8 — FR-8 REST API, FR-9 MCP server, FR-10 review UI

Goal: Add the three interface features on top of the finished pipeline
(Phases 1–7): a FastAPI REST API that runs the full pipeline on upload and
supports approve/reject decisions; a read-only stdio MCP server exposing
`search_policy` and `get_intake_record` with per-call audit rows; and a
Streamlit review page that talks to the REST API only. Acceptance: spec
§8.4 checks 4–5 pass (API status codes; MCP server + both tools) and
approve/reject work through the UI.

Out of scope: FHIR bundle publish (FR-11.3–11.6, Phase 9), evaluation
report, Dockerfile/deploy.md (NFR-8, Phase 9), click-to-highlight (F-4),
live editing (F-3), the `F-5` value-consistency check.

Approach:
- New `src/referralrelay/pipeline.py` orchestrates ingest → redact →
  extract → validate → retrieve → draft (+QA) for one doc, persists per-doc
  state in a SQLite `referrals` table (status, ingested pages, record,
  issues, letter, QA report, error), and logs every stage via the existing
  `audit` module. Status lifecycle: `processing → review | qa_failed |
  failed`, then decision → `published | rejected`. Letter status is
  `ready` (QA pass) or `qa_failed` — the spec's FR-8.4 wording.
- New `src/referralrelay/publish.py` (minimal, per spec §9 the FHIR half is
  Phase 9): on approve, write `records` table row with status `published`
  (FR-11.1) and render the letter PDF to `data/published/{doc_id}/letter.pdf`
  (FR-11.2). Bundle export deliberately deferred.
- `src/referralrelay/api.py`: FastAPI app factory `create_app()`.
  `POST /referrals` (PDF or FHIR JSON upload) kicks the pipeline off in a
  background task and returns 202 `{doc_id, status: "processing"}` (CPU
  runs take minutes; polling via FR-8.2 is the designed flow). `GET
  /referrals/{doc_id}` returns full state; `GET /queue` lists `review` +
  `qa_failed` oldest first; `POST /referrals/{doc_id}/decision` enforces
  approve-only-when-letter-ready-and-no-error-issues (409 otherwise),
  reject-requires-note (422), writes a `decision` audit row, and triggers
  publish on approve.
- `src/referralrelay/mcp_server.py`: official `mcp` SDK FastMCP over stdio
  with exactly two read-only tools: `search_policy(query, top_k=5)` (same
  `kb.search_policy` as FR-5) and `get_intake_record(doc_id)` (published or
  ready records only). Every call writes an audit row `stage="mcp"` with
  tool name + input/output sha256 (FR-9.5). DB path from env
  `REFERRALRELAY_DB` (default: config `paths.db`) so tests can point at a
  temp DB.
- `ui/app.py`: Streamlit page — queue list from `GET /queue`, three areas
  (source text with page numbers from stored `ingested.pages`; intake record
  with confidence, missing_information, issues; letter markdown with claim
  sources + QA report), approve/reject buttons posting to FR-8.4 (reject
  gated on a note). All access via `httpx` to the REST base URL; no
  sqlite/DB imports (FR-10.4).
- Tests first for the decision rules and pipeline state machine, then the
  API, MCP, and UI. One real-model integration test (upload ref_001 via
  REST, poll to a terminal status) mirrors the Phase-7 pattern and is
  skipif-gated on the chat server.

Files to touch:
- `src/referralrelay/pipeline.py` — new orchestrator + `referrals` table
- `src/referralrelay/publish.py` — new minimal publish (records table + letter.pdf)
- `src/referralrelay/api.py` — new FastAPI app (FR-8)
- `src/referralrelay/mcp_server.py` — new MCP stdio server (FR-9)
- `ui/app.py` — new Streamlit review page (FR-10)
- `config/config.yaml` — add `api.port` (8000) / `ui.port` (8501)
- `pyproject.toml` — MCP SDK pin (see Risks; owner decision pending)
- `tests/test_pipeline.py`, `tests/test_publish.py`, `tests/test_api.py`,
  `tests/test_mcp_server.py`, `tests/test_ui.py` — new
- `tests/conftest.py` — maybe: shared temp-DB fixture
- `docs/PROGRESS.md`, `docs/LESSONS.md`, `AGENTS.md` — closeout

Risks / unknowns:
- **MCP SDK major**: `.venv` has `mcp 2.3.0` where `FastMCP` was renamed to
  `MCPServer`; the spec (FR-9.1) names `FastMCP`, which is the canonical
  class in `mcp` 1.x. Need owner call: pin `mcp>=1.17,<2` (matches spec
  letter; downgrade via uv) vs adapt to 2.x `MCPServer` (keeps installed
  version; deviates from spec name). Plan assumes the pin; code step 4
  changes with the answer.
- Model servers (:8080 chat, :8081 embedding) are currently **down** (only
  the Qwen :1234 co-tenant runs). All unit/API/MCP/UI tests are
  server-free; the real-model integration tests skip until the owner
  starts `launch/chat.sh` + `launch/embedding.sh`.
- Background pipeline + SQLite: sqlite3 connections are per-thread; each
  background run opens its own connection (no sharing across threads).
  Single background worker is fine (single-user PoC).
- 4B model latency: full pipeline ≈ 2–6 min (extract + draft ×≤2 + embed).
  The REST integration test needs a generous poll budget (timeout 15 min).

Steps:
- [x] 1. Pin/adjust MCP SDK per owner decision; `uv sync`; import check
  (verify: `.venv/bin/python -c "from mcp.server.fastmcp import FastMCP"` or the 2.x equivalent)
- [x] 2. `pipeline.py`: `referrals` DDL + state save/load + `run_pipeline`
  orchestration; `tests/test_pipeline.py` with stubbed extract/draft (no
  model) covering: happy path → `review`, qa_failed path, redacted-blocked
  path, failure isolation (`failed` status + error recorded), audit rows
  per stage (verify: `.venv/bin/python -m pytest tests/test_pipeline.py -q`)
- [x] 3. `publish.py` minimal (records table + letter.pdf) +
  `tests/test_publish.py` (verify: `pytest tests/test_publish.py -q`)
- [x] 4. `mcp_server.py` + `tests/test_mcp_server.py`: stdio client test —
  tools listed; `get_intake_record` on a seeded temp DB (published ok,
  processing refused) server-free; `search_policy` skipif :8081 down;
  audit rows with stage=mcp + hashes (verify: `pytest tests/test_mcp_server.py -q`)
- [x] 5. `api.py` + `tests/test_api.py`: TestClient with a fake
  pipeline-runner for unit tests (202 on POST, 404 unknown doc, queue
  ordering, approve preconditions 409, reject-without-note 422, approve →
  published + letter.pdf + audit row); one skipif-gated real ref_002
  end-to-end (§8.4 check 4; ref_002 chosen because ref_001's admit date is
  in the past → V-4 DATE_ORDER error path) (verify: `pytest tests/test_api.py -q`)
- [x] 6. `ui/app.py` + `tests/test_ui.py` (compile + FR-10.4 static check:
  httpx only, no sqlite) (verify: `pytest tests/test_ui.py -q`)
- [x] 7. Full check: `ruff check src tests && bandit -r src -q && pytest -q
  tests` with servers up → 284 passed (real e2e 80–110 s, included)
- [x] 8. §8.4 check 5: MCP exercised via the real stdio client in
  `tests/test_mcp_server.py` (list_tools + both tool calls); REST e2e
  verified approve → published + letter.pdf on disk; API + UI start and
  serve (curl 200). Manual browser walkthrough deferred to the demo.
- [x] 9. Closeout: PROGRESS.md, LESSONS.md, AGENTS.md, commits (Conventional
  Commits), push

Done when: full check passes; §8.4 checks 4–5 pass (API status codes; MCP
starts + both tools respond); approve and reject work through the UI;
audit rows exist for pipeline stages, decisions, and MCP tool calls.
