#!/usr/bin/env bash
# Launch the chat model server (port 8080). Commands per spec Appendix E.
# `llama-server` is resolved from PATH (owner-managed installation, C3).
set -euo pipefail
cd "$(dirname "$0")/.."

exec llama-server \
  --model "models/llm/gemma-4-E4B-it-qat-UD-Q4_K_XL.gguf" \
  --spec-draft-model "models/llm/mtp-gemma-4-E4B-it-Q8_0.gguf" \
  --spec-type draft-mtp \
  --spec-draft-p-min 0.6 \
  --spec-draft-n-max 3 \
  --no-mmproj-offload \
  --host 127.0.0.1 \
  --port 8080 \
  --ctx-size 8192 \
  --n-gpu-layers 999 \
  --flash-attn on \
  --parallel 1 \
  --batch-size 2048 \
  --ubatch-size 512 \
  --threads 16 \
  --threads-batch 16 \
  --temp 1.0 \
  --top-p 0.95 \
  --top-k 64 \
  --no-reasoning-preserve \
  --jinja \
  --chat-template-kwargs '{"enable_thinking":false}' \
  --load-mode mlock
