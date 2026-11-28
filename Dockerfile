# ReferralRelay API + MCP image (spec NFR-8, Phase 9).
#
# Reference implementation — explicitly NOT production (spec §1, C1–C3).
#
# The image runs ONLY the FastAPI server and the stdio MCP server. The local
# llama-server model endpoints (:8080 chat, :8081 embedding) run OUTSIDE the
# container on the host (owner-managed, full-CPU, D14/D26); see docs/deploy.md
# for pointing the container at them. No model weights live in this image
# (models/ is 10GB and never committed — C1 locality).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Locked installs (NFR-3): uv reads the committed uv.lock; --frozen pins it.
# src/ and ReferralRelay_SPEC.md (the pyproject readme) must exist before
# `uv sync` because it builds the project itself via hatchling.
COPY pyproject.toml uv.lock ReferralRelay_SPEC.md ./
COPY src/ src/
RUN pip install --no-cache-dir "uv==0.10.9" \
    && uv venv .venv \
    && uv sync --frozen --no-dev

# Runtime config + committed data (seed-42 generated fixtures + policy KB).
# data/chroma and data/published are created at runtime (git-ignored locally;
# mount a volume if persistence across container recreation is wanted).
COPY config/ config/
COPY data/generated/ data/generated/
COPY data/kb/ data/kb/
RUN mkdir -p data/chroma data/published

# FastAPI on :8000 (0.0.0.0 so it is reachable from outside the container).
# Run the MCP server instead with:
#   docker run --rm -i <image> /app/.venv/bin/python -m referralrelay.mcp_server
EXPOSE 8000
CMD [".venv/bin/uvicorn", "referralrelay.api:app_for_config", "--host", "0.0.0.0", "--port", "8000"]
