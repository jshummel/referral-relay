# AGENTS.md

<!-- Loaded by Pi on every turn. Target: under ~100 lines once configured.
     Procedures live in .pi/skills, facts in docs/. This file is maintained by the agent. -->

Kit status: CONFIGURED

## Project
ReferralRelay is a self-contained reference implementation (explicitly not production) that
converts unstructured pre-admission referrals (PDF or FHIR R4 JSON) into a validated intake
record with source-backed provenance and a draft prior-authorization (PA) letter grounded in
a local synthetic policy KB, rendered tag-free for patient/payer (FR-6.8). Python 3.12 + uv, Pydantic AI agents (extractor, drafter) with a
deterministic QA gate, local llama-server inference (gemma-4-E4B chat :1234, EmbeddingGemma 2
768-dim embedding :8081), ChromaDB, SQLite, FastAPI REST, MCP server (stdio), Streamlit review
UI, FHIR R4 export. Single user: the project owner. `ReferralRelay_SPEC.md` (v1.7, 2026-11-30)
is the source of truth and overrides this file on conflict.

**State: Phase 11 (UI workflow) complete (2026-11-30) — spec v1.7: processing status bar (FR-10.6/D43),
manual missing-field input + letter regenerate (FR-8.7/FR-10.7/D42), queue delete (FR-8.5/FR-10.8),
reprocess without re-upload (FR-8.6/FR-10.9/D41), FHIR JSON drag-and-drop confirmed (FR-10.5); all 10
prior phases + post-completion letter/data pass (D38/D39/D40) done (spec §9).** Foundation, datasets,
ingest/redact/audit, extractor (accuracy 0.981), validators V-1..V-6, retrieval
(Recall@5 1.000), QA gate (QA-1..3), the FR-6 drafter, pipeline/publish + FHIR bundle
(two-tier R5 validation, D33/D32), all three interfaces, final report
(`evals/report.json`), and the Dockerfile (API + MCP image) are complete; 354 tests
pass (Phase 11, e2e deselected). 10GB of local model weights in `models/` (git-ignored). Measured letter eval
honesty note: claims-with-source target MISSED (see `evals/letter_results.json`); redaction
recall/precision 1.000/0.964 (both pass) after Phase-9 redaction fixes. Post-completion
backlog: B1–B5 at the end of `docs/PROGRESS.md`.

