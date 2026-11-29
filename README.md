# ReferralRelay

Converts unstructured pre-admission referrals (PDF or FHIR R4 JSON) into a validated intake record with source-backed provenance, and drafts a prior-authorization letter grounded in a local policy knowledge base.

> **Reference implementation, not for production use.** All data is synthetic: seeded generators, fictional names and payers, no real patient data anywhere in the repo.

## About

ReferralRelay is a self-contained reference implementation of a clinical intake pipeline. A referral document is ingested (PDF text or FHIR R4 JSON), redacted of PHI, then extracted into structured intake fields by an LLM agent. Each field carries a source citation; deterministic validators check the record; a retrieval layer grounds the output in a small local policy KB; a drafting agent writes a PA letter, and a deterministic QA gate rejects it before human review unless it passes. Approval publishes the record as a FHIR R4 bundle.

Everything runs on one machine with no external services: local `llama-server` inference (Gemma 4 for chat, EmbeddingGemma 2 for embeddings), ChromaDB, and SQLite. Three interfaces expose the same pipeline: a FastAPI REST API, an MCP server over stdio, and a Streamlit review UI.

## Table of Contents

- [Prerequisites](#prerequisites)
- [Install](#install)
- [Usage](#usage)
- [Testing](#testing)
- [Project layout](#project-layout)
- [Contributing](#contributing)
- [License](#license)

## Prerequisites

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- [llama.cpp](https://github.com/ggml-org/llama.cpp) installed, with `llama-server` on `PATH`
- Model weights placed in `models/` (the repo does not download them)

## Install

```bash
uv sync                    # creates .venv/

# Start the model servers (separate terminals)
launch/chat.sh             # chat model on 127.0.0.1:8080
launch/embedding.sh        # embedding model on 127.0.0.1:8081

# Verify
curl localhost:8080/v1/models
curl localhost:8081/v1/models
```

All URLs, ports, and paths live in one config file: `config/config.yaml`.

## Usage

### Review UI (primary workflow)

```bash
.venv/bin/uvicorn referralrelay.api:app_for_config --port 8000   # terminal 1
.venv/bin/streamlit run ui/app.py                                # terminal 2
```

Drag and drop a PDF or FHIR R4 JSON file into the UI, wait for the pipeline to finish (local inference takes minutes), review the extracted record and drafted letter, then approve or reject. The UI talks to the REST API only.

### REST API

| Endpoint | Description |
| --- | --- |
| `POST /referrals` | Upload a PDF or FHIR JSON; returns `202` with a `doc_id` once the pipeline starts |
| `GET /referrals/{doc_id}` | Full stored state (poll until processing completes) |
| `GET /queue` | Referrals awaiting review, oldest first |
| `POST /referrals/{doc_id}/decision` | Approve or reject; approval publishes the FHIR R4 bundle |

### MCP server

```bash
.venv/bin/python -m referralrelay.mcp_server   # stdio
```

Exposes two tools: `search_policy(query, top_k)` against the local policy KB, and `get_intake_record(doc_id)` for a stored intake record.

## Testing

```bash
.venv/bin/ruff check src tests && .venv/bin/bandit -r src -q && .venv/bin/python -m pytest -q tests
```

`evals/` contains the evaluation scripts (extraction, retrieval, redaction, letter QA). `evals/make_report.py` aggregates their measured results — including missed targets — into `evals/report.json`.

## Project layout

- `src/referralrelay/` — pipeline modules and the REST/MCP interfaces
- `ui/app.py` — Streamlit review page
- `config/config.yaml` — single config file (URLs, ports, sampling, paths)
- `data/` — synthetic data generators and outputs, policy KB
- `launch/` — model server launch scripts
- `models/` — local GGUF weights (not committed)
- `tests/`, `evals/` — test suite and evaluations
- `ReferralRelay_SPEC.md` — the specification this project is built to; source of truth on any conflict with this file

## Contributing

Single-user reference implementation. No external contributions.

## License

UNLICENSED.
