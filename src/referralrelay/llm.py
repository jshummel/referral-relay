"""Shared LLM plumbing (spec §7.2/§7.3, FR-3.1/FR-3.2).

The application reads only the URLs in config/config.yaml and builds
pydantic-ai V2 agents on the OpenAI-compatible (Chat Completions) provider
pointed at the local llama-server (D22). Every agent call captures latency,
token counts, model id, and prompt version for the audit log (FR-11.7,
NFR-7).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from openai import AsyncOpenAI
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

ROOT = Path(__file__).resolve().parents[2]
PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

# Versioned prompt registry: agent stage -> prompt file stem. The file name is
# the prompt version written to the audit log (NFR-2).
PROMPT_VERSIONS = {
    "extract": "extract_v5",
    "draft": "draft_v3",
}


def load_config(path: Path | None = None) -> dict:
    path = path or ROOT / "config" / "config.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def prompt_text(stage: str) -> str:
    """Return the current versioned system prompt text for an agent stage."""
    stem = PROMPT_VERSIONS[stage]
    return (PROMPTS_DIR / f"{stem}.md").read_text(encoding="utf-8")


@dataclass
class AgentCallMetrics:
    """Per-call monitoring data for the audit log (FR-11.7, NFR-7)."""

    latency_ms: float
    requests: int
    input_tokens: int
    output_tokens: int


@dataclass
class AgentCall:
    """Agent output plus audit-relevant call data (FR-11.7, NFR-7).

    Named AgentCall because pydantic_ai.run.AgentRunResult is the framework's
    run-result type.
    """

    data: BaseModel
    model_id: str
    prompt_version: str
    metrics: AgentCallMetrics
    extra: dict = field(default_factory=dict)


def make_chat_model(base_url: str, model: str, timeout_seconds: float = 300.0):
    """OpenAI-compatible Chat Completions model for the local llama-server."""
    openai_client = AsyncOpenAI(base_url=base_url, api_key="local", timeout=timeout_seconds)
    provider = OpenAIProvider(openai_client=openai_client)
    return OpenAIChatModel(model, provider=provider)


class RedactedDeps(BaseModel):
    """Agent deps: the only model-bound input (redacted text + doc id)."""

    doc_id: str
    redacted_text: str


def run_agent(
    agent: Agent,
    prompt: str,
    deps: BaseModel,
    *,
    model_id: str,
    prompt_version: str,
    extra: dict | None = None,
) -> AgentCall:
    """Run an agent and capture monitoring metrics (FR-11.7, NFR-7)."""
    t0 = time.perf_counter()
    response = agent.run_sync(prompt, deps=deps)
    metrics = AgentCallMetrics(
        latency_ms=(time.perf_counter() - t0) * 1000.0,
        requests=response.usage.requests,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
    )
    return AgentCall(
        data=response.output,
        model_id=model_id,
        prompt_version=prompt_version,
        metrics=metrics,
        extra=extra or {},
    )
