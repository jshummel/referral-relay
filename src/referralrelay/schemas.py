"""Core Pydantic schemas for ReferralRelay (spec §3, FR-3/FR-4/FR-5/FR-6/FR-7)."""

from __future__ import annotations

import re
from datetime import date
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

# ---------------------------------------------------------------------------
# Shared provenance types
# ---------------------------------------------------------------------------

class ProvenanceField(BaseModel):
    """Provenance for a single extracted field (FR-3.4)."""

    value: Any
    confidence: float = Field(ge=0.0, le=1.0)
    source_span: str
    page: int | None = None


# ---------------------------------------------------------------------------
# FR-3: IntakeRecord
# ---------------------------------------------------------------------------

class Patient(BaseModel):
    name: str | None = None
    # D44: the redaction sentinel ("[DOB]") occupies the field in place of a
    # date when the source DOB is a redacted span (restored at the FR-6.8
    # output boundary), mirroring `name`. ISO strings still coerce to date.
    # A bare `str` branch is not an option: Pydantic's smart union would
    # let every ISO date match `str` first and skip the `date` branch.
    dob: date | Literal["[DOB]"] | None = None
    age: int | None = Field(default=None, ge=0)
    sex: str | None = None


class Diagnosis(BaseModel):
    icd10: str
    description: str | None = None


class Medication(BaseModel):
    name: str
    dose: float | None = None
    unit: str | None = None
    frequency: str | None = None


class Clinical(BaseModel):
    chief_complaint: str | None = None
    diagnoses: list[Diagnosis] = Field(default_factory=list)
    # Functional mobility 1-6 (spec Appendix A); None when not stated.
    functional_mobility: int | None = Field(default=None, ge=1, le=6)
    medications: list[Medication] = Field(default_factory=list)
    # Names, or the explicit value "none"; never blank (V-5).
    allergies: list[str] = Field(default_factory=list)


class Referral(BaseModel):
    referring_provider: str | None = None
    urgency: str | None = None
    requested_setting: str | None = None
    payer: str | None = None
    expected_admit_date: date | None = None


# Keys identifying an object as a provenance entry.
_PROVENANCE_KEYS = ("source_span", "confidence")


def _looks_like_provenance(obj: Any) -> bool:
    return isinstance(obj, dict) and all(k in obj for k in _PROVENANCE_KEYS)