## Commands (status as of 2026-11-27, Phase 9)
- Install:        `uv sync` (creates `.venv/`) — verified (clean audit, 165 pkgs)
- Model servers:  `launch/chat.sh` (:8080, D14 — not spec's 1234) + `launch/embedding.sh` (:8081), owner scripts — not run by agent; verify with `curl localhost:8080/v1/models` and `:8081`
- Regenerate data: `.venv/bin/python data/generators/generate_all.py` — verified byte-identical (seed 42, NFR-2)
- Run/dev:        `.venv/bin/uvicorn referralrelay.api:app_for_config --port 8000` + `.venv/bin/streamlit run ui/app.py` (MCP: `python -m referralrelay.mcp_server` over stdio)
- Test all:       `.venv/bin/python -m pytest -q tests` — 322 passed (real-model tests, incl. the ~1–2 min REST e2e, deselect `tests/test_api.py::test_real_end_to_end_via_rest` for quick runs)
- Test one:       `.venv/bin/python -m pytest tests/<file>::<test>`
- Lint:           `.venv/bin/ruff check src tests` — verified pass
- Typecheck:      none in spec (ruff only)
- Security scan:  `.venv/bin/bandit -r src -q` — verified pass (exit 0)
- Full check (must pass before "done"): `.venv/bin/ruff check src tests && .venv/bin/bandit -r src -q && .venv/bin/python -m pytest -q tests` (§8.3 order)
- Evals:          `evals/eval_retrieval.py` (needs :8081), `evals/eval_extraction.py` (needs :8080), `evals/eval_redaction.py` (server-free), `evals/eval_letter.py` (needs :8080+:8081), `evals/make_report.py` (server-free → `evals/report.json`)

Host tools (verified 2026-11-27): uv 0.10.9, Python 3.13.12 in `.venv` (host python3.12 available),
`llama-server` on PATH (owner-managed build in ~/Applications/projects/llama.cpp), docker 29.10.1,
no `nvidia-smi` (chat runs full-CPU, D14).

## Layout (spec §7.4; `[ ]` = not yet created)
- `ReferralRelay_SPEC.md` — spec v1.6, source of truth (spec's own layout calls it `SPEC.md`)
- `docs/` — kit facts (this set) + future `deploy.md`
- `models/` — local GGUF weights; git-ignored; owner-provided; never modified
- `src/referralrelay/` — `__init__.py`, `schemas.py`, `llm.py`, `ingest.py`, `redact.py`, `audit.py`, `extract.py`, `validate.py`, `kb.py`, `qa.py`, `letter.py`, `pipeline.py`, `publish.py` (+ FHIR bundle via `fhir_bundle.py`), `api.py`, `mcp_server.py`, `prompts/` (extract_v5, draft_v1)
- `ui/app.py` — Streamlit review page (calls REST only, never the DB)
- `config/config.yaml` — single config: URLs, ports, sampling, paths (chat = :8080 per D14)
- `data/` — `generators/` (8 modules, committed), `generated/` (committed, seed 42, byte-identical), `kb/`, `chroma/` (built in Phase 6, git-ignored), `[ ]` published/ (git-ignored), `[ ]` uploads/ (git-ignored, D41)
- `tests/` — pytest, unit + integration; conftest loaders for all fixtures
- `evals/` — `eval_extraction.py`, `eval_retrieval.py`, `eval_redaction.py`, `eval_letter.py`, `make_report.py` → the matching `*_results.json` + `report.json` (measured values, including misses)
- `launch/` — owner-provided llama-server launch scripts (:8080 chat, :8081 embedding)
- `Dockerfile` — API + MCP image (NFR-8); builds as `referral-relay:phase9` (see `docs/deploy.md`)
- `[ ]` `.github/workflows/ci.yml` — CI exists only in spec/plan, not yet created
- `.pi/` — agent kit (prompts, skills)

## Working rules
1. Read before writing. Inspect relevant files and existing patterns first; match them.
2. Non-trivial change (>2 files or behavior change) → `plan-then-implement`.
3. Bug → `investigate-bug`: reproduce first, then fix. No fix without a failing test or repro.
4. Smallest change that solves the problem. No drive-by refactors or formatting churn.
5. Run the full check before claiming completion. Report real output, never a guess.
6. Never claim something works unless you ran it. If you could not run it, say so.
7. If the spec is ambiguous, ask one concise question; record the outcome in docs/DECISIONS.md.
8. Do not add dependencies without asking; pin versions in `uv.lock` (spec §10 risk mitigation).
9. Spec-first: build in spec §9 phase order. On spec/kit conflict, spec wins; log the discrepancy in PROGRESS.md.
10. Test-first (spec §8.1): for validators V-1..V-6, redaction patterns, and QA checks QA-1..QA-3, the first commit adds failing tests. Log agent-caused test-first failures in `AGENT_LOG.md` (created in Phase 9).
11. Synthetic data only (C4): seed 42, `SYNTHETIC: true` in every generated artifact, fictional names/payers only. Never put real patient data anywhere, including tests.
12. Locality (C1–C3): no network beyond model downloads; no accounts or keys; installs only inside `.venv/` and `models/`; never touch the `llama-server` installation or PATH.
13. Commits: Conventional Commits (spec Appendix D) `type(scope): imperative summary`, ≤72 chars.

## Boundaries
- Ask first: new dependencies, schema/migration changes, public API changes, deleting files, CI/CD changes.
- Never modify: `models/` (owner weights, 10GB), `launch/` (owner scripts), `uv.lock` (via uv only).
- Never commit: secrets (none should exist, C2), real PHI, `models/`, `.venv/`, `data/chroma/`, `data/published/`.
- Regenerate `data/generated/` via `data/generators/` — never hand-edit generated outputs.
- Do not edit vendored/generated files; no force-push; no destructive commands without explicit approval.

## Memory protocol
- `docs/PLAN.md` current plan | `docs/PROGRESS.md` append-only log | `docs/DECISIONS.md` why we chose X | `docs/LESSONS.md` gotchas | `docs/ANTI_PATTERNS.md` things not to do here
- Session start: read PROGRESS.md and LESSONS.md. After a milestone or at session end: append to PROGRESS.md (`/handoff`).
- When corrected by the user, or when something surprises you, add a one-line lesson to LESSONS.md.

## Skills (`/skill:<name>`; also auto-loaded by description)
bootstrap-project, evolve-kit, new-skill, plan-then-implement, investigate-bug, write-tests, refactor-safely, code-review, spike

## Self-maintenance
This kit is meant to adapt. Use `evolve-kit` to tune it from experience and `new-skill` when a workflow repeats. Never rewrite kit files wholesale; propose a diff, get approval, then apply.
