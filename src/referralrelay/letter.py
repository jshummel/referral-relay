"""FR-6 drafter agent (spec §5.6, §9 Phase 7).

A Pydantic AI agent (output_type=DraftLetter, temperature 0, bounded
output-validation retries) writes the prior-authorization letter from the
validated record, the retrieved policy chunks, and the template. `draft_letter`
runs the deterministic QA gate after each attempt (FR-7): one revision round
with the structured failure list and the prior draft (FR-6.5), no third
attempt (FR-6.6). `render_letter_pdf` renders the final letter with fpdf2
(FR-6.7, deterministic output).
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from fpdf import FPDF
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.models.openai import OpenAIChatModel

from referralrelay import audit, llm
from referralrelay.llm import (
    load_config,
    make_chat_model,
    prompt_text,
    run_agent,
)
from referralrelay.qa import REQUIRED_SECTIONS, run_qa
from referralrelay.schemas import DraftLetter, IntakeRecord, QAReport, RetrievedChunk

PDF_CREATION_DATE = "2026-11-27 00:00:00"  # fixed for NFR-2 byte-determinism

# FR-6.8 (spec v1.5): citation tag shapes stripped from the clean body.
# KB keys: kb:{doc_id}#{section}. Field paths: lowercase dotted segments with
# optional [n] indices, as in intake field paths (e.g. patient.medications[0].drug).
# The drafter may cite several paths in one bracket: [patient.age, patient.sex].
_FIELD_PATH = r"[a-z][a-z0-9_]*(?:\.[a-z0-9_]+|\[\d+\])+"
_KB_TAG_RE = re.compile(r"\[kb:[A-Za-z0-9_-]+#[A-Za-z0-9_-]+\]")
_FIELD_TAG_RE = re.compile(
    rf"(?<![\w.])\[(?:{_FIELD_PATH}(?:,\s*{_FIELD_PATH})*)\](?![\w])"
)
_SPACE_BEFORE_PUNCT_RE = re.compile(r" +([.,;:!?)])")
_MULTI_SPACE_RE = re.compile(r" {2,}")
_MD_HEADING_RE = re.compile(r"(?m)^## +")


def _restore_phi(body: str, ingested_text: str, spans: list) -> str:
    """Replace each redaction token with the original value at the stored
    span offsets (FR-2.4); later occurrences of a token take the next span
    of that type in offset order. Unmatched tokens are left as-is."""
    queues: dict[str, list[str]] = {}
    for span in sorted(spans, key=lambda s: (s.start, s.end)):
        original = ingested_text[span.start:span.end]
        if original:
            queues.setdefault(span.token, []).append(original)
    if not queues:
        return body
    token_re = re.compile(
        "|".join(re.escape(token) for token in sorted(queues, key=len, reverse=True))
    )
    # The model may reuse a placeholder more often than the source has spans
    # (e.g. [PATIENT_NAME] twice, one span); overflow occurrences repeat the
    # last original value of that token type.
    last_values = {token: queue[-1] for token, queue in queues.items()}

    def replace(match: re.Match) -> str:
        queue = queues[match.group(0)]
        return queue.pop(0) if queue else last_values[match.group(0)]

    return token_re.sub(replace, body)


def clean_letter_body(body: str, ingested_text: str, spans: list) -> str:
    """Deterministic clean letter body (FR-6.8, spec v1.5).

    (a) restores each redaction token from the stored original text using the
    stored span offsets, (b) strips citation brackets (KB keys and dotted
    intake field paths), and (c) demotes the `## ` markdown headings to plain
    text (D37) so the rendered letter reads as a letter, not markdown.
    Non-citation brackets are untouched. The stored `body_markdown` is never
    modified — cleaning happens at the output boundary only, so QA, audit,
    and traceability keep operating on the unchanged, cited body.
    """
    restored = _restore_phi(body, ingested_text, spans)
    stripped = _FIELD_TAG_RE.sub("", _KB_TAG_RE.sub("", restored))
    # Tags are removed in place; tidy the spacing they leave behind.
    stripped = _MULTI_SPACE_RE.sub(" ", stripped)
    tidied = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", stripped)
    return _MD_HEADING_RE.sub("", tidied)


class DrafterDeps(BaseModel):
    """Agent deps: record + chunks (only record/chunk text may reach the model)."""

    record_json: str
    chunks_md: str
    template_id: str


@dataclass
class DraftResult:
    """Final letter, every attempt, and the last QA report (FR-6.5/FR-6.6)."""

    letter: DraftLetter
    attempts: list[DraftLetter]
    final_report: QAReport
    status: str  # "pass" | "qa_failed"


def build_drafter_agent(model: OpenAIChatModel | None = None) -> Agent:
    """Build the FR-6 drafter agent (FR-6.1)."""
    cfg = load_config()["llm"]
    model = model or make_chat_model(
        cfg["base_url"], cfg["model"], cfg.get("timeout_seconds", 120.0)
    )
    agent = Agent(
        model,
        output_type=DraftLetter,
        deps_type=DrafterDeps,
        system_prompt=prompt_text("draft"),
        model_settings={
            "temperature": 0.0,
            "max_tokens": cfg.get("max_tokens"),  # output cap; prevents tool-call truncation
        },
        retries={"output": 2},
    )
    return agent


def _chunks_md(chunks: list[RetrievedChunk]) -> str:
    lines = []
    for chunk in chunks:
        lines.append(f"[{chunk.citation_key}]\n{chunk.text}")
    return "\n\n".join(lines)


def _draft_prompt(
    record: IntakeRecord,
    chunks: list[RetrievedChunk],
    template_id: str,
    *,
    failures: QAReport | None,
    prior_body: str,
    attempt: int,
) -> str:
    sections = "\n".join(f"## {name}" for name in REQUIRED_SECTIONS)
    prompt = (
        "Write the prior-authorization letter.\n\n"
        f"Intake record (JSON):\n{record.model_dump_json(indent=2)}\n\n"
        f"Retrieved policy chunks (cite by citation key):\n{_chunks_md(chunks)}\n\n"
        f"template_id: {template_id}\n"
        f"attempt: {attempt}\n"
        f"model_id: {load_config()['llm']['model']}\n"
        f"prompt_version: {llm.PROMPT_VERSIONS['draft']}\n\n"
        "Required headings, in order:\n" + sections
    )
    if failures is not None:
        prompt += (
            "\n\n## Revision\n"
            "Your previous draft failed the QA gate:\n"
            + json.dumps([f.model_dump() for f in failures.failures], indent=2)
            + "\n\nPrevious draft body:\n"
            + prior_body
            + "\n\nRewrite the letter so every failure is fixed. Keep the five "
            "required headings in order and give every claim a resolvable source."
        )
    return prompt


def draft_letter(
    record: IntakeRecord,
    chunks: list[RetrievedChunk],
    source_text: str,
    template_id: str,
    *,
    agent: Agent | None = None,
    conn: sqlite3.Connection | None = None,
    run_id: str | None = None,
    redacted_text: str | None = None,
) -> DraftResult:
    """Draft, gate, revise once, re-gate (FR-6.5/FR-6.6).

    `source_text` (pre-redaction) and `redacted_text` are used only by the
    deterministic QA gate; only the record and chunks reach the model.
    """
    cfg = load_config()["llm"]
    agent = agent or build_drafter_agent()
    prompt_version = llm.PROMPT_VERSIONS["draft"]

    attempts: list[DraftLetter] = []
    failures: QAReport | None = None
    prior_body = ""
    for attempt_no in (1, 2):
        deps = DrafterDeps(
            record_json=record.model_dump_json(indent=2),
            chunks_md=_chunks_md(chunks),
            template_id=template_id,
        )
        call = run_agent(
            agent,
            _draft_prompt(
                record, chunks, template_id, failures=failures, prior_body=prior_body, attempt=attempt_no
            ),
            deps,
            model_id=cfg["model"],
            prompt_version=prompt_version,
        )
        letter = call.data
        # Normalize model-controlled identity fields deterministically.
        letter.attempt = attempt_no
        letter.template_id = template_id
        letter.model_id = cfg["model"]
        letter.prompt_version = prompt_version
        attempts.append(letter)

        report = run_qa(letter, record, source_text, redacted_text=redacted_text)
        if conn is not None and run_id is not None:
            audit.log_event(
                conn, run_id, "draft",
                agent="drafter", model_id=call.model_id, prompt_version=prompt_version,
                token_count=call.metrics.input_tokens + call.metrics.output_tokens,
                latency_ms=int(call.metrics.latency_ms),
                decision={"attempt": attempt_no, "status": report.status},
            )
        if report.status == "pass" or attempt_no == 2:
            return DraftResult(
                letter=letter, attempts=attempts, final_report=report, status=report.status
            )
        failures = report
        prior_body = letter.body_markdown
    raise AssertionError("unreachable: loop returns on attempt 2")


def _heading(line: str) -> str | None:
    """Section heading of a body line, if any: `## Name` (stored markdown)
    or the bare required-section name (clean body, D37 demotion)."""
    s = line.strip()
    if s.startswith("## "):
        return s[3:].strip()
    if s in REQUIRED_SECTIONS:
        return s
    return None


# Core-font PDFs are limited to latin-1; the 4B drafter occasionally emits
# smart punctuation. Normalize rather than crash the render.
_LATIN1_FALLBACKS = {
    "\u2014": "-", "\u2013": "-", "\u2018": "'", "\u2019": "'",
    "\u201c": '"', "\u201d": '"', "\u2026": "...",
}


def _latin1_safe(text: str) -> str:
    for char, repl in _LATIN1_FALLBACKS.items():
        text = text.replace(char, repl)
    return text.encode("latin-1", "replace").decode("latin-1")


# fpdf2's default unit is mm, and it advances a cell/multi_cell row by exactly
# `h` — an `h` below the font's height makes consecutive rows overlap. Line
# heights are 1.2x the font size (the natural leading), converted to mm.
_PT_TO_MM = 25.4 / 72.0


def _lh(size_pt: float) -> float:
    """Line height in mm: 1.2x the font size."""
    return size_pt * 1.2 * _PT_TO_MM


def _render_body(pdf: FPDF, text: str) -> None:
    """Render the letter body: styled section headings, justified paragraphs,
    inline markdown (bold/italic) only. No markdown ever reaches the PDF."""
    for raw_line in _latin1_safe(text).splitlines():
        heading = _heading(raw_line)
        if heading is not None:
            _gap(pdf, 2.5)
            pdf.set_font("Helvetica", style="B", size=11)
            pdf.cell(0, _lh(11), heading, new_x="LMARGIN", new_y="NEXT")
            _gap(pdf, 0.5)
        elif raw_line.strip():
            pdf.set_font("Helvetica", size=11)
            pdf.multi_cell(0, _lh(11), raw_line.strip(),
                           align="justify", markdown=True)
        else:
            _gap(pdf, 2.0)


_TOKEN_RE = re.compile(r"^\[[A-Z][A-Z0-9_-]*\]$")


def _frame_value(value: str | None, ingested_text: str, spans: list,
                 placeholder: str | None = None) -> str | None:
    """Record field for the letter frame: use the value as-is when set; when
    it is a redaction token (or None, where the extractor dropped an
    unparseable token), restore the original from the stored spans via the
    token's placeholder. Returns None when no original is recoverable — the
    frame omits that line rather than leaking a token."""
    if value is None:
        value = placeholder
    if value is None:
        return None
    restored = _restore_phi(value, ingested_text, spans) if spans else value
    if restored is None or _TOKEN_RE.match(restored):
        return None
    return restored


def _last_original(spans: list, token: str, ingested_text: str) -> str | None:
    """Original text of the LAST span carrying `token` (offset order). The
    referral's provider is the last name-like span in the source, so this
    recovers the provider when its record field is a shared `[PATIENT_NAME]`
    token (FIFO restore would return the patient's name)."""
    matching = [s for s in sorted(spans, key=lambda s: (s.start, s.end))
                if s.token == token and ingested_text[s.start:s.end]]
    return ingested_text[matching[-1].start:matching[-1].end] if matching else None


def _gap(pdf: FPDF, mm: float) -> None:
    """Vertical gap in the document unit (mm). `pdf.ln()` multiplies the line
    height, which makes gaps depend on the current font — explicit units keep
    the layout stable."""
    pdf.set_y(pdf.get_y() + mm)


def _render_pro(pdf: FPDF, record: IntakeRecord, body_text: str,
                ingested_text: str, spans: list) -> None:
    """Professional PA-letter layout (FR-6.7, spec v1.6): letterhead, payer
    addressee, RE: block, salutation, body, signature block, SYNTHETIC footer.
    Framing uses intake-record fields only — nothing invented (no addresses,
    NPIs, or member IDs); record tokens are restored from the stored spans."""
    p, r = record.patient, record.referral
    name = _frame_value(p.name, ingested_text, spans, placeholder="[PATIENT_NAME]")
    if name:
        name = _latin1_safe(name)
    if r.referring_provider is None or _TOKEN_RE.match(r.referring_provider):
        # Shared [PATIENT_NAME] token: the provider is the LAST name span in
        # the source (signature/letterhead), not the first (patient).
        provider = _last_original(spans, "[PATIENT_NAME]", ingested_text)
        if provider and name and provider.strip().casefold() == name.strip().casefold():
            # The only name span in the source is the patient's — never
            # sign the letter as the patient.
            provider = None
    else:
        provider = r.referring_provider
    provider = _latin1_safe(provider or "ReferralRelay")
    payer = _latin1_safe(_frame_value(r.payer, ingested_text, spans,
                                      placeholder="[PAYER_ID]")
                         or "Prior Authorization Review")
    # D44: p.dob is a date, the "[DOB]" sentinel (restored via the spans
    # below), or None.
    dob = _frame_value(p.dob.isoformat() if isinstance(p.dob, date) else p.dob,
                       ingested_text, spans, placeholder="[DOB]")
    if dob:
        dob = _latin1_safe(dob)

    # Letterhead: provider practice, bold, over a rule.
    pdf.set_font("Helvetica", style="B", size=14)
    pdf.cell(0, _lh(14), provider, new_x="LMARGIN", new_y="NEXT")
    y = pdf.get_y()
    pdf.set_draw_color(0.25)
    pdf.set_line_width(0.4)
    pdf.line(pdf.l_margin, y + 1, pdf.l_margin + pdf.epw, y + 1)
    _gap(pdf, 6)

    # Addressee.
    pdf.set_font("Helvetica", size=11)
    pdf.multi_cell(0, _lh(11), f"{payer}\nPrior Authorization Department")
    _gap(pdf, 5)

    # RE: block (grounded identifiers only).
    pdf.set_font("Helvetica", style="B", size=11)
    pdf.cell(0, _lh(11), "RE: Prior Authorization Request",
             new_x="LMARGIN", new_y="NEXT")
    if name:
        pdf.set_font("Helvetica", size=11)
        pdf.cell(0, _lh(11), f"Patient: {name}", new_x="LMARGIN", new_y="NEXT")
    if dob:
        pdf.cell(0, _lh(11), f"DOB: {dob}", new_x="LMARGIN", new_y="NEXT")
    _gap(pdf, 5)

    pdf.set_font("Helvetica", size=11)
    pdf.cell(0, _lh(11), "Dear Prior Authorization Review Team:",
             new_x="LMARGIN", new_y="NEXT")
    _gap(pdf, 2.5)

    _render_body(pdf, body_text)

    # Signature block: the Closing section is the model's courtesy sentence;
    # the signature is the referring provider from the record.
    _gap(pdf, 5)
    pdf.set_font("Helvetica", size=11)
    pdf.cell(0, _lh(11), "Sincerely,", new_x="LMARGIN", new_y="NEXT")
    _gap(pdf, 6)
    pdf.cell(0, _lh(11), provider, new_x="LMARGIN", new_y="NEXT")

    # C4: every generated artifact is SYNTHETIC-flagged.
    _gap(pdf, 8)
    pdf.set_font("Helvetica", size=8)
    pdf.set_text_color(0.4)
    pdf.multi_cell(0, _lh(8), "SYNTHETIC document - generated by ReferralRelay from "
                         "fictional data. Not a real medical document.",
                  align="center")


def render_letter_pdf(
    letter: DraftLetter,
    path: Path,
    body: str | None = None,
    record: IntakeRecord | None = None,
    ingested_text: str = "",
    spans: list | None = None,
) -> Path:
    """Render the letter to PDF (FR-6.7, FR-6.8, spec v1.6). Deterministic:
    fixed creation date. `body` overrides the rendered text — publish passes
    the clean body (citation brackets stripped, PHI restored); the stored
    `body_markdown` keeps its inline citations. With `record`, renders the
    professional PA-letter layout (letterhead, addressee, RE: block,
    signature, SYNTHETIC footer); without it, a minimal letter (styled
    headings, justified body, no framing). Markdown headings are never
    rendered as literal `## `."""
    pdf = FPDF(format="letter")
    pdf.set_creation_date(datetime.strptime(PDF_CREATION_DATE, "%Y-%m-%d %H:%M:%S"))
    _IN = 25.4  # mm; fpdf2's default unit is mm, margins are 1 inch
    pdf.set_margins(_IN, _IN, _IN)
    pdf.set_auto_page_break(True, margin=_IN)
    pdf.add_page()
    text = body if body is not None else letter.body_markdown
    if record is not None:
        _render_pro(pdf, record, text, ingested_text, spans or [])
    else:
        _render_body(pdf, text)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))
    return path
