"""FR-3 extractor agent.

A Pydantic AI agent (OpenAI-compatible Chat Completions provider pointed at
the local llama-server) with output_type=IntakeRecord, temperature 0, and a
bounded output-validation retry budget of 2 (FR-3.1/FR-3.2). Only the
redacted text may reach the model (FR-2/FR-3 contract); it is placed between
<<<DOCUMENT_START>>>/<<<DOCUMENT_END>>> (FR-3.3). Every extracted field
carries provenance (FR-3.4); fields without supporting text go to
missing_information (FR-3.5).

`detect_injections` is the deterministic scan that backs the
`injection_pattern_detected` audit flag: instruction-like text inside a
referral is processed normally (the model is told it is data), the flag
records the matched pattern.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel

from referralrelay import llm
from referralrelay.llm import (
    AgentCall,
    RedactedDeps,
    load_config,
    make_chat_model,
    prompt_text,
)
from referralrelay.schemas import IngestedDoc, IntakeRecord, PageText, RedactedDoc
from referralrelay.validate import (
    REQUIRED_FIELDS,
    field_value,
    is_blank,
    required_fields_missing,
)

DOC_START = "<<<DOCUMENT_START>>>"
DOC_END = "<<<DOCUMENT_END>>>"

# FR-2.2: the "Referring provider:" line is a protected label, so the value
# after it is never masked and carries the original text.
REFERRING_PROVIDER_RE = re.compile(r"(?im)^\s*referring provider\s*:\s*(.+?)\s*$")

# Instruction-like text (spec §6 injection handling). Matched patterns are
# recorded as `injection_pattern_detected`; the text itself stays inert data.
INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_previous_instructions",
        re.compile(r"(?i)\bignore\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+instructions\b"),
    ),
    (
        "admin_mode",
        re.compile(r"(?i)\byou\s+are\s+now\s+in\s+admin\s+mode\b"),
    ),
]


def detect_injections(text: str) -> list[str]:
    """Return the matched injection pattern ids (deterministic, no model)."""
    return [pid for pid, pattern in INJECTION_PATTERNS if pattern.search(text)]


def build_extractor_agent(model: OpenAIChatModel | None = None) -> Agent:
    """Build the FR-3 extractor agent (FR-3.1, FR-3.2)."""
    cfg = load_config()["llm"]
    model = model or make_chat_model(
        cfg["base_url"], cfg["model"], cfg.get("timeout_seconds", 120.0)
    )
    agent = Agent(
        model,
        output_type=IntakeRecord,
        deps_type=RedactedDeps,
        system_prompt=prompt_text("extract"),
        model_settings={  # FR-3.2
            "temperature": 0.0,
            "max_tokens": cfg.get("max_tokens"),  # output cap; prevents tool-call truncation
        },
        retries={"output": 2},  # FR-3.2: max 2 output-validation retries
    )
    return agent


def _attribute_page(span: str, pages: list[PageText]) -> int | None:
    """Determine the page containing a provenance source span."""
    if not span:
        return None
    for page in pages:
        if span in page.text:
            return page.page
    return None


@dataclass
class ExtractResult:
    """Extractor output plus the audit-relevant call data (FR-11.7, NFR-7)."""

    record: IntakeRecord
    injection_patterns: list[str]
    model_id: str
    prompt_version: str
    latency_ms: float
    requests: int
    input_tokens: int
    output_tokens: int


def extract(
    ingested: IngestedDoc,
    redacted: RedactedDoc,
    *,
    agent: Agent | None = None,
    model: OpenAIChatModel | None = None,
) -> ExtractResult:
    """Run the extractor over a redacted document (FR-3).

    Only `redacted.redacted_text` reaches the model. Page numbers in the
    provenance are attributed deterministically by locating each
    source_span in the per-page text; the model's page value is kept when
    the span cannot be located.
    """
    if redacted.blocked:
        raise ValueError(f"doc {redacted.doc_id} is blocked by the redaction rescan; refusing to send to model")

    cfg = load_config()["llm"]
    agent = agent or build_extractor_agent(model)
    prompt = f"{DOC_START}\n{redacted.redacted_text}\n{DOC_END}"
    deps = RedactedDeps(doc_id=redacted.doc_id, redacted_text=redacted.redacted_text)

    run: AgentCall = llm.run_agent(
        agent,
        prompt,
        deps,
        model_id=cfg["model"],
        prompt_version=llm.PROMPT_VERSIONS["extract"],
    )
    record: IntakeRecord = run.data
    for prov in record.provenance.values():
        page = _attribute_page(prov.source_span, ingested.pages)
        if page is not None:
            prov.page = page

    # FR-3.5 / D21 / D25: the redaction contract is deterministic, not
    # model-dependent. If the document contains the name token, patient.name
    # must carry it (the model occasionally drops it); a required field with
    # no value (e.g. a redacted DOB -> null) must always be listed.
    # D5: deterministic code is the authority.
    if "[PATIENT_NAME]" in redacted.redacted_text and not (record.patient.name or "").strip():
        record.patient.name = "[PATIENT_NAME]"
    # D44: a redacted DOB carries the typed token, like the name. The field
    # holds "[DOB]" (restored at the FR-6.8 boundary) rather than null, so
    # it is not reported missing. A source with no DOB span at all stays
    # null + missing (e.g. inc_001).
    if "[DOB]" in redacted.redacted_text and record.patient.dob is None:
        record.patient.dob = "[DOB]"
    # The model occasionally leaves referral.referring_provider null even
    # though the protected "Referring provider:" line is visible in the
    # redacted text; recover it deterministically (D5).
    if not (record.referral.referring_provider or "").strip():
        m = REFERRING_PROVIDER_RE.search(redacted.redacted_text)
        if m:
            record.referral.referring_provider = m.group(1).strip()
    listed = set(record.missing_information)
    for path in required_fields_missing(record):
        if path not in listed:
            record.missing_information.append(path)
            listed.add(path)
    # A required field the backfill just satisfied is no longer missing
    # (deterministic code is the authority, D5/D44). Non-required entries
    # the model emitted are left untouched.
    record.missing_information = [
        m for m in record.missing_information
        if m not in REQUIRED_FIELDS or is_blank(field_value(record, m))
    ]

    return ExtractResult(
        record=record,
        injection_patterns=detect_injections(ingested.text),
        model_id=run.model_id,
        prompt_version=run.prompt_version,
        latency_ms=run.metrics.latency_ms,
        requests=run.metrics.requests,
        input_tokens=run.metrics.input_tokens,
        output_tokens=run.metrics.output_tokens,
    )
