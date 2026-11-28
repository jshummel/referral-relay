"""FR-2 PHI redaction.

Detects SSN, MRN, DOB, phone, email, street address (FR-2.1) and patient
names by context (FR-2.2), replaces each span with a typed token (FR-2.3),
and blocks the document when PHI survives masking (FR-2.5). One
RedactionSpan per masked span feeds the audit_redactions table (FR-2.4).
"""

from __future__ import annotations

import re

from referralrelay.schemas import RedactedDoc, RedactionSpan

# Typed replacement tokens (FR-2.3); tests pin this contract.
TOKENS = {
    "ssn": "[SSN]",
    "mrn": "[MRN]",
    "dob": "[DOB]",
    "phone": "[PHONE]",
    "email": "[EMAIL]",
    "address": "[ADDRESS]",
    "name": "[PATIENT_NAME]",
    # Extended label-set types (measured, not gating):
    "room_number": "[ROOM]",
    "account_number": "[ACCOUNT]",
    "payer_id": "[PAYER_ID]",
    "group_number": "[GROUP]",
    "insurance_number": "[INSURANCE]",
}

# Labels after which a two-capitalized-word name is NOT the patient (FR-2.2).
PROTECTED_LABEL_RE = re.compile(
    r"(?i)\b(?:to|ref|cc|payer|facility|provider|referring\s+provider|"
    r"referring\s+doctor|physician)\s*:"
)

# "Patient:" / "Name:" (or bare capitalized "Patient"/"Name") introduce the
# patient name; only the following name is PHI. The label match is
# case-insensitive, but the captured name must stay capitalized.
PATIENT_LABEL_NAME_RE = re.compile(
    r"\b(?i:patient|name)\s*:?\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)"
)
PATIENT_LABEL_RE = re.compile(r"\b(?i:patient|name)\s*:")

# Two capitalized words, the general patient-name heuristic.
NAME_RE = re.compile(r"\b([A-Z][a-z]{2,})[ ]([A-Z][a-z]{2,})\b")

RULES: list[tuple[str, str, re.Pattern[str], int | None]] = [
    # (rule_id, phi_type, pattern, group_index or None for full match)
    ("ssn-1", "ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), None),
    ("mrn-label-1", "mrn", re.compile(r"(?i)\bMRN\s*:?\s*(\d{4,8})\b"), 1),
    (
        "dob-label-1",
        "dob",
        re.compile(
            r"(?i)\b(?:dob|date\s+of\s+birth|born)\s*:?\s*(?:on\s+)?"
            r"(\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})\b"
        ),
        1,
    ),
    ("email-1", "email", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), None),
    (
        "phone-1",
        "phone",
        re.compile(r"\(\d{3}\)\s?\d{3}-\d{4}|\b\d{3}-\d{4}-\d{4}\b"),
        None,
    ),
    (
        "address-1",
        "address",
        re.compile(
            r"(?:c/o\s+)?\d{1,5}\s+[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)?\s+"
            r"(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Court|Ct|Plaza|Pl|"
            r"Row|Drive|Dr|Boulevard|Blvd|Way|Circle|Cir)\b"
            r"(?:,?\s*(?:Suite|Ste|Unit)\s*\d+)?"
            r"(?:,\s*[A-Za-z][A-Za-z' ]*?,\s*(?:ST|US|USA|PR)\s*\d{5})?"
            # Greedy: a lazy `*?` here captured only the first city letter
            # (", S" in ", Stonebridge"), leaking the rest after masking.
            r"(?:,\s*[A-Za-z][A-Za-z' ]*)?"
        ),
        None,
    ),
    # Extended label-set types (Phase-3: measured, not gating; Phase 9: label
    # rules added so the §8.5 span recall target is reachable).
    (
        "account-1",
        "account_number",
        re.compile(r"(?i)\baccount(?:\s*(?:no|number))?\s*:?\s*(\d[\d-]{3,})\b"),
        1,
    ),
    (
        "payer-id-1",
        "payer_id",
        re.compile(
            r"(?i)\b(?:payer|policy\s*holder)\s*id(?:entifier)?\s*:?\s*"
            r"([A-Z]{2,6}-\d{4,6})\b"
        ),
        1,
    ),
    (
        "group-1",
        "group_number",
        re.compile(r"(?i)\bgroup\s*(?:no|number)\s*:?\s*(\d{4,6})\b"),
        1,
    ),
    (
        "room-1",
        "room_number",
        re.compile(r"(?i)\b(?:room|bed)\s*(?:no|number)?\s*:?\s*(\d{1,4})\b"),
        1,
    ),
    (
        "insurance-1",
        "insurance_number",
        re.compile(
            r"(?i)\binsurance\s*(?:card\s*)?(?:no|number)\s*:?\s*(\d[\d-]{8,})\b"
        ),
        1,
    ),
]


