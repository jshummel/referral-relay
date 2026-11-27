#!/usr/bin/env bash
# Launch the embedding model server (port 8081). Commands per spec Appendix E.
# `llama-server` is resolved from PATH (owner-managed installation, C3).
set -euo pipefail
cd "$(dirname "$0")/.."

exec llama-server \
  --model "models/embedding/embeddinggemma-2-UD-Q4_K_XL.gguf" \
  --embeddings \
  --host 127.0.0.1 \
  --port 8081 \
  --ctx-size 2048 \
  --n-gpu-layers 999 \
  --parallel 1 \
  --load-mode mlock