def _clean_section(obj: Any, prefix: str, provenance: dict[str, Any]) -> Any:
    """Move provenance objects embedded in record sections (D23) into the
    flat provenance map and lift their `value` into the field."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for key, value in obj.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if _looks_like_provenance(value):
                provenance.setdefault(path, value)
                out[key] = value.get("value")
            elif isinstance(value, (dict, list)):
                out[key] = _clean_section(value, path, provenance)
            else:
                out[key] = value
        return out
    if isinstance(obj, list):
        return [_clean_section(item, prefix, provenance) for item in obj]
    return obj


def _flatten_provenance(node: Any, prefix: str, out: dict[str, Any]) -> None:
    """Flatten nested provenance maps (D23) to dotted-path keys."""
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        if _looks_like_provenance(value):
            out.setdefault(path, value)
        elif isinstance(value, dict):
            _flatten_provenance(value, path, out)


_PATH_TOKEN_RE = re.compile(r"[a-z_0-9]+|\[\d+\]")


def _walk(data: dict[str, Any], path: str) -> Any:
    """Resolve a dotted/indexed field path against the record data."""
    cur: Any = data
    for token in _PATH_TOKEN_RE.findall(path):
        if token.startswith("["):
            idx = int(token[1:-1])
            if not isinstance(cur, list) or idx >= len(cur):
                return None
            cur = cur[idx]
        else:
            if not isinstance(cur, dict) or token not in cur:
                return None
            cur = cur[token]
    return cur


class IntakeRecord(BaseModel):
    patient: Patient
    clinical: Clinical
    referral: Referral
    provenance: dict[str, ProvenanceField] = Field(default_factory=dict)
    missing_information: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _repair_nested_provenance(cls, data: Any) -> Any:
        """D23: the extractor model sometimes nests provenance under section
        keys or emits provenance objects as field values. Flatten those into
        the flat dotted-path map; fill a missing `value` from the field.
        Ground-truth JSON is already flat, so this is a no-op for gold data."""
        if not isinstance(data, dict):
            return data
        provenance: dict[str, Any] = {}
        repaired: dict[str, Any] = {}
        for section in ("patient", "clinical", "referral"):
            repaired[section] = _clean_section(data.get(section), section, provenance)
        _flatten_provenance(data.get("provenance"), "", provenance)
        for path, entry in provenance.items():
            if isinstance(entry, dict) and "value" not in entry:
                entry["value"] = _walk(repaired, path)
        # The model occasionally double-nests the map (provenance.provenance.*),
        # leaving keys like `provenance.referral.payer`. Strip redundant
        # leading `provenance.` segments; already-flat keys win (setdefault).
        prefixed = {k: v for k, v in provenance.items() if k.startswith("provenance.")}
        for key, entry in prefixed.items():
            while key.startswith("provenance."):
                key = key[len("provenance."):]
            provenance.setdefault(key, entry)
        for key in prefixed:
            provenance.pop(key, None)
        data = {**data, **repaired, "provenance": provenance}
        return data


# ---------------------------------------------------------------------------
# FR-1: IngestedDoc
# ---------------------------------------------------------------------------

class IngestRoute(StrEnum):
    PROCESS = "process"
    IMAGE_ONLY_UNSUPPORTED = "image_only_unsupported"


class PageText(BaseModel):
    """One page of extracted text (FR-1.2)."""

    page: int = Field(ge=1)
    text: str
    image_only: bool = False


class IngestedDoc(BaseModel):
    """Output of ingestion (FR-1). text is the full pre-redaction source text."""

    doc_id: str
    source_type: str  # "pdf" | "fhir"
    sha256: str
    pages: list[PageText] = Field(default_factory=list)
    text: str
    route: IngestRoute = IngestRoute.PROCESS


# ---------------------------------------------------------------------------
# FR-2: RedactedDoc
# ---------------------------------------------------------------------------

class RedactionSpan(BaseModel):
    """One detected PHI span with its replacement token and rule (FR-2.4)."""

    start: int = Field(ge=0)
    end: int = Field(ge=1)
    phi_type: str
    token: str
    rule_id: str


class RedactedDoc(BaseModel):
    """Output of PHI redaction (FR-2). Only redacted_text may reach a model."""

    doc_id: str
    redacted_text: str
    redaction_count: int = Field(ge=0)
    blocked: bool = False
    spans: list[RedactionSpan] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# FR-4: ValidatedRecord
# ---------------------------------------------------------------------------

class Route(StrEnum):
    READY = "ready"
    REVIEW = "review"


class Issue(BaseModel):
    code: str          # one of the V-1..V-6 issue codes
    severity: str      # "error" | "warning"
    detail: str


class ValidatedRecord(BaseModel):
    record: IntakeRecord
    issues: list[Issue] = Field(default_factory=list)
    template_id: str | None = None
    route: Route = Route.REVIEW


# ---------------------------------------------------------------------------
# FR-5: RetrievedChunk
# ---------------------------------------------------------------------------

class RetrievedChunk(BaseModel):
    chunk_id: str
    doc_id: str
    section: str
    text: str
    score: float

    @property
    def citation_key(self) -> str:  # FR-5.6
        return f"kb:{self.doc_id}#{self.section}"


# ---------------------------------------------------------------------------
# FR-6: DraftLetter
# ---------------------------------------------------------------------------

class Claim(BaseModel):
    text: str
    section: str
    # Intake field paths (e.g. "clinical.functional_mobility") or KB citation keys.
    sources: list[str] = Field(default_factory=list)


class DraftLetter(BaseModel):
    body_markdown: str
    claims: list[Claim] = Field(default_factory=list)
    template_id: str
    attempt: int = Field(ge=1)
    prompt_version: str
    model_id: str


# ---------------------------------------------------------------------------
# FR-7: QAReport
# ---------------------------------------------------------------------------

class QAFailure(BaseModel):
    check: str      # "QA-1" | "QA-2" | "QA-3"
    target: str     # claim index / field path / section name
    reason: str


class QAReport(BaseModel):
    status: str     # "pass" | "qa_failed"
    failures: list[QAFailure] = Field(default_factory=list)
