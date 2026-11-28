# Deployment notes (spec NFR-8)

Reference-implementation deployment for the **API + MCP image only**. This is
explicitly **not** a production deployment path (spec §1, C1–C3): no secrets
management, no auth, no TLS, no accounts. Do not add production hardening
notes here — the spec's out-of-scope rule wins (C2).

## What the image contains

`docker build -t referral-relay:phase9 .`

- FastAPI server (`referralrelay.api:app_for_config`) on :8000
- stdio MCP server (`python -m referralrelay.mcp_server`)
- App code, `config/config.yaml`, committed data (`data/generated/`, `data/kb/`)
- Locked dependencies from `uv.lock` (`uv sync --frozen`)

Not in the image (by design): `models/` (10GB, host-side, C1 locality), the
Streamlit UI, tests, evals.

## Prerequisite: model servers (outside the container)

The container calls the chat and embedding endpoints from
`config/config.yaml` (`llm.base_url` = `http://127.0.0.1:8080/v1`,
`embeddings.base_url` = `http://127.0.0.1:8081/v1`). Those endpoints must be
served on the **host** by the owner-provided launch scripts:

```
launch/chat.sh       # llama-server, gemma-4-E4B, :8080 (full-CPU, D14)
launch/embedding.sh  # llama-server, EmbeddingGemma 2, :8081
```

`127.0.0.1` inside a container is the container itself, so the two supported
ways to reach the host endpoints are:

1. **`--network=host`** (Linux) — container and host share the network
   namespace, so `127.0.0.1:8080/8081` resolves to the host servers. This is
   the reference setup.
2. **Mount a modified config** — keep bridge networking and mount a config
   that points at the host address, e.g. on Linux
   `docker run ... -v $(pwd)/config-docker/config.yaml:/app/config/config.yaml`
   with `host.docker.internal:8080` / `:8081` (add
   `--add-host=host.docker.internal:host-gateway`).

## Run the API

```
docker run --rm --network=host -v $(pwd)/data:/app/data referral-relay:phase9
```

The `-v $(pwd)/data:/app/data` mount keeps the SQLite DB, the Chroma index,
and published artifacts across container recreation. Without it, those live
in the container's writable layer and are lost with the container.

Smoke test: `curl http://127.0.0.1:8000/queue` → `[]`.

## Run the MCP server (stdio)

The MCP server speaks stdio and is meant to be spawned by an MCP client. To
run it manually inside the image (piping JSON-RPC):

```
docker run --rm -i --network=host referral-relay:phase9 \
  /app/.venv/bin/python -m referralrelay.mcp_server
```

A long-running MCP client would point its server config at the equivalent
command (or at the container via a stdin/stdout pipe).

## Streamlit UI

Not in the image (NFR-8 scopes the image to API + MCP). Run it on the host
against the running API:

```
.venv/bin/streamlit run ui/app.py
```

## Notes

- First pipeline run inside a fresh container rebuilds the Chroma index from
  `data/kb/` (embedding server required, same as locally).
- The image is a reference build: `python:3.12-slim` + pinned `uv.lock`, no
  base-image pin beyond the official tag, no distroless/hardening measures
  (C2: out of scope).
- Synthetic data only (C4): everything served is seed-42 synthetic content;
  the DB and published outputs contain no real PHI by construction.