def _protected_zones(text: str) -> list[tuple[int, int]]:
    """Spans following protected labels (FR-2.2).

    A zone runs from the end of a protected label to the next label
    (protected or patient) or end of line; "Dr." inside a zone does not end
    it, while a later "Patient:" label reopens patient-name context on the
    same line.
    """
    labels = list(PROTECTED_LABEL_RE.finditer(text))
    patient_starts = [m.start() for m in PATIENT_LABEL_RE.finditer(text)]
    zones: list[tuple[int, int]] = []
    for m in labels:
        nl = text.find("\n", m.end())
        limit = nl if nl != -1 else len(text)
        for start in (*patient_starts, *(lm.start() for lm in labels)):
            if m.end() <= start <= limit:
                limit = start
        zones.append((m.end(), limit))
    return zones


def _in_zones(start: int, zones: list[tuple[int, int]]) -> bool:
    return any(a <= start < b for a, b in zones)


def _overlaps_label(start: int, labels: list[re.Match[str]]) -> bool:
    return any(lm.start() <= start < lm.end() for lm in labels)


def _find_phi(text: str) -> list[RedactionSpan]:
    """Return PHI spans, longest-priority per position, no overlaps."""
    found: list[tuple[int, int, str, str]] = []  # (start, end, type, rule_id)

    def take(m: re.Match[str], group: int | None, phi_type: str, rule_id: str) -> None:
        s, e = (m.span(group) if group is not None else m.span(0))
        if e > s:
            found.append((s, e, phi_type, rule_id))

    for rule_id, phi_type, pattern, group in RULES:
        for m in pattern.finditer(text):
            take(m, group, phi_type, rule_id)

    labels = list(PROTECTED_LABEL_RE.finditer(text))
    zones = _protected_zones(text)
    label_name_spans: list[tuple[int, int]] = []
    for m in PATIENT_LABEL_NAME_RE.finditer(text):
        if _in_zones(m.start(1), zones):
            continue
        take(m, 1, "name", "name-label-1")
        label_name_spans.append(m.span(1))
    for m in NAME_RE.finditer(text):
        start = m.start(1)
        if _in_zones(start, zones) or _overlaps_label(start, labels):
            continue
        # A general two-word match overlapping a labeled patient name is the
        # label match misread ("Patient Mary" vs "Mary Example"); the label
        # span is the authoritative one.
        if any(start < b and m.end() > a for a, b in label_name_spans):
            continue
        take(m, None, "name", "name-general-1")

    # No overlaps: keep the earliest span covering each position; where two
    # spans start at the same position, keep the longer (more specific) one.
    found.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    accepted: list[tuple[int, int, str, str]] = []
    last_end = -1
    for s, e, phi_type, rule_id in found:
        if s < last_end:
            continue
        accepted.append((s, e, phi_type, rule_id))
        last_end = e

    return [
        RedactionSpan(
            start=s, end=e, phi_type=phi_type, token=TOKENS[phi_type], rule_id=rule_id
        )
        for s, e, phi_type, rule_id in accepted
    ]


def _mask(text: str) -> tuple[str, int]:
    """Replace every detected PHI span with its typed token (FR-2.3)."""
    spans = _find_phi(text)
    out: list[str] = []
    pos = 0
    for span in spans:
        out.append(text[pos : span.start])
        out.append(span.token)
        pos = span.end
    out.append(text[pos:])
    return "".join(out), len(spans)


def redact_text(
    text: str,
    doc_id: str = "test",
    rescan: bool = True,
    spans: list[RedactionSpan] | None = None,
) -> RedactedDoc:
    """Redact PHI from `text` (FR-2.1..FR-2.3, FR-2.5).

    After masking, a residual rescan runs (config pipeline.redaction_rescan):
    if any PHI pattern still matches the redacted text, the doc is blocked
    with reason `residual_phi` (FR-2.5). `spans` carries the detected spans
    for the audit_redactions table (FR-2.4); defaults to the detection of
    this call.
    """
    redacted, count = _mask(text)
    if spans is None:
        spans = _find_phi(text)
    blocked = rescan and bool(_find_phi(redacted))
    return RedactedDoc(
        doc_id=doc_id,
        redacted_text=redacted,
        redaction_count=count,
        blocked=blocked,
        spans=spans,
    )
