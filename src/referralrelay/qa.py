"""FR-7 deterministic QA gate (spec §5.8, §8.5).

Three checks, run after every drafting attempt:

- QA-1 Trace: every claim has at least one source, and every source
  resolves to an existing intake field path or KB citation key.
- QA-2 Verbatim: every provenance `source_span`, and every double-quoted
  evidence quote in a claim, appears verbatim in the source text after
  whitespace normalization.
- QA-3 Required sections: all five FR-6.2 sections present, in order.
"""

from __future__ import annotations

import json
import re

from referralrelay.llm import ROOT
from referralrelay.schemas import DraftLetter, IntakeRecord, ProvenanceField, QAFailure, QAReport

# A missing/redacted field in the intake record is null; the drafter must
# use the typed token (restored at the FR-6.8 boundary), never the words
# "null"/"None". Case-sensitive "None" to avoid flagging clinical prose
# ("allergies: none").
_NULL_LITERAL_RE = re.compile(r"\bnull\b|\bNone\b")


# FR-6.2 required sections, in order.
REQUIRED_SECTIONS = (
    "Request",
    "Clinical Summary",
    "Medical Necessity Criteria",
    "Requested Setting",
    "Closing",
)

_SECTION_INDEX_PATH = ROOT / "data" / "kb" / "section_index.json"
_PATH_TOKEN_RE = re.compile(r"[a-z_0-9]+|\[\d+\]")
_QUOTE_RE = re.compile(r'"([^"]+)"')


def _normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# QA-1: trace
# ---------------------------------------------------------------------------


def _section_index() -> dict[str, list[str]]:
    return json.loads(_SECTION_INDEX_PATH.read_text(encoding="utf-8"))["index"]


def _field_path_exists(record: IntakeRecord, path: str) -> bool:
    """Structural existence: every path token resolves against the record
    data (dict key or list index). A legitimately null leaf still counts —
    absence of the key itself is the failure mode QA-1 catches."""
    cur: object = record.model_dump()
    for token in _PATH_TOKEN_RE.findall(path):
        if token.startswith("["):
            idx = int(token[1:-1])
            if not isinstance(cur, list) or idx >= len(cur):
                return False
            cur = cur[idx]
        elif isinstance(cur, dict) and token in cur:
            cur = cur[token]
        else:
            return False
    return True


def _citation_key_resolves(key: str) -> bool:
    """`kb:{doc_id}#{section}` must point at a real KB doc and section."""
    if not key.startswith("kb:"):
        return False
    doc_id, sep, section = key[3:].partition("#")
    return bool(sep) and section in _section_index().get(doc_id, [])


def _qa1_failures(letter: DraftLetter, record: IntakeRecord) -> list[QAFailure]:
    failures = []
    for i, claim in enumerate(letter.claims):
        if not claim.sources:
            failures.append(QAFailure(check="QA-1", target=f"claim[{i}]", reason="claim has no sources"))
        for source in claim.sources:
            if source.startswith("kb:"):
                if not _citation_key_resolves(source):
                    failures.append(
                        QAFailure(check="QA-1", target=f"claim[{i}]", reason=f"KB citation key does not resolve: {source}")
                    )
            elif not _field_path_exists(record, source):
                failures.append(
                    QAFailure(check="QA-1", target=f"claim[{i}]", reason=f"source does not resolve to an intake field path: {source}")
                )
    return failures


# ---------------------------------------------------------------------------
# QA-2: verbatim
# ---------------------------------------------------------------------------


def _qa2_failures(
    letter: DraftLetter,
    source_text: str,
    provenance: dict[str, ProvenanceField],
    redacted_text: str | None = None,
) -> list[QAFailure]:
    """Spans/quotes must be verbatim in the source text OR the redacted text:
    the model only ever sees the redacted text, so citations of redacted
    fields legitimately reference typed tokens (D21/D25) that do not exist
    in the pre-redaction source."""
    failures = []
    haystacks_ = [_normalize_whitespace(source_text)]
    if redacted_text is not None:
        haystacks_.append(_normalize_whitespace(redacted_text))
    for path, entry in provenance.items():
        if not entry.source_span:
            continue
        span = _normalize_whitespace(entry.source_span)
        if not any(span in h for h in haystacks_):
            failures.append(
                QAFailure(check="QA-2", target=path, reason=f"provenance span not in source text: {entry.source_span!r}")
            )
    for i, claim in enumerate(letter.claims):
        for quote in _QUOTE_RE.findall(claim.text):
            q = _normalize_whitespace(quote)
            if not any(q in h for h in haystacks_):
                failures.append(
                    QAFailure(check="QA-2", target=f"claim[{i}]", reason=f"evidence quote not verbatim in source text: {quote!r}")
                )
    return failures


# ---------------------------------------------------------------------------
# QA-3: required sections present, in order
# ---------------------------------------------------------------------------


def _qa3_failures(letter: DraftLetter) -> list[QAFailure]:
    failures = []
    positions = {}
    for name in REQUIRED_SECTIONS:
        match = re.search(rf"^## {re.escape(name)}\s*$", letter.body_markdown, re.MULTILINE)
        if match:
            positions[name] = match.start()
        else:
            failures.append(QAFailure(check="QA-3", target=name, reason="missing_section"))
    ordered = [name for name in REQUIRED_SECTIONS if name in positions]
    if ordered and [positions[name] for name in ordered] != sorted(positions[name] for name in ordered):
        failures.append(
            QAFailure(check="QA-3", target=",".join(ordered), reason="sections_out_of_order")
        )
    return failures


# ---------------------------------------------------------------------------
# Gate
# ---------------------------------------------------------------------------


def _body_null_literal_failures(letter: DraftLetter) -> list[QAFailure]:
    """Body-level trace check: literal null/None means a redacted/missing
    field was rendered as the word instead of its typed token."""
    m = _NULL_LITERAL_RE.search(letter.body_markdown)
    if m:
        return [QAFailure(check="QA-1", target="body",
                          reason=(f"literal {m.group(0)!r} for a missing/redacted field; "
                                  "use the redaction token or omit the detail"))]
    return []


def run_qa(
    letter: DraftLetter,
    record: IntakeRecord,
    source_text: str,
    provenance: dict[str, ProvenanceField] | None = None,
    redacted_text: str | None = None,
) -> QAReport:
    """Run the deterministic QA gate (QA-1 trace, QA-2 verbatim, QA-3 sections).

    Args:
        letter: draft letter with claims.
        record: intake record; QA-1 resolves field-path sources against it.
        source_text: full pre-redaction source document text; QA-2 checks
            provenance spans verbatim against it (whitespace-normalized).
        provenance: provenance under test; defaults to record.provenance.
            Planted-letter fixtures carry their own, tampered provenance.
        redacted_text: redacted source text; when given, QA-2 also accepts
            spans/quotes verbatim in it (citations of redacted fields are
            typed tokens that never appear in the pre-redaction text).
    """
    provenance = provenance if provenance is not None else record.provenance
    failures = (
        _qa1_failures(letter, record)
        + _qa2_failures(letter, source_text, provenance, redacted_text=redacted_text)
        + _body_null_literal_failures(letter)
        + _qa3_failures(letter)
    )
    return QAReport(status="qa_failed" if failures else "pass", failures=failures)
